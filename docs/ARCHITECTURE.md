# Architecture Reference — Akshay Kosh

This document is the deep technical reference for contributors and AI coding agents.
For user-facing setup and usage, see `README.md`.
For wiki page conventions, see `SCHEMA.md`.
For a quick routing guide, see `AGENTS.md`.

---

## Design Principles

### 1. Explicit

No hidden embeddings, no opaque vector databases. Every piece of knowledge is a readable `.md` file you can open, inspect, and fix directly.

### 2. Yours

All data lives on the user's local disk. Raw sources, compiled wiki, generated answers — plain files. No lock-in. Data is sent out only during explicit LLM API calls.

### 3. File Over App

Standard markdown + `[[wikilink]]` syntax. Any tool can process the output — grep, git, Obsidian, VS Code, or the built-in web UI. Zero proprietary tool dependencies.

### 4. BYOAI

Cloud LLM for compilation (OpenAI, Anthropic, or Google Gemini — user's choice). Local LLM for querying (Ollama or any OpenAI-compatible server). Both are swappable via `.env`. The wiki is the asset, not the AI.

### 5. Robust Despite LLMs

Every LLM output is validated against Pydantic models before disk write. Atomic file writes prevent corruption. Deterministic validation catches broken links and structural issues. The wiki never enters an invalid state.

### 6. Personal Data Separation

`raw/` and `wiki/` are `.gitignored`. The repo ships clean. `examples/` provides demo content that anyone can compile to see what the output looks like.

### 7. Personal Scale First

Akshay Kosh is designed for one person's kosh, or a small team's shared kosh when the source volume is modest. It deliberately avoids infrastructure needed for huge shared knowledge platforms: permissions, tenancy, vector databases, distributed indexing, enterprise search operations, and large-scale graph rendering.

---

## What NOT to build

These are explicitly out of scope — do not add them:

- Obsidian plugins or any Obsidian dependency
- Vector database (index.md navigation is sufficient at personal wiki scale)
- LangChain, LangGraph, or any agent framework
- Authentication or multi-user features
- Real-time collaboration
- Cloud storage or sync
- Enterprise-scale knowledge management features
- Electron / desktop wrapper or mobile app

---

## Architecture

```
raw/          ──[ cloud LLM, once ]──▶  wiki/         ──[ local LLM, free ]──▶  answers
your sources                            structured                              private
                                        markdown pages                          offline
```

```
akshay-kosh/
├── SCHEMA.md                  # Wiki conventions — compiler reads this at runtime
├── AGENTS.md                  # Routing guide for AI coding agents
├── README.md                  # User-facing documentation
├── .env / .env.example        # Configuration
├── Makefile                   # All common commands
├── Dockerfile                 # API service image
├── docker-compose.yml         # api + ollama + web
├── pyproject.toml             # Python project metadata (uv / PEP 621)
├── requirements.txt           # pip install path (used by Dockerfile)
├── tests.yaml                 # Declarative behavioral test spec
│
├── raw/                       # User's source documents (gitignored)
├── wiki/                      # LLM-compiled output (gitignored)
├── examples/
│   ├── raw/                   # 3 sample articles
│   ├── wiki/                  # Pre-compiled output from those samples
│   └── SCHEMA.md              # Example schema for AI/ML domain
│
├── src/
│   ├── utils.py               # Pydantic models, atomic I/O, validation
│   ├── compiler.py            # Cloud LLM: raw/ → wiki/
│   ├── agent.py               # Local LLM: question → answer via wiki
│   └── server.py              # FastAPI: wraps compiler and agent for HTTP
│
├── tests/                     # pytest suite (144 tests, all mocked)
├── web/                       # Vite + React + Tailwind frontend
└── docs/
    ├── ARCHITECTURE.md        # This file
    └── dev-history/           # Pre-build planning notes (informational)
```

---

## Component Reference

### `src/utils.py` — Foundation

Pure deterministic Python. No LLM calls.

**`Settings`** (Pydantic `BaseSettings`, loads from `.env`):

| Field | Type | Default |
|---|---|---|
| `compiler_provider` | `str` | `"openai"` |
| `compiler_model` | `str` | `"gpt-4o"` |
| `openai_api_key` | `str` | `""` |
| `anthropic_api_key` | `str` | `""` |
| `google_api_key` | `str` | `""` |
| `local_llm_api` | `Literal["ollama","openai"]` | `"ollama"` |
| `local_llm_supports_tools` | `bool` | `False` |
| `local_llm_api_key` | `str` | `""` |
| `local_llm_base_url` | `str` | `"http://localhost:11434"` |
| `local_llm_model` | `str` | `"qwen2.5:7b"` |
| `raw_dir` | `str` | `"./raw"` |
| `wiki_dir` | `str` | `"./wiki"` |
| `schema_path` | `str` | `"./SCHEMA.md"` |
| `server_host` | `str` | `"127.0.0.1"` |
| `server_port` | `int` | `8000` |

**Pydantic models**:
- `PageType` enum: `concept | entity | comparison | qa | answer`
- `SourceRef`: `filename` + `hash` (8-char SHA-256)
- `PageFrontmatter`: `title`, `type`, `tags`, `sources`, `related`, `confidence`, `created`, `updated`, `summary`
- `WikiPage`: `frontmatter` + `body`. Has `to_markdown()` / `from_markdown()`
- `LogEntry`: `timestamp`, `operation`, `subject`, `source`, `pages_created`, `pages_updated`, `hash`. Has `to_markdown()`
- `IndexEntry`: `name`, `summary`, `page_type`

**File operations**:
- `file_hash(filepath) -> str` — SHA-256, first 8 hex chars
- `atomic_write(filepath, content)` — write to `.tmp`, then `os.replace()`. Never leaves corrupted state.
- `read_file(filepath) -> str` — safe read, returns `""` if missing
- `ensure_wiki_structure(wiki_dir)` — create dirs and seed `index.md` / `log.md` if absent

**Index + log**:
- `parse_index(wiki_dir) -> dict[str, list[IndexEntry]]`
- `rebuild_index(wiki_dir, sections) -> str`
- `add_to_index(wiki_dir, entries)`
- `append_log(wiki_dir, entry)`

**Validation (deterministic)**:
- `extract_wikilinks(text) -> list[str]`
- `find_all_wiki_pages(wiki_dir) -> dict[str, str]`
- `validate_wiki(wiki_dir) -> list[str]` — checks: every page in index has a file, every file is in index, all `[[wikilinks]]` resolve, all frontmatter validates
- `get_ingested_hashes(wiki_dir) -> set[str]`
- `find_unprocessed_files(raw_dir, wiki_dir) -> list[tuple[filepath, hash]]`

---

### `src/compiler.py` — Cloud LLM Compilation

CLI: `python -m src.compiler {ingest|compile|lint}`

**`_call_provider(system, user, expect_json) -> str`** — dispatches to:
- `openai` → `openai.OpenAI(...).chat.completions.create(response_format={"type":"json_object"})`
- `anthropic` → `anthropic.Anthropic(...).messages.create(...)`
- `gemini` / `google` → `google.genai.Client(...).models.generate_content(config=GenerateContentConfig(response_mime_type="application/json"))`

3 retries with exponential backoff (2s, 4s, 8s). Strips markdown code fences before JSON parsing.

**Ingest workflow**:
1. Compute SHA-256; skip if already in `log.md`
2. Read `SCHEMA.md` + current `wiki/index.md`
3. Call cloud LLM; expect JSON:
```json
{
  "new_pages":     [{ "filename", "frontmatter", "body" }],
  "updated_pages": [{ "filename", "action": "append|revise", "content", "reason" }],
  "qa_pairs":      [{ "filename", "frontmatter", "body" }],
  "index_entries": [{ "name", "summary", "page_type" }]
}
```
4. Validate every page against `PageFrontmatter` — reject any that fail
5. `atomic_write()` all new pages; merge updates into existing pages
6. `add_to_index()` + `append_log()`
7. Run `validate_wiki()` and report issues

**Lint workflow**: deterministic `validate_wiki()` first, then cloud LLM review of index + page samples for contradictions, orphans, thin articles, missing cross-references. Returns suggestions only — does not auto-apply.

---

### `src/agent.py` — Local LLM Querying

CLI: `python -m src.agent ask "..." [--save]`

**`_call_chat_api(messages, tools=None)`** — single dispatcher:
- `LOCAL_LLM_API=ollama` → `POST {LOCAL_LLM_BASE_URL}/api/chat`
- `LOCAL_LLM_API=openai` → `POST {LOCAL_LLM_BASE_URL}/v1/chat/completions`

Both paths return the same Ollama-shaped envelope `{"message": {"role", "content", "tool_calls"}}` so all callers are backend-agnostic. The OpenAI path normalizes via `_normalize_openai_choice_to_chat_message()`.

Tool support:
- Ollama: auto-detected via `GET /api/show?name=<model>`
- OpenAI-compat: opt-in via `LOCAL_LLM_SUPPORTS_TOOLS=true` (requires `llama-server --jinja`)

**Two-step query** (fallback when tools unavailable):
1. Read `wiki/index.md`; ask model for relevant page names as JSON `{"pages": [...]}`
2. Load pages (cap at 5); ask model to synthesize answer
3. If JSON parse fails, fall back to keyword matching against page names

**Tool-calling query**:
- Defines `search_wiki(query)` tool — keyword scoring against page names, summaries, body previews; returns top 5 matches
- Loop: send question → execute `tool_calls` → append `role: "tool"` messages → repeat until text response
- Capped at `MAX_TOOL_ITERATIONS = 5`

HTTP: `httpx` synchronous, 120-second timeout. Clear `RuntimeError` on connect/timeout/HTTP failures.

---

### `src/server.py` — FastAPI Backend

Run: `uvicorn src.server:app`

| Endpoint | Method | Description |
|---|---|---|
| `/api/chat` | POST | `{question, save}` → `{answer, sources, saved_as}` |
| `/api/wiki/pages` | GET | Index parsed into sections |
| `/api/wiki/pages/{section}/{name}` | GET | Page frontmatter + body + rendered HTML |
| `/api/wiki/graph` | GET | `{nodes, edges}` from wikilink extraction |
| `/api/wiki/stats` | GET | Page counts, word count, last updated |
| `/api/compiler/ingest` | POST | `{filepath}` inside `RAW_DIR` → triggers ingest workflow |

CORS enabled for `localhost:5173` (Vite dev). Markdown rendered with `fenced_code`, `tables`, `toc` extensions. `[[wikilinks]]` resolved to `/wiki/{section}/{name}` hrefs.

Security constraints:
- The default host is `127.0.0.1`; the API is intended for personal localhost use.
- `/api/compiler/ingest` resolves paths against `RAW_DIR` and rejects paths outside it, because compilation sends file content to the configured cloud LLM.
- There is intentionally no built-in authentication. If exposed beyond localhost, users must provide their own trusted auth/proxy.

---

### `web/` — React Frontend

Vite + React 18 + Tailwind CSS. Three views via top nav tabs.

- **Wiki** — sidebar tree (Concepts / Entities / Comparisons / QA / Answers) + markdown viewer. Wikilinks clickable. Frontmatter metadata shown in header. Search filters sidebar.
- **Chat** — question input → `/api/chat` → answer + sources. "+ Save to wiki" button.
- **Graph** — D3 force-directed. Nodes colored by page type. Clickable → navigate to page. Zoom/pan.

---

## Robustness Invariants

These must hold after every change:

1. **Atomic writes only** — always use `atomic_write()`, never write directly to destination path
2. **Pydantic-validate before write** — reject and log invalid frontmatter; never persist it
3. **Backend-agnostic local agent** — `_call_chat_api` must always return the Ollama envelope regardless of which API was called
4. **SHA-256 dedup** — `compile` must skip files whose hash appears in `log.md`
5. **Agent loop guard** — `MAX_TOOL_ITERATIONS = 5`; never run unbounded
6. **Graceful failure messages** — missing API key → name the env var; LLM unreachable → show the URL tried
7. **`raw/` and `wiki/` never committed** — enforced by `.gitignore`
8. **HTTP ingest is RAW_DIR-only** — never allow the API to compile arbitrary local paths
9. **Localhost by default** — personal server commands bind to `127.0.0.1` unless the user intentionally exposes them
