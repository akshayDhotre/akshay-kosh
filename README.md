# Akshay Kosh — अक्षयकोश

**अक्षय** (akṣaya) — inexhaustible · **कोश** (kośa) — treasury

*Akshay Kosh means an inexhaustible treasury of knowledge.*

Use this project to build your own **kosh**: a private, ever-growing knowledge base you can have a conversation with.

Akshay Kosh is a self-contained, local-first implementation of Andrej Karpathy's ["LLM Knowledge Bases"](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) pattern: use a cloud LLM once to compile documents into a validated markdown wiki, then query that wiki locally with Ollama or llama.cpp. No Obsidian setup is required; the project includes its own markdown wiki, web UI, chat, and graph.

---

## What this is

You write things. Blog posts, research notes, meeting summaries, ideas. Over time that pile grows and finding anything in it becomes a chore.

Akshay Kosh solves this differently from search or tagging. You drop your files in once, a cloud AI reads them and builds a structured wiki from your writing. After that, a small local AI on your laptop answers your questions from your kosh — instantly, privately, no internet needed, no cost per question.

The cloud AI does the hard thinking once. Your laptop handles everything after that.

```text
your notes  ──[ cloud AI, once ]──▶  your wiki  ──[ local AI, free ]──▶  answers
```

Akshay Kosh is intentionally scoped for personal knowledge and limited, local-first data processing. It works well for a person's notes, articles, project documents, and small-team collections when the raw data volume is modest. Very large organization-wide knowledge bases need more sophisticated indexing, permissions, retrieval, and operations than this project tries to provide.

## Why this implementation?

Karpathy's gist describes a pattern, not a product. Akshay Kosh focuses on making that pattern usable as a personal daily workflow:

- **No Obsidian required** — includes its own Wiki, Chat, and Graph UI.
- **Compile once, query locally** — cloud LLM for document compilation; local LLM for daily Q&A.
- **Plain markdown output** — your kosh is readable and editable outside the app.
- **Validated writes** — malformed LLM output is rejected before it reaches disk.
- **Atomic file writes** — interrupted writes do not corrupt the wiki.
- **Personal-scale by design** — built for one person or a small team, not enterprise search.

## What this is not

- Not an Obsidian plugin
- Not an agent skill pack
- Not enterprise search
- Not vector-database RAG
- Not a multi-user knowledge platform

---

## First time setup

*Do this once. Expect about 15 minutes if you already use LLM tools. You only need basic copy-paste terminal commands.*

### Before you start

Install these first:

- **Git** — to download the project
- **uv** — Python environment manager: <https://docs.astral.sh/uv/getting-started/installation/>
- **Node.js** — needed for the web UI: <https://nodejs.org/>
- **Ollama** — easiest local LLM runtime: <https://ollama.com/download>

If you are on Windows, use **Git Bash** or **WSL2** for the smoothest setup. If you do not have `make`, run `setup.bat` instead of `make setup`.

### 1. Download and set up the project

```bash
git clone https://github.com/akshaykumar-ak/akshay-kosh
cd akshay-kosh
make setup
```

This creates the Python environment and a `.env` configuration file.

### 2. Add a cloud API key

Cloud AI is used only to compile documents into your wiki. Pick one provider:

|Provider|Where to get a key|Notes|
|---|---|---|
|**OpenAI** *(default)*|[platform.openai.com/api-keys](https://platform.openai.com/api-keys)|simple default|
|**Anthropic**|[console.anthropic.com](https://console.anthropic.com)|also works well|
|**Google Gemini**|[aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)|free tier available|

Open `.env` and set your name and key:

```env
KOSH_OWNER=Your Name
OPENAI_API_KEY=sk-...
```

`KOSH_OWNER` is only for display. It makes the UI say `Your Name's Kosh`.

### 3. Download a local model

The local model answers questions from your compiled wiki. Asking questions does not call the cloud.

```bash
ollama pull qwen2.5:7b
```

If your machine feels slow, use a smaller model:

```bash
ollama pull llama3.2:3b
```

The app itself is lightweight. The local model is the main CPU/GPU/RAM load.

### 4. Try the demo

```bash
make demo
make serve-dev
```

Open **http://localhost:5173**. You should see a sample wiki with **Wiki**, **Chat**, and **Graph** tabs.

For advanced setup — Linux/Windows details, Docker, NVIDIA GPU, or llama.cpp/llama-server — see [`docs/POWER_USERS.md`](docs/POWER_USERS.md).

---

## Your daily workflow

Once set up, your day-to-day use is simple.

### 1. Add documents

Put `.md` or `.txt` files into the `raw/` folder.

Then run:

```bash
make compile
```

The cloud AI reads only the new files, extracts useful concepts and Q&A, and adds them to your wiki. Files already compiled are skipped automatically.

### 2. Ask questions

The easiest way is the web UI:

```bash
make serve-dev
```

Open **http://localhost:5173** and use the **Chat** tab.

You can also ask from the terminal:

```bash
make ask Q="What did I write about RAG vs fine-tuning?"
```

To save a useful answer back into the wiki:

```bash
make ask-save Q="What is my current understanding of transformer attention?"
```

### 3. Browse and connect ideas

Use the web UI:

- **Wiki** — read compiled pages
- **Chat** — ask questions
- **Graph** — see how ideas connect

Optional: run `make watch` if you want new files in `raw/` to compile automatically.

---

## Occasional tasks

*These come up rarely — not part of your daily habit.*

**Export your wiki** (before switching machines or just to back it up):

```bash
make export      # creates wiki-export-YYYY-MM-DD.zip
```

To restore: unzip into the project root on the new machine and run `make serve-dev`.

**Health check** (if your wiki has grown large and you want to find gaps):

```bash
make lint        # finds broken links, thin pages, missing connections; may use your cloud API key
```

**Re-launch the UI** (if you closed it):

```bash
make serve-dev
```

---

## Common questions

**Do I pay every time I ask a question?**
No. The cloud API is used when you compile documents. After that, questions are answered by your local model.

**Is my data private?**
Question-answering is local by default. Compilation sends the document being compiled to your selected cloud provider once. Do not compile anything you are not comfortable sending to that provider. See [Privacy and security](#privacy-and-security).

**I added files to `raw/`, but nothing changed.**
Run:

```bash
make compile
```

Or keep this running in another terminal:

```bash
make watch
```

**The web UI will not start.**
Port 8000 may already be busy. Run:

```bash
lsof -ti :8000 | xargs kill -9
make serve-dev
```

**Can I use this for recipes, legal research, investing notes, teaching material, or project docs?**
Yes. The default schema is general-purpose. Advanced users can edit `SCHEMA.md` to change what the compiler produces.

---

## Privacy and security

The compiler sends your raw documents to a cloud LLM **once**, when you run `make compile` or `make ingest`. After that:

- With the default local backend, question-answering is local. Nothing leaves your machine.
- Compile-once sends your data once. Vanilla RAG would send it on every single query.
- OpenAI, Anthropic, and Google state in their API data usage policies that they do not train on API data by default.
- You control exactly what gets compiled. Don't compile secrets, credentials, private client data, medical/legal records, or anything you are not comfortable sending to your chosen provider.

The local API is designed for personal, localhost use:

- `make serve` and `make serve-dev` bind FastAPI to `127.0.0.1` by default.
- The HTTP ingest endpoint only accepts files inside `RAW_DIR`, so it cannot be used to compile arbitrary local files.
- There is no built-in authentication. Do not expose the API to a LAN or the public internet unless you put it behind your own trusted auth/proxy.
- Rendered markdown is sanitized, but avoid embedding remote images if you want to prevent your browser from contacting third-party hosts.
- LLM output is validated before writing, but you should still review compiled pages when ingesting untrusted documents.

One current limitation: the compiler requires a cloud API. A future version will support local compilation for fully air-gapped use — see [Roadmap](#roadmap).

---

## Why Karpathy's pattern, and how this differs

This project implements Andrej Karpathy's ["LLM Knowledge Bases"](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) gist — the idea of using an LLM to build a persistent wiki rather than re-deriving knowledge from raw files on every query.

The gist is intentionally abstract (it's a pattern, not code). This project is a complete, runnable implementation with these additions:

| Karpathy's gist | This project |
|---|---|
| Pattern description — no code | Fully built, runnable system |
| One AI for everything, interactively | Cloud AI compiles once; local AI answers for free |
| Assumes Obsidian + a coding agent | Self-contained web UI, no other tools needed |
| Validation and deduplication left as exercises | Built in — corrupted writes are prevented and duplicate ingestion is guarded against |

---

## Contributing and roadmap

### Roadmap

- [ ] **MCP server** — expose the wiki as a tool that Cursor, Claude Code, and other AI agents can query natively.
- [ ] **Local compilation** — use a large local model for compilation so the tool works fully offline.
- [ ] **Bulk ingest UI** — drag and drop files in the browser instead of the CLI.
- [ ] **Compile trust report** — show created, updated, rejected, validation issues, broken links, and warnings after every compile.
- [ ] **Better local retrieval** — add SQLite FTS/BM25-style search before considering optional embeddings.
- [ ] **Source-grounded provenance** — attach important claims to source files, excerpts, or sections so compiled pages are easier to audit.

### Where to contribute

The highest-leverage files are `SCHEMA.md` (wiki structure), `src/compiler.py` (prompts and compilation logic), and `src/agent.py` (question answering). The web UI (`web/`) is intentionally stable — most meaningful improvements happen in the Python layer.

Full technical details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
Power user guide (platform setup, llama-server, Docker internals, privacy deep dive): [`docs/POWER_USERS.md`](docs/POWER_USERS.md).

```bash
make test    # run all tests — no API keys needed
```

---

## Acknowledgments

Inspired by [Andrej Karpathy](https://x.com/karpathy)'s ["LLM Knowledge Bases"](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) gist, which shaped the compile-to-wiki pattern used here.

---

## License

MIT. Build your own kosh.
