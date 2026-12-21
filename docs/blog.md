# One command to a production-ready service: how my golden-path template works

The first commit of a new service should already have probes, metrics, a hardened container, a signed-image pipeline and an SLO. This template makes that happen with one command.

![How golden-path-service-template works](img/how-it-works.svg)

*The diagram loops every 16 seconds. A GIF version for sharing is at [img/how-it-works.gif](img/how-it-works.gif).*

I built this from scratch as a portfolio project. The services it renders (`hello-api`, `catalog-api`, `ledger-svc`, `orders-api`) are sample services with sample data. None of them run in production.

## In one minute

- `golden-path-service-template` is a [Copier](https://copier.readthedocs.io) template. It renders a Python/FastAPI service that can be deployed to Kubernetes from its first commit.
- You answer eight questions. Validators in `copier.yml` reject bad answers before anything is written.
- The rendered repo contains the app, its tests, a multi-stage Dockerfile, a Helm chart (HPA, PDB, NetworkPolicy, probes), a CI workflow (tests, lint, Trivy, SBOM, and push plus cosign signing on `main`), `slo.yaml`, a runbook, `catalog-info.yaml` and CODEOWNERS.
- `copier update` pulls later template improvements into existing services with a three-way merge, so the service team's own edits survive.
- The template's own CI tests what it produces: 45 template tests, four rendered presets that each run their own lint, type check, tests, `helm lint`, kubeconform and `docker build`, and an end-to-end deploy to kind in a namespace that enforces the restricted Pod Security Standard.

## The problem

Every new service starts the same way. Someone copies the last service. Half of what they copy is out of date, and the parts nobody fully understood get dropped. That usually means the shutdown handling, the NetworkPolicy, the probe split and the CI permissions.

Here is a scenario I have seen in different forms. A team copies a service whose liveness probe checks the database. Months later the database has a five-minute blip. Every pod of every service built from that copy fails liveness, the kubelet restarts them all, and they come back into CrashLoopBackOff with growing back-off delays. The database recovers in five minutes. The services take much longer, and the incident review finds the same probe bug in a dozen repos.

Platform and SRE teams care about this for two reasons. First, the "boring but important" defaults decide how services behave during incidents. Second, a fix that lives in one repo doesn't reach the other nineteen. I wanted one place where those decisions are made once, written down ([paved-road.md](paved-road.md)), tested in CI, and then pushed out to every service again when they improve.

## How it works, step by step

The numbers below match the numbered badges in the diagram.

### 1. Answer

A developer runs:

```sh
copier copy https://github.com/Aleem8088/golden-path-service-template.git my-service
```

Copier asks eight questions: service name, a one-line description, owning team, GitHub org (for CODEOWNERS and the GHCR image path), port, and three yes/no choices: PostgreSQL, OpenTelemetry tracing and image signing. CI skips the prompts and passes a preset answer file instead, for example `presets/full.yml`, which renders `orders-api` with everything turned on. That is the service the diagram follows.

### 2. Validate

Before Copier writes a single file, every answer goes through a Jinja validator in `copier.yml`. The service name must be a DNS-1123 label of 3 to 40 characters, because it becomes a Kubernetes object name, a Helm release and an image name. The team must be a slug, the GitHub org must be a valid org name, and the port must be between 1024 and 65535, because the container runs as a non-root user that can't bind low ports. An invalid answer is the pink branch in the diagram: Copier raises an error and nothing is written to disk.

### 3. Render

Copier renders `template/` into the new repo. Two files only appear if you asked for them: `db.py` (a psycopg 3 async pool with a readiness check) and `tracing.py` (OpenTelemetry over OTLP/HTTP). Everything else is always there: `src/`, `tests/` (including a real SIGTERM test of the entrypoint), the Dockerfile, `chart/`, `.github/workflows/ci.yml`, `slo.yaml`, `docs/runbook.md`, `catalog-info.yaml`, `CODEOWNERS`, Dependabot config and `.copier-answers.yml`. The answers file records the template version, which step 9 depends on.

### 4. Push to CI

The first push or pull request starts the generated workflow. It starts with `permissions: {}`, and every job asks only for what it needs. Three jobs run in parallel with `contents: read`:

- **test and lint**: ruff, `ruff format --check`, mypy `--strict` and pytest. With PostgreSQL there is a real PostgreSQL service container for the integration tests.
- **helm lint and kubeconform**: `helm lint --strict` and the rendered manifests validated against the Kubernetes 1.35 schemas, including the ServiceMonitor CRD.
- **build, scan, SBOM**: a BuildKit image build, a Trivy scan that fails on fixable HIGH or CRITICAL vulnerabilities, and an SPDX SBOM uploaded as an artifact.

### 5. Gate (needs)

The publish job has `needs: [test, chart, image]` and `if: github.event_name == 'push' && github.ref == 'refs/heads/main'`. If any of the three jobs fails, nothing gets pushed. On pull requests, including ones from forks, the job never runs, so a PR can never get the write permissions.

### 6. Push and sign

On `main`, the publish job is the only job with `packages: write`. If you chose signing, it also gets `id-token: write`. It builds and pushes `ghcr.io/<org>/<service>:<sha>` and `:main` with BuildKit provenance (`mode=max`). Then it signs the pushed **digest** with cosign keyless signing (GitHub OIDC to Sigstore, so there's no key to store or rotate), generates an SBOM for that digest, and attaches it as a signed attestation.

### 7. Deploy

The Helm chart installs the image on Kubernetes. Its defaults: startup, liveness and readiness probes; CPU and memory requests with a memory limit but no CPU limit; an HPA from 2 to 6 replicas at 70% CPU; a PDB with `maxUnavailable: 1`; rolling updates with `maxUnavailable: 0`; a restricted securityContext with a read-only root filesystem; no service account token; and a default-deny NetworkPolicy that opens only DNS plus what the service declared (OTLP on 4318, PostgreSQL on 5432). If you set `image.digest`, it takes precedence over the tag, so you can deploy exactly the digest that was scanned and signed.

### 8. Observe and own

Every request is counted in Prometheus RED metrics, labelled by route template rather than raw path. `slo.yaml` is a Sloth spec with two starting SLOs: 99.9% of requests are not 5xx, and 99% complete in under 500 ms, both over 30 days. Sloth turns those into multi-window, multi-burn-rate alerts whose annotations link to sections of the generated runbook. In parallel, `catalog-info.yaml` registers the service in Backstage with its owning team, its Kubernetes id and links to the runbook and SLOs.

### 9. copier update

Months later the template improves: a new probe default, a bumped base image digest, a new runbook section. The maintainer tags a release, and each service team runs:

```sh
copier update --defaults
```

Copier renders the *old* template version with the recorded answers, diffs it against the *new* version, and applies that diff to the service. It's a three-way merge, so the team's own edits survive, and `.copier-answers.yml` moves to the new version. That is the whole point of a golden path: it keeps paying off after day one.

## Under the hood

### Square-bracket Jinja delimiters

A service repo is full of `{{ }}`. Helm templates use it, and GitHub Actions expressions use `${{ }}`. With Copier's default Jinja delimiters, every chart template and the workflow would need `{% raw %}` blocks, or worse, double escaping. So `copier.yml` changes the delimiters:

```yaml
# copier.yml
_envops:
  block_start_string: "[%"
  block_end_string: "%]"
  variable_start_string: "[["
  variable_end_string: "]]"
  comment_start_string: "[#"
  comment_end_string: "#]"
  keep_trailing_newline: true
```

The result is that the files in `template/chart/templates/` aren't Jinja at all. They are plain Helm templates, copied verbatim, that `helm lint` can check on their own. Only `values.yaml.jinja` is rendered, and the optional parts (`database`, `tracing`) are driven by values that only exist when the feature was chosen. One chart works for every answer combination, so there are fewer template branches to test.

The trade-off: `[[ ]]` is unusual, and anyone who knows Copier has to learn it once. A template test (`test_no_unrendered_template_syntax`) catches leftover `[[ `, `[% ` or `[# ` in any rendered file, so a typo can't ship silently.

### Validators that run before anything is written

The service name ends up in Kubernetes object names, so it has to be a valid DNS label. That is cheapest to check at the very start:

```yaml
# copier.yml
service_name:
  type: str
  help: "Service name (DNS-1123 label: lowercase letters, digits, hyphens; 3-40 chars)"
  placeholder: payments-api
  validator: >-
    [% if not (service_name | regex_search('^[a-z][a-z0-9-]{1,38}[a-z0-9]$')) %]
    Must be 3-40 chars of lowercase letters, digits and hyphens, start with a letter and end with a letter or digit.
    [% elif '--' in service_name %]
    Must not contain consecutive hyphens.
    [% endif %]
```

The tests hold the validators to that promise. `tests/test_validators.py` tries 11 bad answers (uppercase, too short, a leading digit, a trailing hyphen, a double hyphen, 41 characters, an underscore, a team with a space, a bad org, port 80, port 70000). For each one it asserts that Copier raises and that no `Dockerfile` exists in the destination. It also checks that four valid names are accepted, including the 40-character edge case.

### A chart that refuses an unsafe shutdown budget

Graceful shutdown has three parts that must fit inside each other. A `preStop` sleep keeps the pod serving while its endpoint is removed. Then uvicorn drains in-flight requests. All of that has to finish before the kubelet's grace period runs out and it sends SIGKILL. If someone raises the drain time without raising the grace period, the kubelet kills the pod mid-drain, and nobody notices until a deploy drops requests. So the Deployment template refuses to render:

```yaml
# template/chart/templates/deployment.yaml
{{- $drain := int .Values.shutdown.drainTimeoutSeconds }}
{{- $sleep := int .Values.shutdown.preStopSleepSeconds }}
{{- if le (int .Values.shutdown.terminationGracePeriodSeconds) (add $drain $sleep) }}
{{- fail "shutdown.terminationGracePeriodSeconds must be greater than preStopSleepSeconds + drainTimeoutSeconds" }}
{{- end }}
```

The defaults are 10 seconds of sleep, 20 seconds of drain and a 40-second grace period. The `preStop` hook uses the native `sleep` lifecycle action (Kubernetes 1.30+), so the image doesn't need a `sleep` binary. The rendered-service CI checks the other end: it runs the image read-only, waits for its HEALTHCHECK, stops it with `docker stop`, and requires a `"shutdown complete"` log line and exit code 0 or 143, not 137 (SIGKILL).

### Least-privilege CI, enforced by tests

The generated workflow is a supply-chain surface for every service built from the template, so its hardening isn't just a convention. It is asserted on the rendered output. The publish job is the only place write permissions appear:

```yaml
# template/.github/workflows/ci.yml.jinja
  publish:
    name: push[% if enable_signing %] and sign[% endif %]
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    needs: [test, chart, image]
    ...
    permissions:
      contents: read
      packages: write
[%- if enable_signing %]
      id-token: write # Sigstore keyless signing (Fulcio certificate via OIDC)
[%- endif %]
```

`tests/test_render.py::test_generated_workflow_is_hardened` parses the rendered workflow for every preset and checks these things: top-level `permissions` is `{}`; every job has a timeout and explicit permissions; every `uses:` is pinned to a 40-character commit SHA; every checkout sets `persist-credentials: false`; no `run:` step contains a `${{ }}` expression (values go through `env:`, so nothing from an event payload is spliced into shell); and `id-token` and `cosign sign` appear exactly when signing was chosen. The trade-off is that SHA pins are unreadable on their own, so each carries a version comment, and Dependabot bumps the SHA and the comment together in generated services.

## How I tested it

The template is the product, so CI tests what it produces. All of this runs in `.github/workflows/ci.yml` on every push. The numbers are from the run on commit `680ce88` ([run 50501915825](https://github.com/Aleem8088/golden-path-service-template/actions/runs/50501915825)), and I re-ran the template tests locally as well.

**Template tests: 45 pytest tests** (`python -m pytest`, also `make test`).

- `tests/test_render.py`: 7 checks × 4 presets = 28. Expected files are present or absent per answer, no unrendered Jinja is left, all Python compiles, YAML and JSON parse, answers land in the chart, Dockerfile, Backstage entry, CODEOWNERS and SLO queries, the workflow is hardened (above), and the answers file records the source version.
- `tests/test_validators.py`: 15. That's 11 rejected answers and 4 accepted names.
- `tests/test_update.py`: 2. One renders v0.1.0, adds a `/ping` endpoint to the service, releases a v0.2.0 that adds a runbook section, runs `copier update`, and asserts that both changes are present, `_commit` is `v0.2.0` and there are no `.rej` files. The other flips `use_postgres` on through an update and checks that `db.py`, psycopg and the chart's `database` values appear.

**Rendered service matrix: 4 CI jobs**, one per preset. Each runs the service's *own* checks: ruff, `ruff format`, mypy `--strict` and pytest. The service test counts in that run were 23 (`minimal`), 24 (`default`), 31 (`postgres`) and 32 (`full`). The Postgres presets run their integration tests against a real PostgreSQL 18 service container. Then each job runs `helm lint --strict`, kubeconform on the chart in three value combinations (ServiceMonitor on; HPA, PDB and NetworkPolicy off; image by digest), actionlint on the generated workflow, `sloth validate` on `slo.yaml`, and `docker build`. Last, it runs the container read-only, checks that it runs as `10001:10001`, waits for HEALTHCHECK and checks for a clean SIGTERM exit.

**End-to-end on kind: 2 CI jobs** (`minimal` and `full`). `e2e/run.sh` builds the image, loads it into kind and installs the chart into a namespace labelled `pod-security.kubernetes.io/enforce=restricted`. For `full`, it deploys a throwaway PostgreSQL into a `db` namespace first. Then it runs `helm test`, which calls `/readyz` through the Service from inside the cluster, and curls `/healthz`, `/readyz`, `/api/v1/info` and `/metrics` through a port-forward. Finally it launches a pod in an `outside` namespace that must *fail* to reach the service. Both jobs logged `blocked as expected`, which shows the NetworkPolicy is enforced and not just present.

**Repo lint: 1 CI job.** It runs ruff on the template repo, actionlint on its workflow and shellcheck on the scripts.

Locally I run `make test`, `make check-rendered PRESET=full`, and `make e2e PRESET=full` against a kind cluster.

## What broke along the way

Two real things, both visible in the git log and the Actions history.

**Copier warned about shallow clones in CI.** `actions/checkout` fetches one commit by default. Copier renders from git (that is how it knows template versions), and on the rendered-service jobs it emitted `ShallowCloneWarning` against the checkout. The run passed, but a template whose whole value is versioning shouldn't render from a half-clone. The fix, in commit `b8b36d6`, was `fetch-depth: 0` on the jobs that render, with a comment explaining why.

**Dependabot's pip scan failed on the template sources.** The first scheduled pip update failed with `/template/requirements.txt not found`. Dependabot had walked into `template/`, found `template/requirements-dev.txt`, followed its include of `requirements.txt`, and that file only exists as `requirements.txt.jinja` until a service is rendered. The fix, in commit `680ce88`, was to exclude `template/**` from the pip ecosystem in this repo's `.github/dependabot.yml`. That leads to a limitation below: the pins inside `template/` are bumped by hand.

## Limitations and what I'd do next

These match the README.

- **Python/FastAPI only.** A real platform would offer a few languages. The chart, CI and docs would carry over; `src/` would not.
- **No lock file with hashes.** Requirements are exact `==` pins but not `--require-hashes`, because the dependency set depends on the answers. A service can add pip-tools or uv locking after generation.
- **Pins inside `template/` aren't bumped by Dependabot here**, because they live in `.jinja` files (see above). Generated services get Dependabot for their own copies. In this repo, the rendered-service CI catches breakage when I bump pins by hand.
- **The publish job isn't exercised by this repo's CI.** GHCR push, cosign signing and SBOM attestation need a real service repo with package write access on `main`. The workflow is linted and structurally tested, and the build, Trivy and SBOM steps before it are the same ones a service runs on every PR.
- **The e2e test doesn't deploy an OpenTelemetry collector or the Prometheus Operator.** Span export and log correlation are covered by unit tests with an in-memory exporter. The ServiceMonitor is validated against its CRD schema but never scraped. kind also has no metrics-server, so the HPA is checked for existence, not scaling.
- **The SLO targets (99.9%, and 99% under 500 ms) are starting points**, not numbers derived from user needs.
- **No release automation for the template itself.** Tags are cut by hand.

Next, I would add a second language skeleton that shares the chart and CI, generate a hash-locked requirements file after rendering, and add a scheduled job that renders the latest tag, runs `copier update` against a sample service repo and opens the resulting PR. That would test the update path end to end, the way a real service team would see it.

## Try it yourself

You need Python 3.12+ and git. Docker, Helm and kind are only needed for the image and chart steps.

```sh
python -m venv .venv && . .venv/bin/activate
pip install copier==9.19.1

copier copy --defaults --data-file presets/full.yml \
  https://github.com/Aleem8088/golden-path-service-template.git orders-api

cd orders-api
pip install -r requirements-dev.txt
make lint typecheck test       # ruff, mypy --strict, pytest
```

(`presets/full.yml` is relative to a clone of this repo. Drop `--defaults --data-file ...` to answer the questions yourself.)

To deploy to a local kind cluster the same way CI does, run this from a clone of the template repo:

```sh
kind create cluster
make e2e PRESET=full
```

Later, pull template changes into the service with `copier update --defaults`. [updating.md](updating.md) covers conflicts and pinning a version.

## Glossary

- **Golden path (paved road)**: the supported, pre-built way to do a common task, here creating a service, so teams get good defaults without having to research them.
- **Copier**: a project templating tool that, unlike cookiecutter, remembers which template version and answers a project came from, so it can update the project later.
- **Three-way merge**: combining two changes (the template's and yours) using their common ancestor (the old template render), so each side's edits are kept.
- **DNS-1123 label**: Kubernetes' naming rule for many objects: lowercase letters, digits and hyphens, starting and ending with an alphanumeric character.
- **Liveness vs readiness probe**: liveness failures restart the container; readiness failures only remove the pod from the Service's endpoints until it recovers.
- **NetworkPolicy (default-deny)**: a Kubernetes rule set that blocks all traffic to or from a pod except what is explicitly allowed.
- **SBOM (SPDX)**: a Software Bill of Materials, a machine-readable list of every package inside the image, in the SPDX format.
- **cosign keyless signing**: signing an image with a short-lived certificate issued by Sigstore against the CI job's OIDC identity, so no long-lived signing key exists.
- **Error budget and burn rate**: the failures an SLO allows over its window (0.1% for 99.9%), and how fast you are using them up. Burn-rate alerts page on fast burns and open tickets on slow ones.
- **Pod Security Standard (restricted)**: the strictest built-in Kubernetes pod policy: non-root, no privilege escalation, all capabilities dropped, a seccomp profile set.
