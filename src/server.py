"""
Akshay Kosh FastAPI server — HTTP API wrapping the wiki agent and browser.

Run with:
    uvicorn src.server:app --reload --port 8000
"""

import asyncio
import re
from pathlib import Path

import bleach
import markdown as md
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .utils import (
    Settings,
    WikiPage,
    find_all_wiki_pages,
    extract_wikilinks,
    parse_index,
    read_file,
    validate_wiki,
    count_inbound_links,
    parse_log_for_last_operations,
    find_unprocessed_files,
)
from .agent import ask as agent_ask, save_answer as agent_save_answer

app = FastAPI(title="Akshay Kosh API", version="1.0.0")
settings = Settings()

# Allow Vite dev server and Docker web container
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve wiki assets (images embedded in pages)
_wiki_assets = Path(settings.wiki_dir) / "assets"
if _wiki_assets.exists():
    app.mount("/wiki/assets", StaticFiles(directory=str(_wiki_assets)), name="wiki_assets")


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    question: str
    save: bool = False


class SaveAnswerRequest(BaseModel):
    question: str
    answer: str
    sources: list[str] = []


class IngestRequest(BaseModel):
    filepath: str


def _resolve_raw_filepath(filepath: str) -> Path:
    """Resolve an ingest request to a file inside RAW_DIR.

    The HTTP API must never compile arbitrary local files, because compilation
    sends file contents to the configured cloud LLM. Relative paths are treated
    as relative to RAW_DIR unless they already include the RAW_DIR prefix.
    """
    raw_root = Path(settings.raw_dir).resolve()
    requested = Path(filepath).expanduser()

    if requested.is_absolute():
        candidate = requested.resolve()
    else:
        raw_dir_name = Path(settings.raw_dir).name
        parts = requested.parts
        if parts and parts[0] == raw_dir_name:
            candidate = requested.resolve()
        else:
            candidate = (raw_root / requested).resolve()

    if candidate != raw_root and raw_root not in candidate.parents:
        raise HTTPException(
            status_code=400,
            detail="Ingest only accepts files inside RAW_DIR.",
        )
    return candidate


# ---------------------------------------------------------------------------
# Markdown helpers
# ---------------------------------------------------------------------------

_MD_EXTENSIONS = ["fenced_code", "tables", "toc", "nl2br"]
_SAFE_TAGS = set(bleach.sanitizer.ALLOWED_TAGS) | {
    "p", "pre", "code", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6",
    "br", "hr", "table", "thead", "tbody", "tr", "th", "td", "img",
}
_SAFE_ATTRS = {
    **bleach.sanitizer.ALLOWED_ATTRIBUTES,
    "a": ["href", "title"],
    "img": ["src", "alt", "title"],
    "h1": ["id"], "h2": ["id"], "h3": ["id"], "h4": ["id"], "h5": ["id"], "h6": ["id"],
}

_SECTION_ORDER = ["concepts", "entities", "comparisons", "qa", "answers"]


def _resolve_wikilinks(text: str, pages: dict[str, str]) -> str:
    """Convert [[page-name]] syntax to relative markdown links.

    Links point to /wiki/<section>/<name> so the React router can navigate.
    Pages not found in the wiki get a '#' href.
    """
    # Build a name→section lookup from file paths
    name_to_section: dict[str, str] = {}
    for name, filepath in pages.items():
        for section in _SECTION_ORDER:
            if f"/{section}/" in filepath:
                name_to_section[name] = section
                break

    def replace(match: re.Match) -> str:
        name = match.group(1)
        section = name_to_section.get(name)
        if section:
            return f"[{name}](/wiki/{section}/{name})"
        return f"[{name}](#)"

    return re.sub(r"\[\[(.+?)\]\]", replace, text)


def _to_html(markdown_text: str, pages: dict[str, str]) -> str:
    """Render markdown to sanitized HTML with wikilink resolution."""
    resolved = _resolve_wikilinks(markdown_text, pages)
    html = md.markdown(resolved, extensions=_MD_EXTENSIONS)
    return bleach.clean(
        html,
        tags=_SAFE_TAGS,
        attributes=_SAFE_ATTRS,
        protocols={"http", "https", "mailto"},
        strip=True,
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    """Health check."""
    return {
        "status": "ok",
        "wiki_dir": settings.wiki_dir,
        "raw_dir": settings.raw_dir,
        "kosh_owner": settings.kosh_owner,
    }


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """Ask a question — answered by the local LLM using the wiki.

    Response: {"answer": str, "sources": [str], "saved_as": str | null}
    """
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    try:
        result = await asyncio.to_thread(agent_ask, req.question, req.save)
        return result
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/api/chat/save")
async def save_answer(req: SaveAnswerRequest):
    """Save an already displayed answer without re-querying the local LLM."""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    if not req.answer.strip():
        raise HTTPException(status_code=400, detail="Answer cannot be empty.")
    saved_as = await asyncio.to_thread(agent_save_answer, req.question, req.answer, req.sources)
    return {"saved_as": saved_as}


@app.get("/api/wiki/pages")
async def list_pages():
    """Return the full wiki index grouped by section.

    Response: {"sections": {"concepts": [IndexEntry, ...], ...}}
    """
    sections = parse_index(settings.wiki_dir)
    return {
        "sections": {
            section: [e.model_dump() for e in entries]
            for section, entries in sections.items()
        }
    }


@app.get("/api/wiki/pages/{section}/{page_name}")
async def get_page(section: str, page_name: str):
    """Return a single wiki page: frontmatter, raw markdown, and rendered HTML.

    Response: {"frontmatter": {...}, "body": str, "html": str}
    """
    valid_sections = {"concepts", "entities", "comparisons", "qa", "answers"}
    if section not in valid_sections:
        raise HTTPException(status_code=400, detail=f"Invalid section: {section!r}")

    filepath = Path(settings.wiki_dir) / section / f"{page_name}.md"
    if not filepath.exists():
        raise HTTPException(status_code=404, detail=f"Page not found: {page_name}")

    content = read_file(str(filepath))
    try:
        page = WikiPage.from_markdown(content, str(filepath))
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid page format: {e}")

    pages = find_all_wiki_pages(settings.wiki_dir)
    return {
        "frontmatter": page.frontmatter.model_dump(),
        "body": page.body,
        "html": _to_html(page.body, pages),
    }


@app.get("/api/wiki/graph")
async def get_graph():
    """Return nodes and edges for the force-directed wiki link graph.

    Response: {"nodes": [{id, type, label}], "edges": [{source, target}]}
    """
    pages = find_all_wiki_pages(settings.wiki_dir)
    index_sections = parse_index(settings.wiki_dir)

    type_map: dict[str, str] = {}
    for section, entries in index_sections.items():
        for e in entries:
            type_map[e.name] = section

    nodes = []
    edges = []
    seen_edges: set[tuple[str, str]] = set()

    for name, filepath in pages.items():
        nodes.append({
            "id": name,
            "type": type_map.get(name, "concepts"),
            "label": name.replace("-", " ").title(),
        })
        content = read_file(filepath)
        for link in extract_wikilinks(content):
            if link in pages and link != name:
                # Deduplicate undirected edges
                edge_key = (min(name, link), max(name, link))
                if edge_key not in seen_edges:
                    edges.append({"source": name, "target": link})
                    seen_edges.add(edge_key)

    return {"nodes": nodes, "edges": edges}


@app.get("/api/wiki/stats")
async def get_stats():
    """Return summary statistics about the wiki.

    Response includes page counts by type, word count, link metrics, staleness,
    pending raw sources, and timestamps from the operation log.
    """
    pages = find_all_wiki_pages(settings.wiki_dir)
    index_sections = parse_index(settings.wiki_dir)

    total_words = 0
    total_wikilinks = 0

    for filepath in pages.values():
        content = read_file(filepath)
        total_words += len(content.split())
        total_wikilinks += len(extract_wikilinks(content))

    # Orphan pages: pages with no inbound links from other pages
    inbound = count_inbound_links(settings.wiki_dir)
    orphan_pages = sum(1 for count in inbound.values() if count == 0)

    # Stale pages: count unique page names flagged by staleness checks
    from .utils import _check_staleness
    stale_issues = _check_staleness(settings.wiki_dir, pages)
    stale_page_names: set[str] = set()
    for issue in stale_issues:
        # Issues are formatted as "STALE: Page 'name' ..."
        m = re.search(r"STALE: Page '([^']+)'", issue)
        if m:
            stale_page_names.add(m.group(1))

    # Last ingest / lint timestamps from log.md
    log_ts = parse_log_for_last_operations(settings.wiki_dir)

    # Raw files not yet compiled
    try:
        pending = find_unprocessed_files(settings.raw_dir, settings.wiki_dir)
        raw_sources_pending = len(pending)
    except Exception:
        raw_sources_pending = 0

    total = len(pages)
    avg_links = round(total_wikilinks / total, 1) if total else 0.0

    return {
        "total_pages": total,
        "by_type": {
            "concepts": len(index_sections.get("concepts", [])),
            "entities": len(index_sections.get("entities", [])),
            "comparisons": len(index_sections.get("comparisons", [])),
            "qa": len(index_sections.get("qa", [])),
            "answers": len(index_sections.get("answers", [])),
        },
        "total_words": total_words,
        "total_wikilinks": total_wikilinks,
        "avg_links_per_page": avg_links,
        "orphan_pages": orphan_pages,
        "stale_pages": len(stale_page_names),
        "last_ingest": log_ts["last_ingest"],
        "last_lint": log_ts["last_lint"],
        "raw_sources_pending": raw_sources_pending,
    }


@app.get("/api/wiki/validate")
async def validate():
    """Run deterministic validation and return any issues found.

    Response: {"issues": [str], "healthy": bool}
    """
    issues = validate_wiki(settings.wiki_dir)
    return {"issues": issues, "healthy": len(issues) == 0}


@app.post("/api/compiler/ingest")
async def compiler_ingest(req: IngestRequest):
    """Trigger compilation of a single raw file.

    Response: {"pages_created": [str], "pages_updated": [str], "skipped": bool}
    """
    from .compiler import ingest

    filepath = _resolve_raw_filepath(req.filepath)
    if not filepath.exists() or not filepath.is_file():
        raise HTTPException(status_code=404, detail=f"File not found in RAW_DIR: {req.filepath}")

    try:
        result = await asyncio.to_thread(ingest, str(filepath))
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
