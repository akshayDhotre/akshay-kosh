# Build Your Kosh — Power User Guide

*Akshay Kosh means inexhaustible treasury. This guide helps you build your own kosh.*

For platform-specific setup, alternative backends, Docker internals, and everything the main README deliberately left out.

---

## Table of contents

- [Platform-specific setup](#platform-specific-setup)
- [Local LLM backends](#local-llm-backends)
- [Cloud LLM providers](#cloud-llm-providers)
- [Full configuration reference](#full-configuration-reference)
- [Docker setup](#docker-setup)
- [How the agent actually works](#how-the-agent-actually-works)
- [How the compiler actually works](#how-the-compiler-actually-works)
- [Wiki internals](#wiki-internals)
- [Privacy deep dive](#privacy-deep-dive)
- [Troubleshooting](#troubleshooting)

---

## Platform-specific setup

### macOS (Apple Silicon — recommended native path)

Apple Silicon runs both Ollama and llama-server with Metal GPU acceleration. Docker on Mac does not expose the GPU — the bundled Ollama container runs on CPU and is noticeably slow. Use native.

```bash
# Python via uv (recommended)
brew install uv
uv --version

# Or via Homebrew Python
brew install python@3.12

# Node.js for the web UI
brew install node

# Ollama
brew install ollama
ollama serve &           # start in background
ollama pull qwen2.5:7b

# Clone and set up
git clone https://github.com/akshaykumar-ak/akshay-kosh
cd akshay-kosh
make setup
```

### macOS (Intel)

Same steps as Apple Silicon. Metal acceleration is available but less powerful. A 7B model is still usable; expect ~5–10 tokens/sec.

### Linux (NVIDIA GPU)

```bash
# uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# Node.js (via nvm is cleanest)
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.7/install.sh | bash
nvm install 20

# Ollama
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:7b

# Clone and set up
git clone https://github.com/akshaykumar-ak/akshay-kosh
cd akshay-kosh
make setup
```

For NVIDIA GPU in Docker, see the [Docker setup](#docker-setup) section.

### Windows

**Option A — WSL2 (recommended):** Install WSL2 with Ubuntu, then follow the Linux instructions inside the WSL shell. Run Ollama either on Windows (it ships a native installer with CUDA) and point `LOCAL_LLM_BASE_URL` at the Windows host IP from WSL, or install Ollama inside WSL itself.

**Option B — Native PowerShell:** Install Python 3.12+ and Node 20+ from their official installers. Then:

```powershell
git clone https://github.com/akshaykumar-ak/akshay-kosh
cd akshay-kosh

# Option 1: install make, then use it normally
winget install GnuWin32.Make    # restart terminal after
make setup

# Option 2: use the included batch script (no make needed)
.\setup.bat
```

Run commands without Make using the underlying Python calls:
```powershell
python -m src.compiler compile
python -m src.agent ask "your question"
uvicorn src.server:app --reload --port 8000
```

For NVIDIA GPU on Windows, prefer **native Ollama** — it ships with CUDA support out of the box and is faster than the Docker path.

---

## Local LLM backends

The agent supports two wire formats, selected by `LOCAL_LLM_API` in `.env`. Both paths produce identical answers — the difference is which HTTP API the local server exposes.

### Ollama (`LOCAL_LLM_API=ollama`)

Default. Uses Ollama's native `/api/chat` endpoint. Tool-calling support is auto-detected by querying `/api/show?name=<model>`.

```env
LOCAL_LLM_API=ollama
LOCAL_LLM_BASE_URL=http://localhost:11434
LOCAL_LLM_MODEL=qwen2.5:7b
```

Ollama model recommendations:

| Model | Size | Notes |
|---|---|---|
| `qwen2.5:7b` | ~5 GB | Default. Good instruction following, decent tool calls. |
| `qwen2.5:14b` | ~9 GB | Noticeably better synthesis and reasoning. |
| `llama3.2:3b` | ~2 GB | Fast, low RAM, weaker at complex questions. |
| `mistral:7b` | ~5 GB | Strong at following structured prompts. |

```bash
ollama pull qwen2.5:14b
# then update LOCAL_LLM_MODEL=qwen2.5:14b in .env
```

### llama-server from llama.cpp (`LOCAL_LLM_API=openai`)

Exposes an OpenAI-compatible `/v1/chat/completions` endpoint. Best choice if you want to run a specific GGUF from Hugging Face, have a GPU not supported by Ollama, or want direct model control (context size, quantization, batch size). A good lightweight starting model is `ggml-org/gemma-4-E2B-it-GGUF`.

```bash
# Install
brew install llama.cpp                    # macOS / Linux Homebrew
# winget install ggerganov.llama.cpp      # Windows
# Or download binary from: https://github.com/ggml-org/llama.cpp/releases

# Start — downloads model from Hugging Face on first run
llama-server -hf ggml-org/gemma-4-E2B-it-GGUF --port 8080

# Or with a local GGUF file:
llama-server -m ~/models/mistral-7b-instruct-q4_k_m.gguf --port 8080 --ctx-size 8192

# Smoke-test (must use POST — GET returns 404)
curl -s http://127.0.0.1:8080/v1/models
curl -s -X POST http://127.0.0.1:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"local-model",
       "messages":[{"role":"user","content":"Say hi."}],
       "stream":false}'
```

`.env` for llama-server:

```env
LOCAL_LLM_API=openai
LOCAL_LLM_BASE_URL=http://127.0.0.1:8080    # note: no /v1 — the agent appends the path
LOCAL_LLM_MODEL=local-model              # often ignored by llama-server, but required by request shape
# LOCAL_LLM_SUPPORTS_TOOLS=true          # only if server+model reliably handle tool_calls
# LOCAL_LLM_API_KEY=secret               # if started with --api-key
```

**Tool calling with llama-server:** Most models need `--jinja` flag for reliable tool call support:

```bash
llama-server -hf bartowski/Mistral-7B-Instruct-v0.3-GGUF --port 8080 --jinja
```

If the model doesn't support tool calls, the agent falls back to a two-step strategy automatically — no config change needed, just slightly more log output.

---

## Cloud LLM providers

Used only for compilation (`make compile` / `make ingest`). Switch by changing `COMPILER_PROVIDER` in `.env`.

### OpenAI (default)

```env
COMPILER_PROVIDER=openai
COMPILER_MODEL=gpt-4o
OPENAI_API_KEY=sk-...
```

Models: `gpt-4o` (best quality), `gpt-4o-mini` (faster, cheaper, still good).

Implementation: `openai.OpenAI(...).chat.completions.create(response_format={"type":"json_object"})`. JSON mode enforced at the API level.

### Anthropic

```env
COMPILER_PROVIDER=anthropic
COMPILER_MODEL=claude-sonnet-4-20250514
ANTHROPIC_API_KEY=sk-ant-...
```

Models: `claude-sonnet-4-20250514` (recommended), `claude-haiku-3-5` (faster, cheaper).

Implementation: `anthropic.Anthropic(...).messages.create(...)`. JSON is requested via the system prompt; response is parsed and validated before use.

### Google Gemini

```env
COMPILER_PROVIDER=gemini
COMPILER_MODEL=gemini-2.5-flash
GOOGLE_API_KEY=...
```

Models: `gemini-2.5-flash` (fast, free tier available), `gemini-2.5-pro` (best quality).

Get a key at [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) — the free tier is enough for personal use.

Implementation: `google.genai.Client(...).models.generate_content(config=GenerateContentConfig(response_mime_type="application/json"))`.

All three providers go through the same `_call_provider()` dispatcher in `src/compiler.py` with 3-retry exponential backoff (2s → 4s → 8s). The JSON response is stripped of any markdown code fences, parsed, and validated against Pydantic models before anything is written to disk.

---

## Full configuration reference

All settings live in `.env` (copy from `.env.example`). Defaults are declared in `src/utils.py`.

| Variable | Default | Description |
|---|---|---|
| `KOSH_OWNER` | — | Your first name — shown in the web UI nav and CLI header ("…'s Kosh") |
| `COMPILER_PROVIDER` | `openai` | `openai`, `anthropic`, or `gemini` (alias `google`) |
| `COMPILER_MODEL` | `gpt-4o` | Model id passed to the chosen provider |
| `OPENAI_API_KEY` | — | Required when `COMPILER_PROVIDER=openai` |
| `ANTHROPIC_API_KEY` | — | Required when `COMPILER_PROVIDER=anthropic` |
| `GOOGLE_API_KEY` | — | Required when `COMPILER_PROVIDER=gemini` |
| `LOCAL_LLM_API` | `ollama` | `ollama` or `openai` (wire format) |
| `LOCAL_LLM_BASE_URL` | `http://localhost:11434` | Server root — the agent appends `/api/chat` or `/v1/chat/completions` |
| `LOCAL_LLM_MODEL` | `qwen2.5:7b` | Model identifier sent in the `"model"` field. Ollama requires a real installed model; llama-server may ignore it, so `local-model` is usually fine. |
| `LOCAL_LLM_SUPPORTS_TOOLS` | `false` | Force-enable tool calls when `LOCAL_LLM_API=openai`. With Ollama, auto-detected. |
| `LOCAL_LLM_API_KEY` | — | Bearer token if server requires `--api-key` |
| `RAW_DIR` | `./raw` | Where source documents live |
| `WIKI_DIR` | `./wiki` | Where the compiled wiki is written |
| `SCHEMA_PATH` | `./SCHEMA.md` | Schema file embedded in the compiler's system prompt |
| `SERVER_HOST` | `127.0.0.1` | FastAPI bind host. Use `0.0.0.0` only when you intentionally expose the API. |
| `SERVER_PORT` | `8000` | FastAPI bind port |

---

## Docker setup

### Default stack

```bash
cp .env.example .env   # set OPENAI_API_KEY (or switch provider)
make docker-up         # starts api + ollama + web
make docker-pull-model # one-time: pulls qwen2.5:7b into the ollama container
docker compose exec api make demo
```

Services:
- `api` — FastAPI + compiler + agent on `:8000`
- `ollama` — Ollama with persistent model volume on `:11434`
- `web` — nginx serving the built React UI on `:3000`

### NVIDIA GPU passthrough (Linux)

1. Install [nvidia-container-toolkit](https://github.com/NVIDIA/nvidia-container-toolkit)
2. Uncomment this block in `docker-compose.yml`:

```yaml
deploy:
  resources:
    reservations:
      devices:
        - driver: nvidia
          count: all
          capabilities: [gpu]
```

3. `make docker-down && make docker-up`

### macOS with Docker

The Linux VM behind Docker Desktop cannot access your Apple GPU. The Ollama container runs on CPU. For real-world speeds on Mac, use the native setup in the platform-specific section above.

If you want Docker for the API and web UI but Ollama native for the model:

```env
# In .env
LOCAL_LLM_API=ollama
LOCAL_LLM_BASE_URL=http://host.docker.internal:11434   # points to native Ollama
```

Remove or comment out the `ollama` service in `docker-compose.yml` — you don't need it.

---

## How the agent actually works

The agent lives in `src/agent.py`. When you run `make ask Q="..."`:

**If the local model supports tool calling:**

1. Sends the question + a `search_wiki` tool definition to the model
2. Model emits `tool_calls` with a search query
3. Agent runs `search_wiki`: keyword scoring across page names, index summaries, and body previews → returns top 5 matching pages concatenated
4. Appends a `role: "tool"` message with the results
5. Model synthesizes a final answer
6. Loop capped at `MAX_TOOL_ITERATIONS = 5` — prevents runaway calls

**If the model doesn't support tool calling (two-step fallback):**

1. Sends the index.md contents to the model, asks for a JSON list of relevant page names: `{"pages": ["page-a", "page-b"]}`
2. If JSON parsing fails, falls back to keyword matching against page names
3. Loads those pages (cap at 5), sends them with the question for synthesis

Both paths use `httpx` with a 120-second timeout. On connect failure, the error message names the URL that was tried.

**Tool-call normalization:** When `LOCAL_LLM_API=openai`, the OpenAI-style `choices[0].message` response is normalized into the Ollama-shaped `{"message": {"role", "content", "tool_calls"}}` envelope internally. All downstream code is backend-agnostic.

---

## How the compiler actually works

The compiler lives in `src/compiler.py`. When you run `make compile`:

1. Scans `raw/` for `.md` and `.txt` files
2. Computes SHA-256 hash of each — skips any whose hash appears in `wiki/log.md`
3. For each new file, reads `SCHEMA.md` (the full wiki conventions) and the current `wiki/index.md`
4. Calls the cloud LLM with this system + user prompt, requesting a JSON response:

```json
{
  "new_pages":     [{ "filename", "frontmatter", "body" }],
  "updated_pages": [{ "filename", "action": "append|revise", "content", "reason" }],
  "qa_pairs":      [{ "filename", "frontmatter", "body" }],
  "index_entries": [{ "name", "summary", "page_type" }]
}
```

5. Validates every page's frontmatter against the `PageFrontmatter` Pydantic model — rejects any that fail validation
6. Writes new pages via `atomic_write()` (writes to `.tmp` file, then `os.replace()` — never leaves a partial file)
7. For updated pages: reads the existing page, merges the new content, rewrites atomically
8. Updates `wiki/index.md` and appends to `wiki/log.md`
9. Runs `validate_wiki()` — pure Python check that all wikilinks resolve, all index entries have files, all frontmatter is valid

**Editing `SCHEMA.md` changes what the compiler produces.** It's embedded in the system prompt on every call — no restart needed.

---

## Wiki internals

```text
wiki/
├── index.md           # master catalog — one line per page
├── log.md             # append-only: every ingest, query, lint operation
├── concepts/          # topic pages (techniques, ideas, mechanisms)
├── entities/          # named things (tools, models, people, frameworks)
├── comparisons/       # X vs Y structured analyses
├── qa/                # pre-answered Q&A pairs per concept
└── answers/           # saved query responses
```

Every page has this structure:

```markdown
---
title: "Page Title"
type: concept | entity | comparison | qa | answer
tags: [tag1, tag2]
sources:
  - filename: raw/source.md
    hash: abc12345          # SHA-256 first 8 chars — compiler deduplication key
related:
  - page: "[[other-page]]"
    context: "Why they're linked"
confidence: high | medium | low
created: "2026-05-11"
updated: "2026-05-11"
summary: "One-line summary for index.md"
---

> TLDR: One-line executive summary.

## Current Understanding
(Rewritten when new sources arrive — always reflects latest knowledge)

## Key Details
(Subsections as needed)

---

## Change Log
(Append-only — newest entry first)
- **2026-05-11** | source: filename.md — What changed and why.
```

The `sources` field is compiler bookkeeping for deduplication. It is not shown in answers — the wiki itself is the source of truth for querying.

---

## Privacy deep dive

**What gets sent to the cloud and when:**

- `make compile` / `make ingest` — the raw file's full text is sent to your chosen cloud provider's API (OpenAI/Anthropic/Gemini). This happens exactly once per file.
- `make ask` / Chat UI — nothing is sent anywhere. The local model answers from wiki files on disk.
- `make lint` — the cloud LLM is called once with a sample of wiki pages for quality review. No raw files are sent.
- `make watch` — triggers `make compile` automatically on file changes. Same data handling as above.

**API providers and training:**

OpenAI, Anthropic, and Google all have explicit API policies: data sent via the API is not used to train models. Source:
- [OpenAI API data usage policy](https://openai.com/policies/api-data-usage-policies)
- [Anthropic privacy policy](https://www.anthropic.com/privacy)
- [Google Gemini API terms](https://ai.google.dev/gemini-api/terms)

This is categorically different from their free consumer products (ChatGPT free tier, Gemini web), which may use conversations for improvement.

**Sensitive documents:**

If you have documents you genuinely cannot send to any cloud API (legal, medical, confidential business), do not compile them. Options:
1. Redact the sensitive parts before compiling
2. Manually write a wiki page for the concept without compiling the source
3. Wait for the local compilation roadmap item — see [docs/ARCHITECTURE.md](ARCHITECTURE.md#roadmap)

**Local API exposure:**

Akshay Kosh has no built-in authentication because it is designed for personal localhost use. `make serve`, `make serve-dev`, and Docker Compose bind to localhost by default. If you set `SERVER_HOST=0.0.0.0`, change Compose port bindings, or put the API behind a tunnel, you are responsible for adding trusted authentication and network controls.

The HTTP ingest endpoint is intentionally restricted to files inside `RAW_DIR`. This prevents a reachable API from being used to compile arbitrary local files, which would send their contents to the configured cloud LLM.

Rendered markdown is sanitized before display. However, remote image URLs can still cause your browser to contact third-party hosts if you include them in wiki pages; prefer local assets for sensitive work.

---

## Troubleshooting

**`make ask` says "model not reachable"**

Check that your local LLM is running:
```bash
# Ollama
curl http://localhost:11434/api/tags

# llama-server
curl http://localhost:8080/v1/models
```

If using Docker, check `LOCAL_LLM_BASE_URL` — inside a container it should be `http://ollama:11434`, not `localhost`.

**`make compile` says "API key missing"**

The error names the exact env var. Check `.env` — common issues:
- Copied `.env.example` but forgot to fill in the key
- `COMPILER_PROVIDER` set to `gemini` but `OPENAI_API_KEY` is set instead of `GOOGLE_API_KEY`

**Port 8000 already in use**

```bash
lsof -ti :8000 | xargs kill -9
make serve-dev
```

Happens when `make serve-dev` was Ctrl+C'd — the uvicorn background process (`&`) keeps running.

**`npm: command not found`**

Node.js is not installed. On Mac: `brew install node`. On Linux: use `nvm install 20`.

**Vite warning: `MODULE_TYPELESS_PACKAGE_JSON`**

Already fixed in current version (`"type": "module"` in `web/package.json`). If you see it, pull latest.

**Wiki page fails Pydantic validation during compile**

The LLM returned a page with invalid frontmatter. The page is rejected (not written). Check the terminal output — the error names the field that failed. Re-running `make compile` will retry the file. If it keeps failing, the model may be struggling with your content — try a stronger `COMPILER_MODEL`.

**`make export` on Windows (no `zip` command)**

Use PowerShell directly:
```powershell
Compress-Archive -Path wiki\, SCHEMA.md -DestinationPath wiki-export.zip
```
