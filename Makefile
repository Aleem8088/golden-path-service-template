PYTHON ?= python3
PRESET ?= full
OUT ?= out

.PHONY: install lint test render check-rendered e2e clean

install: ## Install template tooling (copier, pytest, ruff)
	$(PYTHON) -m pip install -r requirements-dev.txt

lint: ## Lint this repo: ruff, actionlint, shellcheck
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
	actionlint
	shellcheck e2e/run.sh scripts/install-tool.sh

test: ## Template tests: render every preset, validators, copier update
	$(PYTHON) -m pytest

render: ## Render one preset into out/<preset> (PRESET=minimal|default|postgres|full)
	$(PYTHON) scripts/render.py --out $(OUT) $(PRESET)

check-rendered: render ## Run the rendered service's own checks + docker build
	cd $(OUT)/$(PRESET) && $(PYTHON) -m pip install -r requirements-dev.txt \
	  && $(MAKE) check PYTHON=$(PYTHON) && $(MAKE) docker-build

e2e: render ## Deploy the rendered preset to the current kind cluster
	e2e/run.sh $(OUT)/$(PRESET)

clean:
	rm -rf $(OUT) .pytest_cache .ruff_cache
