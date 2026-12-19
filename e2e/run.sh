#!/usr/bin/env bash
# Deploy a rendered service to the current kube context (a kind cluster) and
# prove it works from the outside and from inside the cluster.
#
#   e2e/run.sh <rendered-service-dir>
#
# Needs: docker, kind, kubectl, helm, curl, python3. Uses $KIND_CLUSTER (default "kind").
set -euo pipefail

SERVICE_DIR=$(cd "${1:?usage: e2e/run.sh <rendered-service-dir>}" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
CLUSTER=${KIND_CLUSTER:-kind}
NS=app

answer() {
  python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))[sys.argv[2]])' \
    "$SERVICE_DIR/.copier-answers.yml" "$1"
}
NAME=$(answer service_name)
USE_POSTGRES=$(answer use_postgres)
REPO=$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["image"]["repository"])' \
  "$SERVICE_DIR/chart/values.yaml")
TAG=e2e

dump_state() {
  echo "::group::cluster state"
  kubectl get all,networkpolicy,pdb,hpa -A -o wide || true
  kubectl -n "$NS" describe pods || true
  kubectl -n "$NS" logs -l "app.kubernetes.io/name=$NAME" --tail=100 --prefix || true
  kubectl get events -A --sort-by=.lastTimestamp | tail -50 || true
  echo "::endgroup::"
}
trap 'dump_state' ERR

echo "--- build and load $REPO:$TAG"
docker build --build-arg VERSION="$TAG" -t "$REPO:$TAG" "$SERVICE_DIR"
kind load docker-image --name "$CLUSTER" "$REPO:$TAG"

echo "--- namespace with the restricted Pod Security Standard enforced"
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -
kubectl label namespace "$NS" --overwrite \
  pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/warn=restricted

helm_args=(--set "image.tag=$TAG" --set "environment=dev")
if [ "$USE_POSTGRES" = "True" ]; then
  echo "--- postgres"
  kubectl apply -f "$HERE/postgres.yaml"
  kubectl -n db rollout status deploy/postgres --timeout=180s
  kubectl -n "$NS" create secret generic "$NAME-database" \
    --from-literal=url="postgresql://app:e2e-only-password@postgres.db.svc.cluster.local:5432/app" \
    --dry-run=client -o yaml | kubectl apply -f -
  helm_args+=(-f "$HERE/values-postgres.yaml")
fi

echo "--- helm install"
helm upgrade --install "$NAME" "$SERVICE_DIR/chart" -n "$NS" "${helm_args[@]}" --wait --timeout 4m
kubectl -n "$NS" get pods -o wide

echo "--- helm test (in-cluster call through Service + NetworkPolicy)"
helm test "$NAME" -n "$NS" --logs --timeout 2m

echo "--- external checks via port-forward"
kubectl -n "$NS" port-forward "svc/$NAME" 18080:80 >/tmp/port-forward.log 2>&1 &
PF_PID=$!
trap 'kill $PF_PID 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  if curl -fsS localhost:18080/healthz >/dev/null 2>&1; then break; fi
  sleep 1
done
expect() {  # expect <path> <fixed string the body must contain>
  local body
  body=$(curl -fsS "localhost:18080$1")
  if ! grep -qF -- "$2" <<<"$body"; then
    echo "FAIL: GET $1 did not contain $2" >&2
    echo "$body" >&2
    return 1
  fi
  echo "ok: GET $1 contains $2"
}
expect /healthz '"status":"ok"'
expect /readyz '"status":"ready"'
expect /api/v1/info "\"version\":\"$TAG\""
expect /metrics 'http_requests_total{method="GET",route="/api/v1/info",status_code="200"}'

echo "--- NetworkPolicy: a pod in another namespace must NOT reach the service"
kubectl create namespace outside --dry-run=client -o yaml | kubectl apply -f -
if kubectl -n outside run probe --rm -i --restart=Never --quiet \
    --image="$REPO:$TAG" --image-pull-policy=IfNotPresent --command -- \
    python -c "import urllib.request; urllib.request.urlopen('http://$NAME.$NS.svc.cluster.local/healthz', timeout=5)"; then
  echo "FAIL: request from namespace 'outside' was allowed" >&2
  exit 1
fi
echo "blocked as expected"

echo "--- e2e passed for $NAME"
