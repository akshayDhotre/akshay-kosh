# AGENTS.md

Routing file for AI coding agents working on this repo.

Akshay Kosh (अक्षयकोश — inexhaustible treasury) is a framework for building a personal **kosh**: a private, ever-growing knowledge base. It is not a central branded knowledge base; each user builds their own kosh. A cloud LLM compiles raw documents into a structured markdown wiki; a local LLM (Ollama or an OpenAI-compatible server such as `llama-server`) answers questions from that wiki.

## How to work in this repo

- The codebase is implemented and tested. Do **not** scaffold from scratch.
- `docs/ARCHITECTURE.md` — architecture and component-level specification. Read first for context.
- `SCHEMA.md` — wiki page conventions and frontmatter contract. The compiler embeds this file into its system prompt at runtime, so changing it changes compilation behavior.
- `tests.yaml` — declarative behavioral contract. Every change must keep `make test` green.
- `README.md` — end-user setup, configuration, and daily usage.

## Source modules (single responsibility)

- `src/utils.py` — Pydantic models, atomic file I/O, index parsing, wiki validation. No LLM calls; deterministic. Settings (`.env`-backed) live here.
- `src/compiler.py` — cloud LLM ingests raw sources into `wiki/`. `_call_provider` dispatches to OpenAI, Anthropic, or Google Gemini (`google-genai`) based on `COMPILER_PROVIDER`. Pydantic validates every page before write. CLI: `python -m src.compiler {ingest|compile|lint}`.
- `src/agent.py` — local LLM Q&A. `_call_chat_api` dispatches to Ollama `/api/chat` or OpenAI `/v1/chat/completions` based on `LOCAL_LLM_API`. CLI: `python -m src.agent ask "..." [--save]`.
- `src/server.py` — FastAPI wrapping the agent and exposing wiki browsing, graph, stats, validation, and ingest endpoints. Run with `uvicorn src.server:app`.
- `web/` — Vite + React + Tailwind frontend (Wiki / Chat / Graph tabs). Vite dev server proxies `/api` to FastAPI.

## Key invariants

- **Atomic writes only.** Use `atomic_write` from `utils.py`. Never write directly to a destination path.
- **Pydantic-validate all LLM output before disk write.** Reject and log; never persist invalid frontmatter.
- **Backend-agnostic local agent.** The local LLM client (`_call_chat_api`) must keep returning the Ollama-shaped `{"message": {"role", "content", "tool_calls"}}` envelope regardless of which API was called, so callers stay simple.
- **Zero proprietary dependencies.** No Obsidian plugins, no paywalled tools. The only external services are LLM API calls explicitly initiated by the user.
- **`raw/` and `wiki/` are .gitignored.** User data must not leak into commits.

## Where the real value is

The highest-leverage files in this repo are:

1. **`SCHEMA.md`** — controls what the compiler produces. Adding a page type, changing the body structure, or refining the wikilink conventions here affects every future compilation. This is the primary contribution surface.
2. **`src/compiler.py`** — the LLM prompts, the JSON schema the compiler expects, and the page merge logic. Better prompts = better wiki quality.
3. **`src/agent.py`** — the `search_wiki` scoring, the two-step fallback, answer synthesis. Improvements here make queries smarter.

**`web/`** is infrastructure — do not modify it unless a task explicitly requires a UI change. The React frontend is intentionally stable and mostly untouched by contributors.

## When making changes

- Prefer editing existing files over creating new ones.
- Keep `requirements.txt` and `pyproject.toml` versions aligned (Dockerfile uses `requirements.txt`).
- Update `tests/` whenever module-level behavior changes; do not leave `tests.yaml` and `tests/` out of sync.
- Run `make test` before claiming a change is done.
