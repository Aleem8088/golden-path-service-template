# The paved road: why each default exists

A golden path only works if teams trust the defaults enough not to rip them
out. Each default here has a reason and an escape hatch. If a reason stops
holding for your service, change the default in your service, and if it
stops holding for everyone, change it in the template so `copier update`
carries the fix to every service.

## Application

**FastAPI on uvicorn, one process per container.** Kubernetes is the process
supervisor and the HPA is the scaler, so there is no gunicorn worker pool
inside the pod. One process per pod keeps memory per pod predictable, makes
CPU-based autoscaling meaningful, and means a crash restarts one small unit.
Trade-off: CPU-bound handlers block the event loop; push that work to a
worker queue or `run_in_threadpool`.

**Config from `APP_*` environment variables via pydantic-settings, validated
at startup.** Twelve-factor config that works the same in a container, in
CI, and on a laptop (`.env` is read if present). Every field has a type and
bounds; a typo in a Helm value or Secret crashes the pod at start with a
readable `ValidationError`, rather than half-working. The database URL is a
`SecretStr`, so it does not show up in `repr()` or logs. `frozen=True` stops
code from mutating settings at runtime.

**`/healthz` never checks dependencies; `/readyz` does.** Liveness failures
restart the container. If liveness checked the database, a database outage
would restart every pod in a loop and add a thundering herd to the outage.
Readiness failures only take the pod out of the Service, which is the right
response to "my dependency is down". Each readiness check has a timeout
(`APP_READINESS_TIMEOUT_SECONDS`, default 2s) so a hung dependency cannot
hang the kubelet's probe.

**The database pool opens without waiting.** The process starts and passes
liveness even when PostgreSQL is unreachable; readiness reports it. A
service that refuses to start without its database turns a short database
blip into CrashLoopBackOff with growing back-off delays.

**Structured JSON logs to stdout, one object per line.** The node's log agent
(Fluent Bit, Vector, the cloud agent) ships stdout without parsing rules.
Every request-scoped line carries `request_id` (accepted from
`X-Request-ID` if it is a sane 8-128 char token, otherwise generated) and,
with tracing, `trace_id`/`span_id`, so you can pivot from an alert to logs to
a trace. uvicorn's access log is disabled because the middleware logs the
same thing with the route template and request id attached.

**Prometheus metrics labelled by route template, not raw path.**
`/items/{item_id}` is one series; `/items/1`, `/items/2` would be unbounded.
Unmatched paths collapse into `<unmatched>`, so a vulnerability scanner
cannot create thousands of series. Probe and `/metrics` traffic is not
recorded at all, so it cannot inflate the availability SLI. Histogram
buckets bracket the 500 ms latency SLO threshold.

**OpenTelemetry configured through standard `OTEL_*` variables.** The app only
decides whether tracing is wired up (`APP_TRACING_ENABLED`); endpoint,
headers and sampler use the variables every OTel SDK understands, so a
platform team can repoint every service at a new collector without code
changes. The chart defaults to `parentbased_traceidratio` at 10%: it keeps
upstream sampling decisions intact and keeps trace volume bounded. Probes
are excluded from tracing. OTLP over HTTP (not gRPC) because it needs no
gRPC dependency and passes through more proxies.

**Graceful shutdown in three steps.** (1) A `preStop` sleep (10s) keeps the pod
serving while endpoint removal propagates to kube-proxy and ingress
controllers; without it, requests arrive at a pod that has already stopped
listening. It uses the native `sleep` lifecycle action (Kubernetes 1.30+),
so the image does not need a `sleep` binary. (2) SIGTERM makes uvicorn stop
accepting and drain in-flight requests for up to 20s. (3) The lifespan
`finally` block closes the database pool and flushes buffered spans. The
chart refuses to render if `terminationGracePeriodSeconds` is not larger
than sleep + drain, because then the kubelet would SIGKILL mid-drain.

**OpenAPI docs are off in production.** `/docs` and `/openapi.json` are handy
in dev; in production they hand an attacker a map. Flip it per environment.

## Quality gates

**ruff (lint + format), mypy `--strict`, pytest.** One fast linter/formatter
instead of four tools. Strict typing on a fresh codebase is cheap; adding it
later is not. Tests cover config validation, probes, metrics labelling,
request-id handling, log format, tracing/log correlation, and a real
subprocess SIGTERM test of the entrypoint. The postgres variant has
integration tests that run against a real PostgreSQL service container in CI.

**Exact pins in `requirements.txt`, Dependabot weekly.** Reproducible images
and reviewable upgrades. Grouped updates (OpenTelemetry packages move
together) keep the PR count manageable. Not done: hash pinning
(`--require-hashes`), because the set of packages depends on template answers
and the lock would have to be generated after rendering. A service team can
add pip-tools or uv locking on top.

## Container

**Multi-stage build, venv copied into a clean runtime stage.** No compilers or
pip caches in the final image, and the venv path is the same in both stages
so console scripts keep working.

**`python:3.14-slim-trixie`, pinned by digest.** Slim Debian over Alpine
because musl breaks or slows many Python wheels; over distroless because
the HEALTHCHECK and the Helm test pod use the image's own Python, and a
debuggable shell is worth it for most teams. The digest makes builds
reproducible; Dependabot's docker ecosystem bumps it.

**Non-root uid 10001, numeric `USER`.** Numeric so Kubernetes can verify
`runAsNonRoot` without reading `/etc/passwd`; a high uid so it never maps to
a real host user. Port must be >= 1024 (the template validator enforces it)
because non-root cannot bind low ports without extra capabilities.

**Bytecode precompiled at build time, `PYTHONDONTWRITEBYTECODE=1`.** Lets the
container run with a read-only root filesystem and avoids first-request
compile cost.

**`.dockerignore` is an allow-list.** Only `requirements.txt` and `src/` enter
the build context, so `.env`, `.git` and test fixtures cannot leak into a
layer by accident.

**HEALTHCHECK.** Kubernetes ignores it, but `docker run` and Compose use it,
and the template CI uses it to prove the built image actually starts.

## Kubernetes (Helm chart)

**Three probes.** A startup probe (up to 60s) protects slow starts without
making liveness lenient; liveness on `/healthz`; readiness on `/readyz`
every 5s.

**Requests on CPU and memory, a memory limit, no CPU limit.** Requests make
scheduling and HPA percentages meaningful. A memory limit turns a leak into
an OOM-kill of one pod instead of node pressure. CPU limits cause CFS
throttling that shows up as tail latency even when the node is idle, so
the default leaves them off. Teams on shared clusters with quotas can set one.

**HPA on, 2 to 6 replicas at 70% CPU, fast scale-up and slow scale-down.** Two
replicas minimum so one pod can be evicted or crash without an outage. The
5-minute scale-down window stops flapping after spikes. CPU is a proxy;
switch to request rate via a custom metrics adapter if your service is
I/O-bound.

**PodDisruptionBudget `maxUnavailable: 1`, `unhealthyPodEvictionPolicy:
AlwaysAllow`.** Node drains take one pod at a time, but a pod that never
became ready does not block the drain forever. Rendered only when there is
more than one replica, because a PDB on a single replica blocks drains.

**Rolling update with `maxUnavailable: 0`.** Capacity never drops below the
desired count during a deploy.

**Topology spread (zone, then node) with `ScheduleAnyway`.** Spreads replicas
for availability, but does not leave pods Pending on small or single-zone
clusters.

**Restricted Pod Security Standard by default.** `runAsNonRoot`,
`seccompProfile: RuntimeDefault`, `allowPrivilegeEscalation: false`, all
capabilities dropped, read-only root filesystem with an in-memory `/tmp`.
The e2e test deploys into a namespace that *enforces* the restricted
profile, so a chart change that breaks this fails CI.

**No service account token.** `automountServiceAccountToken: false` on both the
ServiceAccount and the pod; the app does not talk to the Kubernetes API, so
a compromised pod should not get a token for free.

**`enableServiceLinks: false`.** Avoids injecting one env var per Service in
the namespace, which can collide with `APP_*`-style names and slows starts in
busy namespaces.

**NetworkPolicy on: ingress from the same namespace and the `monitoring`
namespace; egress to DNS plus what the service declares.** Default-deny is
the only posture that survives growth. Tracing adds an egress rule to the
`observability` namespace on 4318; PostgreSQL adds one on 5432 (to narrow to
your database's CIDR or pods). The e2e test checks that a pod in another
namespace is actually blocked.

**ServiceMonitor off by default.** It needs the Prometheus Operator CRDs, and a
chart that fails to install on a plain cluster is a bad first experience.
`jobLabel` is set so `job="<service>"` matches the queries in `slo.yaml`.

**`values.schema.json` with `additionalProperties: false`.** A typo such as
`autoscalling:` fails `helm install` instead of being silently ignored.

**Image by digest when given.** `image.digest` takes precedence over the tag,
so a deploy can pin exactly what was scanned and signed.

**A `helm test` hook that calls `/readyz` through the Service.** It runs the
app image (no extra image pull) under the same security context and
exercises DNS, the Service and the NetworkPolicy ingress rule.

## Delivery

**CI permissions start at `{}`; each job asks for what it needs.** Test, chart
and image jobs get `contents: read` only. Only the publish job on `main`
gets `packages: write` and, with signing, `id-token: write`. Pull requests
from forks cannot reach either.

**Every action pinned to a full commit SHA with a version comment.** Tags are
mutable; a compromised or retagged action is a supply-chain attack on every
service. Dependabot updates the SHA and the comment together.

**`persist-credentials: false` on checkout.** Later steps (including any
compromised dependency) cannot reuse the token that checkout leaves in
`.git/config`.

**No `${{ }}` inside `run:`.** Values go through `env:`, so nothing from an
event payload is ever spliced into shell. The template tests enforce this on
the rendered workflow.

**Trivy fails the build on fixable HIGH/CRITICAL vulnerabilities.** Unfixed
CVEs are reported but do not block, otherwise every base-image CVE without a
patch would stop all deploys.

**SBOM (SPDX) on every build; signing and SBOM attestation on `main`.** The
SBOM is an artifact on every run. With signing on, the publish job signs the
pushed digest with cosign keyless (GitHub OIDC to Sigstore; no key to store
or rotate) and attaches the SBOM as a signed attestation. Clusters can then
enforce signatures with policy-controller or Kyverno. Signing is a template
question because some organisations cannot use the public Sigstore instance.

**BuildKit provenance (`mode=max`).** Records how the image was built,
alongside the signature.

## Ownership and operations

**`catalog-info.yaml`.** Registers the service in Backstage with its owner, the
Kubernetes id (matching the chart's `backstage.io/kubernetes-id` label) and
links to the runbook and SLOs. The PostgreSQL variant also declares the
database as a Resource the component depends on.

**CODEOWNERS.** The owning team reviews everything, with explicit lines for
CI, Dockerfile, chart, SLOs and the Copier answers file so they stay owned
even if someone broadens the catch-all.

**`slo.yaml` (Sloth).** Two SLOs that every HTTP service can start with:
99.9% non-5xx and 99% under 500 ms, over 30 days. Sloth generates
multi-window, multi-burn-rate alerts, which page on fast burns and ticket on
slow ones, instead of threshold alerts that page on every blip. The numbers
are starting points; set them from what your users need.

**`docs/runbook.md`.** Written against the actual metric names, labels and
chart values, with copy-pasteable commands. Alert annotations link to its
sections.

**Dependabot for actions, pip and Docker.** Everything that is pinned has an
owner that bumps it.

**`copier update`.** The template is the product; services are its users. See
[updating.md](updating.md).
