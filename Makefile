.PHONY: setup ingest compile lint watch serve serve-dev ask ask-save \
        export docker-up docker-down docker-pull-model demo test

# ── Python interpreter resolution ─────────────────────────────────────────────
# Prefer `uv run python` so the project's .venv is always used regardless of
# which interpreter is on PATH. Fall back to `python3` (macOS / Linux), then
# `python` (Windows). Override with `make <target> PYTHON=python3.12` etc.
PYTHON ?= $(shell if command -v uv >/dev/null 2>&1; then echo "uv run python"; \
                  elif command -v python3 >/dev/null 2>&1; then echo "python3"; \
                  else echo "python"; fi)

# ── Setup ─────────────────────────────────────────────────────────────────────

## Install Python deps and create required directories.
setup:
	uv sync 2>/dev/null || pip install -r requirements.txt
	mkdir -p raw wiki
	@cp -n .env.example .env 2>/dev/null && echo "Created .env — add your API keys." || true
	@echo ""
	@echo "Next steps:"
	@echo "  1. Edit .env and set ANTHROPIC_API_KEY (or OPENAI_API_KEY)."
	@echo "  2. Pick a local LLM backend (see README \"Local LLM backends\"):"
	@echo "       - Ollama (default):     ollama pull qwen2.5:7b"
	@echo "       - llama-server:         set LOCAL_LLM_API=openai and LOCAL_LLM_BASE_URL=http://127.0.0.1:8080"
	@echo "  3. Try the demo wiki:        make demo"
	@echo "  4. Start the dev servers:    make serve-dev"

# ── Compilation ───────────────────────────────────────────────────────────────

## Ingest a single file: make ingest FILE=raw/my-article.md
ingest:
ifndef FILE
	$(error Usage: make ingest FILE=<path-to-raw-file>)
endif
	$(PYTHON) -m src.compiler ingest $(FILE)

## Process all unprocessed files in RAW_DIR (default ./raw).
compile:
	$(PYTHON) -m src.compiler compile

## Run wiki health checks (deterministic + LLM review).
lint:
	$(PYTHON) -m src.compiler lint

## Watch raw/ for new files and auto-ingest them as they arrive.
## Ctrl+C to stop. Requires the watchfiles package (included in deps).
watch:
	$(PYTHON) -m src.watcher

# ── Running ───────────────────────────────────────────────────────────────────

## Start the FastAPI server only (production-style, no reload).
serve:
	$(PYTHON) -m uvicorn src.server:app --host 127.0.0.1 --port 8000

## Start FastAPI (reload) and the Vite dev server side-by-side.
## API on :8000, web UI on :5173 (Vite proxies /api to :8000).
serve-dev:
	@echo "Starting FastAPI on :8000 and Vite on :5173"
	$(PYTHON) -m uvicorn src.server:app --reload --host 127.0.0.1 --port 8000 &
	cd web && npm install --silent && npm run dev

## Ask a question via CLI: make ask Q="What is RAG?"
ask:
ifndef Q
	$(error Usage: make ask Q="<your question>")
endif
	$(PYTHON) -m src.agent ask "$(Q)"

## Ask and save the answer to wiki/answers/: make ask-save Q="..."
ask-save:
ifndef Q
	$(error Usage: make ask-save Q="<your question>")
endif
	$(PYTHON) -m src.agent ask "$(Q)" --save

# ── Export ────────────────────────────────────────────────────────────────────

## Export the compiled wiki to a zip file: make export
## Output: wiki-export-YYYY-MM-DD.zip in the project root.
export:
	@DATE=$$(date +%Y-%m-%d) && \
	 zip -r "wiki-export-$$DATE.zip" wiki/ SCHEMA.md && \
	 echo "Exported to wiki-export-$$DATE.zip"

# ── Docker ────────────────────────────────────────────────────────────────────

## Start all services with Docker Compose (api + ollama + web).
docker-up:
	docker compose up -d
	@echo "API:     http://localhost:8000"
	@echo "Web UI:  http://localhost:3000"

## Stop all Docker services.
docker-down:
	docker compose down

## Pull the default Ollama model inside the Docker container.
## Run this once after `make docker-up` before asking questions.
docker-pull-model:
	docker compose exec ollama ollama pull qwen2.5:7b

# ── Demo ──────────────────────────────────────────────────────────────────────

## Copy the bundled example sources into raw/ and compile them.
## Works locally and inside the Docker api container (examples/ is mounted ro).
demo:
	@echo "Seeding raw/ with bundled examples and compiling..."
	@mkdir -p raw
	@cp -n examples/raw/transformer-attention-explained.md raw/ 2>/dev/null || true
	@cp -n examples/raw/rag-vs-finetuning-tradeoffs.md      raw/ 2>/dev/null || true
	@cp -n examples/raw/prompt-engineering-techniques.md    raw/ 2>/dev/null || true
	$(PYTHON) -m src.compiler compile
	@echo ""
	@echo "Done. Browse the wiki with:  make serve-dev"

# ── Tests ─────────────────────────────────────────────────────────────────────

## Run the full pytest suite.
test:
	$(PYTHON) -m pytest -q
