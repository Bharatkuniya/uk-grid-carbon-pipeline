# Run the container as you, so it can write to ./data and ./reports on Linux.
export HOST_UID := $(shell id -u)
export HOST_GID := $(shell id -g)

.PHONY: install test lint up run report down

install:        ## Create a virtualenv and install dependencies
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

test:           ## Unit tests (integration tests run too if DATABASE_URL is set)
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check src tests

up:             ## Start PostgreSQL in Docker
	docker compose up -d db

run:            ## Load the last 7 days into the local database
	docker compose run --rm pipeline --days 7

report:         ## Build reports/index.html from the database
	docker compose run --rm --entrypoint python pipeline -m gridcarbon.report

down:
	docker compose down
