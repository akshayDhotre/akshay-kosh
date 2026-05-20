"""
Akshay Kosh utilities: Pydantic models, atomic file I/O, wiki validation.
"""

import hashlib
import os
import re
import tempfile
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Literal, Optional

import frontmatter
import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

class Settings(BaseSettings):
    """App configuration loaded from .env"""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_api_key: str = ""
    compiler_provider: str = "openai"
    compiler_model: str = "gpt-4o"
    # Local querying: API shape for the inference server (/api/chat vs /v1/chat/completions).
    local_llm_api: Literal["ollama", "openai"] = "ollama"
    # When local_llm_api=openai: set true only if your server+model reliably supports OpenAI-style tools (e.g. llama-server with --jinja).
    local_llm_supports_tools: bool = False
    # Optional Bearer token when the local OpenAI-compat server requires --api-key.
    local_llm_api_key: str = ""
    local_llm_base_url: str = "http://localhost:11434"
    local_llm_model: str = "qwen2.5:7b"
    raw_dir: str = "./raw"
    wiki_dir: str = "./wiki"
    schema_path: str = "./SCHEMA.md"
    server_host: str = "127.0.0.1"
    server_port: int = 8000
    # Personalization: env KOSH_OWNER — shown in the web UI nav and CLI header.
    kosh_owner: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


# ---------------------------------------------------------------------------
# Pydantic Models — every wiki page validates against these
# ---------------------------------------------------------------------------

class PageType(str, Enum):
    CONCEPT = "concept"
    ENTITY = "entity"
    COMPARISON = "comparison"
    QA = "qa"
    ANSWER = "answer"


class SourceRef(BaseModel):
    filename: str
    hash: str = ""


class RelatedLink(BaseModel):
    """A cross-reference to another wiki page, optionally with surrounding context.

    Simple format (no context):  {"page": "[[page-name]]", "context": ""}
    Rich format (with context):  {"page": "[[page-name]]", "context": "Why the link exists"}

    When serialized to YAML, links with no context collapse back to plain strings
    (see WikiPage.to_markdown) for backward-compatible output.
    """
    page: str
    context: str = ""

    @field_validator("page", mode="before")
    @classmethod
    def clean_page(cls, v):
        return str(v).strip()

    def page_name(self) -> str:
        """Extract the bare page name from a [[wikilink]] string."""
        m = re.search(r"\[\[(.+?)\]\]", self.page)
        return m.group(1) if m else self.page


class PageFrontmatter(BaseModel):
    """Strict schema for wiki page frontmatter."""
    title: str = Field(..., min_length=1, max_length=200)
    type: PageType
    tags: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    related: list[RelatedLink] = Field(default_factory=list)
    confidence: str = Field(default="medium", pattern=r"^(high|medium|low)$")
    created: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    updated: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    summary: str = Field(default="", max_length=200)

    @field_validator("related", mode="before")
    @classmethod
    def clean_related(cls, v):
        """Accept both simple strings and rich {page, context} dicts."""
        if not isinstance(v, list):
            return []
        result = []
        for item in v:
            if isinstance(item, str):
                if item.strip():
                    result.append({"page": item.strip(), "context": ""})
            elif isinstance(item, dict):
                result.append(item)
        return result


class WikiPage(BaseModel):
    """A full wiki page: frontmatter + body content."""
    frontmatter: PageFrontmatter
    body: str = ""
    filepath: str = ""

    def to_markdown(self) -> str:
        fm = self.frontmatter.model_dump(mode="json")
        # Collapse related links with no context back to plain strings so the
        # YAML stays readable for pages that don't need the rich format.
        simplified_related = []
        for r in fm.get("related", []):
            if isinstance(r, dict) and not r.get("context"):
                simplified_related.append(r["page"])
            else:
                simplified_related.append(r)
        fm["related"] = simplified_related
        yaml_str = yaml.dump(fm, default_flow_style=False, sort_keys=False, allow_unicode=True)
        return f"---\n{yaml_str}---\n\n{self.body}"

    @classmethod
    def from_markdown(cls, text: str, filepath: str = "") -> "WikiPage":
        post = frontmatter.loads(text)
        fm = PageFrontmatter(**post.metadata)
        return cls(frontmatter=fm, body=post.content, filepath=filepath)


class LogEntry(BaseModel):
    """A single log.md entry."""
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
    operation: str  # ingest, query, lint, compile
    subject: str
    source: str = ""
    pages_created: list[str] = Field(default_factory=list)
    pages_updated: list[str] = Field(default_factory=list)
    file_hash: str = ""

    def to_markdown(self) -> str:
        lines = [f"## [{self.timestamp}] {self.operation} | {self.subject}"]
        if self.source:
            lines.append(f"- **Source**: {self.source}")
        if self.pages_created:
            lines.append(f"- **Pages created**: {', '.join(self.pages_created)}")
        if self.pages_updated:
            lines.append(f"- **Pages updated**: {', '.join(self.pages_updated)}")
        if self.file_hash:
            lines.append(f"- **Hash**: {self.file_hash}")
        lines.append("")
        return "\n".join(lines)


class IndexEntry(BaseModel):
    """A single entry in index.md."""
    name: str
    summary: str
    page_type: PageType


# ---------------------------------------------------------------------------
# File operations — atomic, safe, checksummed
# ---------------------------------------------------------------------------

def file_hash(filepath: str) -> str:
    """SHA-256 hash of a file, returns first 8 hex chars."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()[:8]


def atomic_write(filepath: str, content: str) -> None:
    """Write content to file atomically: write to temp, then rename.
    Prevents corrupted files from interrupted writes.
    """
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.stem}_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, str(path))
    except Exception:
        os.unlink(tmp_path)
        raise


def read_file(filepath: str) -> str:
    """Read a text file, return empty string if not found."""
    try:
        return Path(filepath).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def ensure_wiki_structure(wiki_dir: str) -> None:
    """Create wiki directories and seed files if they don't exist."""
    dirs = ["concepts", "entities", "comparisons", "qa", "answers"]
    for d in dirs:
        Path(wiki_dir, d).mkdir(parents=True, exist_ok=True)

    index_path = Path(wiki_dir, "index.md")
    if not index_path.exists():
        atomic_write(str(index_path), _SEED_INDEX)

    log_path = Path(wiki_dir, "log.md")
    if not log_path.exists():
        atomic_write(str(log_path), "# Kosh Log\n\n")


_SEED_INDEX = """# Kosh Index

> An inexhaustible, self-maintaining knowledge treasury.

## Concepts

## Entities

## Comparisons

## QA

## Answers
"""


# ---------------------------------------------------------------------------
# Index operations — read/update index.md
# ---------------------------------------------------------------------------

def parse_index(wiki_dir: str) -> dict[str, list[IndexEntry]]:
    """Parse index.md into sections."""
    text = read_file(os.path.join(wiki_dir, "index.md"))
    sections: dict[str, list[IndexEntry]] = {
        "concepts": [], "entities": [], "comparisons": [], "qa": [], "answers": [],
    }
    current_section = None
    type_map = {
        "concepts": PageType.CONCEPT,
        "entities": PageType.ENTITY,
        "comparisons": PageType.COMPARISON,
        "qa": PageType.QA,
        "answers": PageType.ANSWER,
    }

    for line in text.splitlines():
        header = line.strip().lower().replace("## ", "")
        if header in sections:
            current_section = header
            continue

        if current_section and line.strip().startswith("- [["):
            match = re.match(r"-\s*\[\[(.+?)\]\]\s*[—–-]\s*(.+)", line.strip())
            if match:
                name, summary = match.group(1), match.group(2)
                sections[current_section].append(IndexEntry(
                    name=name, summary=summary, page_type=type_map[current_section]
                ))

    return sections


def rebuild_index(wiki_dir: str, sections: dict[str, list[IndexEntry]]) -> str:
    """Rebuild index.md content from parsed sections."""
    lines = [
        "# Kosh Index\n",
        "> An inexhaustible, self-maintaining knowledge treasury.\n",
    ]
    header_map = {
        "concepts": "Concepts",
        "entities": "Entities",
        "comparisons": "Comparisons",
        "qa": "QA",
        "answers": "Answers",
    }
    for key, header in header_map.items():
        lines.append(f"\n## {header}\n")
        for entry in sorted(sections.get(key, []), key=lambda e: e.name):
            lines.append(f"- [[{entry.name}]] — {entry.summary}")
        if not sections.get(key):
            lines.append("")

    return "\n".join(lines) + "\n"


def add_to_index(wiki_dir: str, entries: list[IndexEntry]) -> None:
    """Add new entries to index.md, skipping duplicates."""
    sections = parse_index(wiki_dir)
    type_to_section = {
        PageType.CONCEPT: "concepts",
        PageType.ENTITY: "entities",
        PageType.COMPARISON: "comparisons",
        PageType.QA: "qa",
        PageType.ANSWER: "answers",
    }
    for entry in entries:
        section = type_to_section[entry.page_type]
        existing_names = {e.name for e in sections[section]}
        if entry.name not in existing_names:
            sections[section].append(entry)

    content = rebuild_index(wiki_dir, sections)
    atomic_write(os.path.join(wiki_dir, "index.md"), content)


def append_log(wiki_dir: str, entry: LogEntry) -> None:
    """Append a log entry to log.md."""
    log_path = os.path.join(wiki_dir, "log.md")
    existing = read_file(log_path)
    atomic_write(log_path, existing + entry.to_markdown() + "\n")


# ---------------------------------------------------------------------------
# Wiki link extraction and validation
# ---------------------------------------------------------------------------

def extract_wikilinks(text: str) -> list[str]:
    """Extract all [[wikilink]] references from markdown text."""
    return re.findall(r"\[\[(.+?)\]\]", text)


def find_all_wiki_pages(wiki_dir: str) -> dict[str, str]:
    """Find all .md files in wiki (except index.md and log.md).
    Returns {page_name: filepath}.
    """
    pages = {}
    skip = {"index.md", "log.md"}
    for root, _, files in os.walk(wiki_dir):
        for f in files:
            if f.endswith(".md") and f not in skip:
                name = f.replace(".md", "")
                pages[name] = os.path.join(root, f)
    return pages


def _find_duplicate_page_names(wiki_dir: str) -> dict[str, list[str]]:
    """Find duplicate page stems across wiki sections."""
    seen: dict[str, list[str]] = {}
    skip = {"index.md", "log.md"}
    for root, _, files in os.walk(wiki_dir):
        for f in files:
            if f.endswith(".md") and f not in skip:
                name = f[:-3]
                seen.setdefault(name, []).append(os.path.join(root, f))
    return {name: paths for name, paths in seen.items() if len(paths) > 1}


def _extract_changelog_dates(body: str) -> list[str]:
    """Extract YYYY-MM-DD dates from entries in a Change Log section.

    Looks for lines like:  - **2026-04-05** | source: ...
    Returns dates in descending order (newest first).
    """
    dates: list[str] = []
    in_changelog = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped == "## Change Log":
            in_changelog = True
            continue
        if in_changelog and stripped.startswith("## "):
            break  # end of Change Log section
        if in_changelog:
            m = re.match(r"-\s+\*\*(\d{4}-\d{2}-\d{2})\*\*", stripped)
            if m:
                dates.append(m.group(1))
    return dates


def check_thin_pages(pages: dict[str, str]) -> list[str]:
    """Find pages with too little body content to be useful."""
    issues: list[str] = []
    minimum_chars = {
        PageType.CONCEPT: 500,
        PageType.ENTITY: 400,
        PageType.COMPARISON: 500,
        PageType.QA: 250,
    }
    for name, filepath in pages.items():
        content = read_file(filepath)
        try:
            page = WikiPage.from_markdown(content, filepath)
        except Exception:
            continue
        min_chars = minimum_chars.get(page.frontmatter.type)
        if min_chars and len(page.body.strip()) < min_chars:
            issues.append(
                f"THIN_PAGE: Page '{name}' has only {len(page.body.strip())} body chars; "
                f"expected at least {min_chars}. Consider adding examples, details, or source-backed Q&A."
            )
    return issues


def check_link_orphans(pages: dict[str, str]) -> list[str]:
    """Find non-answer pages with no inbound wiki links."""
    inbound: dict[str, int] = {name: 0 for name in pages}
    page_types: dict[str, PageType] = {}

    for name, filepath in pages.items():
        content = read_file(filepath)
        try:
            page = WikiPage.from_markdown(content, filepath)
            page_types[name] = page.frontmatter.type
        except Exception:
            continue
        for link in extract_wikilinks(content):
            if link in inbound and link != name:
                inbound[link] += 1

    issues: list[str] = []
    for name, count in inbound.items():
        if count == 0 and page_types.get(name) != PageType.ANSWER:
            issues.append(
                f"ORPHAN_LINK: Page '{name}' has no inbound wikilinks. "
                "Consider linking to it from related pages or index-oriented hub pages."
            )
    return issues


def _check_staleness(wiki_dir: str, pages: dict[str, str]) -> list[str]:
    """Deterministic staleness checks (date comparisons, no LLM needed).

    Two rules:
    1. Change Log has an entry newer than the frontmatter 'updated' date.
    2. Page hasn't been updated in 30+ days but a related page has been updated
       more recently (i.e., the related page's 'updated' > this page's 'updated').

    Returns STALE: lines suitable for inclusion in validate_wiki results.
    """
    issues: list[str] = []
    today = datetime.now(timezone.utc).date()
    stale_threshold_days = 30

    page_updated: dict[str, str] = {}   # name → YYYY-MM-DD string
    page_related: dict[str, list[str]] = {}  # name → [related_page_names]

    for name, filepath in pages.items():
        content = read_file(filepath)
        try:
            page = WikiPage.from_markdown(content, filepath)
        except Exception:
            continue

        updated = page.frontmatter.updated
        page_updated[name] = updated

        # Collect related page names
        related_names = [r.page_name() for r in page.frontmatter.related]
        page_related[name] = related_names

        # Rule 1: Change Log entry is newer than frontmatter updated date
        changelog_dates = _extract_changelog_dates(page.body)
        for cl_date in changelog_dates:
            if cl_date > updated:
                issues.append(
                    f"STALE: Page '{name}' has a Change Log entry from {cl_date} "
                    f"but frontmatter 'updated' is {updated}. "
                    f"Current Understanding section may be out of sync."
                )
                break  # one report per page

    # Rule 2: page not updated for 30+ days but a related page was updated more recently
    for name, updated in page_updated.items():
        try:
            page_date = datetime.strptime(updated, "%Y-%m-%d").date()
        except ValueError:
            continue
        if (today - page_date).days < stale_threshold_days:
            continue  # recently updated, skip

        for related_name in page_related.get(name, []):
            related_updated = page_updated.get(related_name)
            if related_updated and related_updated > updated:
                issues.append(
                    f"STALE: Page '{name}' last updated {updated}, "
                    f"but related page '{related_name}' was updated {related_updated}. "
                    f"Consider re-compiling with latest sources."
                )
                break  # one report per page

    return issues


def validate_wiki(wiki_dir: str) -> list[str]:
    """Run deterministic validation checks on the wiki.
    Returns a list of issues found (empty = healthy).
    """
    issues = []
    pages = find_all_wiki_pages(wiki_dir)
    index_sections = parse_index(wiki_dir)

    for name, paths in _find_duplicate_page_names(wiki_dir).items():
        rel_paths = [os.path.relpath(p, wiki_dir) for p in paths]
        issues.append(f"DUPLICATE_PAGE_NAME: Page name '{name}' appears in multiple files: {', '.join(rel_paths)}")

    # All indexed names
    indexed_names = set()
    for entries in index_sections.values():
        for e in entries:
            indexed_names.add(e.name)

    # Check 1: every page on disk should be in index
    for name in pages:
        if name not in indexed_names:
            issues.append(f"ORPHAN: Page '{name}' exists on disk but not in index.md")

    # Check 2: every index entry should have a file
    for name in indexed_names:
        if name not in pages:
            issues.append(f"MISSING: Index references '{name}' but no file exists")

    # Check 3: all wikilinks should resolve
    for name, filepath in pages.items():
        content = read_file(filepath)
        links = extract_wikilinks(content)
        for link in links:
            if link not in pages and link not in indexed_names:
                issues.append(f"BROKEN_LINK: Page '{name}' links to '{link}' which doesn't exist")

    # Check 4: frontmatter validation
    for name, filepath in pages.items():
        content = read_file(filepath)
        try:
            WikiPage.from_markdown(content, filepath)
        except Exception as e:
            issues.append(f"INVALID_FRONTMATTER: Page '{name}': {e}")

    # Check 5: staleness detection (date comparisons, no LLM)
    issues.extend(_check_staleness(wiki_dir, pages))

    return issues


# ---------------------------------------------------------------------------
# Ingested files tracking — prevent duplicate processing
# ---------------------------------------------------------------------------

def get_ingested_hashes(wiki_dir: str) -> set[str]:
    """Extract all file hashes from log.md to detect already-processed files."""
    log_text = read_file(os.path.join(wiki_dir, "log.md"))
    hashes = set()
    for line in log_text.splitlines():
        if line.strip().startswith("- **Hash**:"):
            h = line.split(":", 1)[1].strip()
            if h:
                hashes.add(h)
    return hashes


def find_unprocessed_files(raw_dir: str, wiki_dir: str) -> list[tuple[str, str]]:
    """Find raw files not yet ingested. Returns [(filepath, hash)]."""
    ingested = get_ingested_hashes(wiki_dir)
    unprocessed = []
    for root, _, files in os.walk(raw_dir):
        for f in files:
            if f.startswith("."):
                continue
            filepath = os.path.join(root, f)
            h = file_hash(filepath)
            if h not in ingested:
                unprocessed.append((filepath, h))
    return unprocessed


# ---------------------------------------------------------------------------
# Stats helpers
# ---------------------------------------------------------------------------

def count_inbound_links(wiki_dir: str) -> dict[str, int]:
    """Count how many pages link to each page name.

    Returns {page_name: inbound_link_count}.  Pages with count 0 are orphans
    (in the link-graph sense — no other page references them).
    """
    pages = find_all_wiki_pages(wiki_dir)
    inbound: dict[str, int] = {name: 0 for name in pages}
    for name, filepath in pages.items():
        content = read_file(filepath)
        for link in extract_wikilinks(content):
            if link in inbound and link != name:
                inbound[link] += 1
    return inbound


def parse_log_for_last_operations(wiki_dir: str) -> dict[str, str]:
    """Scan log.md and return the timestamp of the most recent ingest and lint.

    Returns {"last_ingest": "YYYY-MM-DD HH:MM", "last_lint": "YYYY-MM-DD HH:MM"}.
    Values are empty strings if the operation has never run.
    """
    log_text = read_file(os.path.join(wiki_dir, "log.md"))
    last_ingest = ""
    last_lint = ""
    for line in log_text.splitlines():
        m = re.match(r"##\s+\[(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\]\s+(\w+)", line)
        if not m:
            continue
        ts, op = m.group(1), m.group(2)
        if op in ("ingest", "compile") and ts > last_ingest:
            last_ingest = ts
        elif op == "lint" and ts > last_lint:
            last_lint = ts
    return {"last_ingest": last_ingest, "last_lint": last_lint}
