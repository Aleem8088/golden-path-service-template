# golden-path-service-template

[![ci](https://github.com/Aleem8088/golden-path-service-template/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Aleem8088/golden-path-service-template/actions/workflows/ci.yml)

A platform-engineering "golden path" for new services. It's a
[Copier](https://copier.readthedocs.io) template, and the Python/FastAPI
service it generates is deployable to Kubernetes from its first commit. That
means probes, JSON logs, metrics, tracing, a hardened container, a Helm chart
with HPA/PDB/NetworkPolicy, a signed-image CI pipeline, SLOs, a runbook and a
Backstage entry, all already working before anyone writes business logic.

![How golden-path-service-template works: animated data flow](docs/img/how-it-works.svg)

[Read the full write-up](docs/blog.md). For sharing, there is a GIF version at
[docs/img/how-it-works.gif](docs/img/how-it-works.gif).

I built this from scratch as a portfolio project. The services it renders are
sample services (`hello-api`, `orders-api`, ...), not anything running in
production.

## The problem

Every new service starts the same way. Someone copies the last service, half
of what they copied is out of date, and the parts nobody understood (probes,
shutdown handling, NetworkPolicy, CI permissions) get dropped. Six months
later the platform team is chasing the same gaps across twenty repos.

I wanted the opposite: one place where the "boring but important" decisions
are made once, written down ([docs/paved-road.md](docs/paved-road.md)), tested
in CI, and then pushed out to every service again with `copier update` when they
improve.

## What you get

```text
copier copy gh:Aleem8088/golden-path-service-template payments-api
```

The questions are **service name**, **owning team**, **port**,
**PostgreSQL?** and **tracing?**, plus a one-line description, the GitHub org
(for CODEOWNERS and the GHCR path) and whether to **sign images**. Answers are
validated (DNS-1123 names, team slugs, unprivileged ports) before anything
is written.

| Area | In the generated service |
|---|---|
| App | FastAPI, `/healthz` (liveness), `/readyz` (dependency checks with timeouts), graceful shutdown, `APP_*` config validated by pydantic-settings |
| Observability | JSON logs with request id and trace id, Prometheus RED metrics by route template, OpenTelemetry (OTLP/HTTP) when enabled |
| PostgreSQL (optional) | psycopg 3 async pool that doesn't block startup, readiness check, chart wiring to a Secret, egress rule |
| Quality | pytest (incl. a real SIGTERM test of the entrypoint and Postgres integration tests), ruff, mypy `--strict` |
| Container | multi-stage, digest-pinned `python:3.14-slim`, uid 10001, read-only-root friendly, allow-list `.dockerignore`, HEALTHCHECK |
| Helm chart | startup/liveness/readiness probes, requests + memory limit, HPA, PDB, restricted securityContext, NetworkPolicy, ServiceMonitor toggle, values schema, `helm test` hook |
| CI (generated) | `permissions: {}`, SHA-pinned actions, tests, lint, helm lint + kubeconform, image build, Trivy, SPDX SBOM, and on `main`: push to GHCR, cosign keyless signing, SBOM attestation |
| Ops | `slo.yaml` (Sloth: availability + latency, burn-rate alerts), `docs/runbook.md`, Backstage `catalog-info.yaml`, CODEOWNERS, Dependabot |

## Architecture

```mermaid
flowchart LR
    subgraph template["golden-path-service-template (this repo)"]
        Q[copier.yml<br/>questions + validators] --> T[template/<br/>Jinja files, conditional modules]
        P[presets/*.yml<br/>answer combinations] -.CI renders.-> T
    end

    T -- "copier copy" --> S
    T -- "copier update<br/>(3-way merge)" --> S

    subgraph S["generated service repo"]
        APP[src/: FastAPI app<br/>health, metrics, logs, tracing, db]
        CH[chart/: Deployment, Service, HPA,<br/>PDB, NetworkPolicy, ServiceMonitor]
        CI[.github/workflows/ci.yml]
        OPS[slo.yaml, runbook,<br/>catalog-info.yaml, CODEOWNERS]
    end

    CI -- "test, lint, build,<br/>Trivy, SBOM" --> IMG[(GHCR image<br/>signed + SBOM attested)]
    IMG --> K8S[Kubernetes]
    CH --> K8S
    K8S -- "/metrics" --> PROM[Prometheus + Sloth rules]
    K8S -- OTLP --> OTEL[OTel collector]
    OPS -.-> BS[Backstage catalog]
```

## Quickstart

You need Python 3.12+ and git. Docker, Helm and kind are only needed for the
image/chart steps.

```sh
python -m venv .venv && . .venv/bin/activate
pip install copier==9.19.1

# Interactive:
copier copy https://github.com/Aleem8088/golden-path-service-template.git my-service

# Or non-interactive with one of the presets:
copier copy --defaults --data-file presets/full.yml \
  https://github.com/Aleem8088/golden-path-service-template.git orders-api

cd orders-api
pip install -r requirements-dev.txt
make lint typecheck test       # ruff, mypy --strict, pytest
make docker-build              # needs Docker
make helm-lint                 # needs helm + kubeconform
```

Deploy it to a local kind cluster the same way CI does (from a clone of this
repo):

```sh
kind create cluster
make e2e PRESET=full           # renders, builds, loads, helm installs, helm test, curls
```

Pulling template changes into an existing service:

```sh
cd orders-api
copier update --defaults       # 3-way merge; your edits are kept
```

More in [docs/updating.md](docs/updating.md).

## How it's tested

The template is the product, so CI tests what it produces, not just itself.
Everything below runs in [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

1. **Template tests** (`tests/`, pytest). Every preset is rendered from a
   tagged throwaway copy of the repo, then checked: conditional files are
   present or absent per answer, no unrendered Jinja is left, all Python
   compiles, YAML/JSON parses, answers land in the chart, Dockerfile,
   Backstage entry, CODEOWNERS and SLOs. The generated workflow is checked
   for `permissions: {}`, per-job permissions, SHA pinning,
   `persist-credentials: false` and no `${{ }}` inside `run:`. Bad answers
   must be rejected. Two `copier update` tests: one releases a v0.2.0 of the
   template and checks that the update lands while the service's own edit
   survives, the other flips `use_postgres` on through an update.
2. **Rendered service matrix**, one job per preset (`minimal`, `default`,
   `postgres`, `full`). Each one runs the service's own ruff, `ruff format`,
   mypy and pytest (Postgres presets get a real PostgreSQL service container
   for the integration tests), `helm lint --strict`, kubeconform on the chart
   in three value combinations (ServiceMonitor on, HPA/PDB/NetworkPolicy off,
   image by digest), actionlint on the generated workflow, `sloth validate` on
   `slo.yaml`, `docker build`, then runs the image read-only and waits for
   its HEALTHCHECK, checks it runs as `10001:10001` and exits 0 on SIGTERM.
3. **End-to-end on kind** (`minimal` and `full`). The rendered service is built
   and loaded into kind and installed with Helm into a namespace that
   **enforces the restricted Pod Security Standard**. For `full`, a throwaway
   PostgreSQL is deployed in another namespace and the NetworkPolicy is
   narrowed to it. Then `helm test` calls `/readyz` through the Service from
   inside the cluster; `/healthz`, `/readyz`, `/api/v1/info` and `/metrics` are
   curled through a port-forward; and a pod in a different namespace must
   fail to reach the service, which proves the NetworkPolicy is enforced
   rather than just present.
4. **Repo lint**: ruff, actionlint on this repo's workflow, shellcheck on the
   scripts.

Locally: `make test` (template tests), `make check-rendered PRESET=full`, and
`make e2e PRESET=full` against a kind cluster.

## Design decisions and trade-offs

The long version, one paragraph per default, is
[docs/paved-road.md](docs/paved-road.md). The ones I'd want to discuss in a
review:

- **Copier, not cookiecutter.** The point of a golden path is that it keeps
  paying off after day one. Copier records the template version and answers,
  so improvements reach existing services as a reviewable diff.
- **`[[ ]]` / `[% %]` Jinja delimiters.** Helm templates and GitHub Actions
  both use `{{ }}`. Changing Copier's delimiters means chart templates are
  plain files (copied verbatim, lintable on their own) instead of a sea of
  `{% raw %}`.
- **One chart for every answer combination.** The chart templates aren't
  Jinja at all; the optional parts (`database`, `tracing`) are driven by
  values that only exist when the feature was chosen. Fewer template
  branches to test.
- **Liveness never checks dependencies.** A database outage should take pods
  out of rotation, not restart them in a loop.
- **No CPU limit by default, memory limit yes.** CPU throttling costs latency;
  OOM is the safer failure.
- **Default-deny NetworkPolicy shipped on.** It's harder to add later than to
  loosen now. Tracing and PostgreSQL add their own egress rules.
- **Signing is a question, not a given.** Keyless cosign uses the public
  Sigstore instance, which some organisations can't use.
- **Pins everywhere, Dependabot on everything pinned.** Actions by SHA, base
  image by digest, Python deps with `==`, tool binaries by SHA-256.

## Limitations and what's not done

- **Python/FastAPI only.** A real platform would offer a few languages; the
  chart, CI and docs would carry over, the `src/` part would not.
- **No lock file with hashes.** Requirements are exact pins but not
  `--require-hashes`, because the dependency set depends on the answers. A
  service can add pip-tools/uv locking after generation.
- **Pins inside `template/` are not bumped by Dependabot here.** They live in
  `.jinja` files Dependabot can't parse. Generated services do get Dependabot
  for their own copies; in this repo the pins are bumped by hand and the
  rendered-service CI catches breakage.
- **The publish job (GHCR push, cosign signing, SBOM attestation) is not
  exercised by this repo's CI**, since that needs a real service repo with
  package write access on `main`. The workflow is linted with actionlint and
  structurally tested; the build, Trivy and SBOM steps before it are the same
  ones a service runs on every PR.
- **The e2e test doesn't deploy an OpenTelemetry collector or Prometheus
  Operator.** Span export and log correlation are covered by unit tests with an
  in-memory exporter; the ServiceMonitor is validated against its CRD schema
  with kubeconform but not scraped.
- **HPA in kind has no metrics-server**, so the e2e test checks that the HPA
  exists, not that it scales.
- **SLO targets (99.9% / 99% under 500 ms) are starting points**, not numbers
  derived from user needs.
- **No release automation for the template itself**; tags are cut by hand
  (see [docs/updating.md](docs/updating.md)).

## Repo layout

```text
copier.yml                 questions, validators, Jinja delimiters
template/                  everything that gets rendered into a service
  src/[[ package_name ]]/  FastAPI app (tracing.py / db.py are conditional files)
  tests/                   the service's own tests
  chart/                   Helm chart (plain Helm templates, values.yaml is Jinja)
  .github/                 generated CI workflow, Dependabot, CODEOWNERS
  Dockerfile.jinja, slo.yaml.jinja, catalog-info.yaml.jinja, docs/runbook.md.jinja
presets/                   answer files CI renders (minimal, default, postgres, full)
tests/                     template tests: render, validators, copier update
scripts/render.py          render presets locally / in CI
scripts/install-tool.sh    checksum-verified installs of kubeconform, actionlint
e2e/                       kind deploy script, throwaway Postgres, values override
docs/paved-road.md         why each default exists
docs/updating.md           copier update for service teams and maintainers
```

## License

MIT, see [LICENSE](LICENSE).
