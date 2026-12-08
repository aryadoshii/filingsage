# FilingSage — everyday commands. `make up` is the only one you need to start.
.PHONY: up down restart logs ps test lint venv lock

# The test venv is built from the same lock files as the images (decision #43),
# and rebuilt whenever one of them changes.
PYTHON ?= python3.12
LOCKED := .venv/.locked

$(LOCKED): pyproject.toml requirements/api.lock requirements/dev.lock
	test -x .venv/bin/python || $(PYTHON) -m venv .venv
	.venv/bin/pip install -q -e ".[dev]" -c requirements/api.lock -c requirements/dev.lock
	@touch $(LOCKED)

up:        ## Start everything and open the dashboard (http://localhost:8501)
	@./scripts/up.sh

down:      ## Stop everything (your data is kept)
	docker compose down

restart:   ## Restart the app containers after a code change that needs it
	docker compose restart api worker beat ui

logs:      ## Follow the API, worker and dashboard logs
	docker compose logs -f api worker ui

ps:        ## Show the status of every service
	docker compose ps

venv: $(LOCKED)  ## Build or update .venv from the lock files

test: venv ## Run the test suite (needs Docker running)
	. .venv/bin/activate && pytest -q

lint: venv
	. .venv/bin/activate && ruff check src tests ui scripts

lock:      ## Upgrade: re-resolve every dependency and rewrite the lock files
	@./scripts/lock.sh
