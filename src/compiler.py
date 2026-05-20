"""
Akshay Kosh compiler: reads raw sources + SCHEMA.md, calls cloud LLM, writes wiki pages.

CLI:
    python -m src.compiler ingest <file>    # Process one raw source
    python -m src.compiler compile          # Process all unprocessed raw files
    python -m src.compiler lint             # Run health checks
"""

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .utils import (
    Settings,
    WikiPage,
    PageFrontmatter,
    PageType,
    LogEntry,
    IndexEntry,
    atomic_write,
    read_file,
    file_hash,
    ensure_wiki_structure,
    add_to_index,
    append_log,
    validate_wiki,
    find_unprocessed_files,
    find_all_wiki_pages,
    get_ingested_hashes,
    check_link_orphans,
    check_thin_pages,
)

console = Console()
settings = Settings()
_today = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _estimate_tokens(text: str) -> int:
    """Rough, provider-agnostic token estimate for prompt size monitoring."""
    return max(1, len(text) // 4) if text else 0


def _print_prompt_size(parts: dict[str, str]) -> None:
    """Print character counts and rough token estimates for an LLM call."""
    total_chars = sum(len(text) for text in parts.values())
    console.print("  [dim]Prompt size:[/dim]")
    for name, text in parts.items():
        console.print(
            f"    [dim]{name}: {len(text):,} chars (~{_estimate_tokens(text):,} tokens)[/dim]"
        )
    console.print(
        f"    [dim]total input: {total_chars:,} chars (~{_estimate_tokens(''.join(parts.values())):,} tokens)[/dim]"
    )


def _issue_group(issue: str) -> str:
    """Map validation issue codes to user-facing lint groups."""
    code = issue.split(":", 1)[0]
    return {
        "BROKEN_LINK": "Broken links",
        "MISSING": "Missing files",
        "ORPHAN": "Pages missing from index",
        "ORPHAN_LINK": "Orphan pages",
        "DUPLICATE_PAGE_NAME": "Duplicate page names",
        "INVALID_FRONTMATTER": "Invalid frontmatter",
        "THIN_PAGE": "Thin pages",
        "STALE": "Stale pages",
    }.get(code, "Other")


def _print_grouped_issues(issues: list[str]) -> None:
    """Print lint issues grouped by category."""
    grouped: dict[str, list[str]] = {}
    for issue in issues:
        grouped.setdefault(_issue_group(issue), []).append(issue)

    for group, group_issues in grouped.items():
        console.print(f"  [bold red]{group}[/bold red] ({len(group_issues)})")
        for issue in group_issues:
            console.print(f"    [red]• {issue}[/red]")


def _safe_wiki_path(filename: str) -> Path:
    """Return an absolute path inside wiki_dir, rejecting traversal/absolute paths."""
    raw_path = Path(filename)
    if raw_path.is_absolute() or ".." in raw_path.parts or raw_path.suffix != ".md":
        raise ValueError("filename must be a relative .md path inside wiki_dir")

    wiki_root = Path(settings.wiki_dir).resolve()
    dest_path = (wiki_root / raw_path).resolve()
    if dest_path != wiki_root and wiki_root not in dest_path.parents:
        raise ValueError("filename escapes wiki_dir")
    return dest_path


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

INGEST_SYSTEM_PROMPT = """\
You are a disciplined wiki compiler for the user's personal kosh.
Your job is to read raw source documents and produce structured, interlinked markdown wiki pages.

{schema}

## Page Body Structure (CRITICAL — follow exactly)

Every concept and entity page body MUST use this structure:

> TLDR: One-line executive summary of current state of knowledge.

## Current Understanding

Synthesized, current knowledge about this topic. Written to be always accurate.
Rewrite this section when new sources update or contradict existing information.

## Key Details

Detailed subsections (use ## headers as needed).

---

## Change Log

- **{today}** | source: <filename> — What was compiled. What key facts were captured.

The Change Log is append-only. When updating an existing page, prepend a new entry
to the top of the Change Log. Never delete entries.

## Output Requirements
Return ONLY valid JSON — no markdown fences, no explanation text. Match this exact structure:

{{
  "analysis": "Brief analysis of what this source contains (1-2 sentences)",
  "new_pages": [
    {{
      "filename": "concepts/page-name.md",
      "frontmatter": {{
        "title": "Page Title",
        "type": "concept",
        "tags": ["tag1", "tag2"],
        "sources": [{{"filename": "raw/article.md", "hash": "abc12345"}}],
        "related": [
          {{"page": "[[related-page]]", "context": "One sentence explaining why these pages are connected"}}
        ],
        "confidence": "high",
        "created": "{today}",
        "updated": "{today}",
        "summary": "One-line summary under 120 chars"
      }},
      "body": "> TLDR: One-line summary.\\n\\n## Current Understanding\\n\\nSynthesized knowledge.\\n\\n## Key Details\\n\\nDetailed content with [[wikilinks]].\\n\\n---\\n\\n## Change Log\\n\\n- **{today}** | source: article.md — Initial compilation."
    }}
  ],
  "updated_pages": [
    {{
      "filename": "concepts/existing-page.md",
      "action": "rewrite_current_understanding",
      "new_current_understanding": "Revised Current Understanding section content (markdown)",
      "new_tldr": "Updated one-line TLDR reflecting new knowledge",
      "changelog_entry": "What changed and why (one or two sentences)",
      "reason": "Why this page needs updating"
    }}
  ],
  "qa_pairs": [
    {{
      "filename": "qa/topic-qa.md",
      "frontmatter": {{
        "title": "Q&A: Topic Name",
        "type": "qa",
        "tags": ["tag1"],
        "sources": [{{"filename": "raw/article.md", "hash": "abc12345"}}],
        "related": [{{"page": "[[topic-page]]", "context": "These Q&A pairs are derived from this concept page"}}],
        "confidence": "high",
        "created": "{today}",
        "updated": "{today}",
        "summary": "Q&A pairs for Topic (N questions)"
      }},
      "body": "## Q: First question?\\n\\nAnswer to first question.\\n\\n## Q: Second question?\\n\\nAnswer."
    }}
  ],
  "index_entries": [
    {{"name": "page-name", "summary": "One-line summary", "page_type": "concept"}}
  ]
}}
"""

LINT_SYSTEM_PROMPT = """\
You are a knowledge base quality auditor for the user's personal kosh.
Review the provided wiki index and page samples for quality issues and useful maintenance opportunities.
Look specifically for contradictions, stale claims, missing links between related pages, thin pages,
duplicate concepts, useful new pages to create, and practical questions that should become QA pages.
Return ONLY valid JSON — no markdown fences:

{{
  "issues": [
    {{
      "type": "contradiction | stale | missing_link | missing_connection | thin_article | duplicate_concept | suggested_page | suggested_question",
      "page": "page-name or index/global",
      "description": "What the issue or opportunity is",
      "suggestion": "How to fix it or what to add"
    }}
  ],
  "health_score": 85,
  "summary": "Overall assessment of wiki health"
}}
"""


# ---------------------------------------------------------------------------
# LLM client
# ---------------------------------------------------------------------------

def call_llm(system_prompt: str, user_prompt: str, expect_json: bool = True) -> str:
    """Call the configured cloud LLM with retry and exponential backoff.

    Returns the response text. If expect_json=True, validates JSON parseability
    and strips any markdown code fences before returning.
    """
    last_error: Exception | None = None

    for attempt in range(3):
        if attempt > 0:
            wait = 2 ** attempt
            console.print(f"[yellow]  Retry {attempt}/2, waiting {wait}s...[/yellow]")
            time.sleep(wait)

        try:
            text = _call_provider(system_prompt, user_prompt)

            if expect_json:
                cleaned = text.strip()
                # Strip markdown code fences if the model wrapped the JSON
                if cleaned.startswith("```"):
                    lines = cleaned.split("\n")
                    cleaned = "\n".join(lines[1:-1]).strip()
                json.loads(cleaned)  # validate parseability — raises on bad JSON
                return cleaned

            return text

        except Exception as e:
            last_error = e
            console.print(f"[red]  LLM call failed (attempt {attempt + 1}/3): {e}[/red]")

    raise RuntimeError(f"LLM call failed after 3 attempts: {last_error}")


def _call_provider(system_prompt: str, user_prompt: str) -> str:
    """Dispatch to OpenAI, Anthropic, or Google Gemini based on COMPILER_PROVIDER."""
    provider = settings.compiler_provider.lower()

    if provider == "openai":
        import openai  # imported lazily so the module loads without the package installed
        if not settings.openai_api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Add it to your .env file."
            )
        client = openai.OpenAI(api_key=settings.openai_api_key)
        response = client.chat.completions.create(
            model=settings.compiler_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content

    if provider == "anthropic":
        import anthropic
        if not settings.anthropic_api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Add it to your .env file."
            )
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        message = client.messages.create(
            model=settings.compiler_model,
            max_tokens=8192,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return message.content[0].text

    if provider in ("gemini", "google"):
        # Uses the official Google Gen AI SDK (`pip install google-genai`).
        # Docs: https://googleapis.github.io/python-genai/
        from google import genai
        from google.genai import types

        if not settings.google_api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY is not set. Add it to your .env file "
                "(get one at https://aistudio.google.com/app/apikey)."
            )
        client = genai.Client(api_key=settings.google_api_key)
        response = client.models.generate_content(
            model=settings.compiler_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
            ),
        )
        return response.text or ""

    raise ValueError(
        f"Unknown COMPILER_PROVIDER: {settings.compiler_provider!r}. "
        "Set it to 'openai', 'anthropic', or 'gemini' in your .env file."
    )


# ---------------------------------------------------------------------------
# Ingest workflow
# ---------------------------------------------------------------------------

def ingest(filepath: str) -> dict:
    """Process a single raw source file and write validated wiki pages.

    Returns: {"pages_created": [...], "pages_updated": [...], "skipped": bool}
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Source file not found: {filepath}")

    ensure_wiki_structure(settings.wiki_dir)

    # Skip files already ingested (deduplication by hash)
    fhash = file_hash(filepath)
    if fhash in get_ingested_hashes(settings.wiki_dir):
        console.print(f"[dim]  Skipped (already ingested): {path.name}[/dim]")
        return {"pages_created": [], "pages_updated": [], "skipped": True}

    source_content = read_file(filepath)
    if not source_content.strip():
        console.print(f"[yellow]  Warning: {path.name} is empty, skipping.[/yellow]")
        return {"pages_created": [], "pages_updated": [], "skipped": True}

    console.print(f"\n[bold cyan]Ingesting:[/bold cyan] {path.name}")

    schema = read_file(settings.schema_path)
    index_content = read_file(f"{settings.wiki_dir}/index.md")

    system = INGEST_SYSTEM_PROMPT.format(schema=schema, today=_today)
    user = (
        f"## Raw Source: {path.name}\n\n{source_content}\n\n"
        f"## Current Wiki Index\n\n{index_content}\n\n"
        f"## Source File Hash\n\n{fhash}"
    )

    _print_prompt_size({
        "system_base": INGEST_SYSTEM_PROMPT.format(schema="", today=_today),
        "schema": schema,
        "source": source_content,
        "index": index_content,
        "metadata": f"## Raw Source: {path.name}\n\n## Current Wiki Index\n\n## Source File Hash\n\n{fhash}",
    })
    console.print("  [dim]Calling LLM...[/dim]")
    raw_response = call_llm(system, user, expect_json=True)
    data = json.loads(raw_response)

    console.print(f"  [dim]Analysis: {data.get('analysis', '')}[/dim]")

    pages_created: list[str] = []
    pages_updated: list[str] = []
    index_entries: list[IndexEntry] = []

    # Write new concept/entity/comparison pages
    for page_data in data.get("new_pages", []):
        result = _write_new_page(page_data, filepath, fhash)
        if result:
            pages_created.append(result)

    # Write QA pages
    for qa_data in data.get("qa_pairs", []):
        result = _write_new_page(qa_data, filepath, fhash)
        if result:
            pages_created.append(result)

    # Apply updates to existing pages
    for update in data.get("updated_pages", []):
        result = _apply_update(update)
        if result:
            pages_updated.append(result)

    # Build index entries
    for entry_data in data.get("index_entries", []):
        try:
            entry = IndexEntry(
                name=entry_data["name"],
                summary=entry_data["summary"],
                page_type=PageType(entry_data["page_type"]),
            )
            index_entries.append(entry)
        except Exception as e:
            console.print(f"[yellow]  Bad index entry skipped: {e}[/yellow]")

    if index_entries:
        add_to_index(settings.wiki_dir, index_entries)

    # Append to operation log
    append_log(
        settings.wiki_dir,
        LogEntry(
            operation="ingest",
            subject=path.name,
            source=str(filepath),
            pages_created=pages_created,
            pages_updated=pages_updated,
            file_hash=fhash,
        ),
    )

    # Post-ingest deterministic validation
    issues = validate_wiki(settings.wiki_dir)
    if issues:
        console.print(f"[yellow]  {len(issues)} validation issue(s) after ingest:[/yellow]")
        for issue in issues[:5]:
            console.print(f"    [yellow dim]• {issue}[/yellow dim]")
        if len(issues) > 5:
            console.print(f"    [dim]...and {len(issues) - 5} more[/dim]")

    console.print(
        f"  [green]✓ Created {len(pages_created)} pages, "
        f"updated {len(pages_updated)} pages[/green]"
    )
    return {"pages_created": pages_created, "pages_updated": pages_updated, "skipped": False}


def _write_new_page(page_data: dict, source_filepath: str, fhash: str) -> str | None:
    """Validate and atomically write a new wiki page.

    Returns the filename on success, None if validation fails.
    """
    filename = page_data.get("filename", "").strip()
    if not filename:
        console.print("[yellow]  Skipping page with no filename[/yellow]")
        return None

    try:
        dest_path = _safe_wiki_path(filename)
        existing_pages = find_all_wiki_pages(settings.wiki_dir)
        existing_path = existing_pages.get(dest_path.stem)
        if existing_path and Path(existing_path).resolve() != dest_path:
            raise ValueError(f"duplicate page name already exists: {dest_path.stem}")

        fm_data = page_data.get("frontmatter", {})
        # Ensure source attribution is present
        if not fm_data.get("sources"):
            fm_data["sources"] = [{"filename": source_filepath, "hash": fhash}]

        fm = PageFrontmatter(**fm_data)
        page = WikiPage(
            frontmatter=fm,
            body=page_data.get("body", ""),
            filepath=str(dest_path),
        )
        atomic_write(str(dest_path), page.to_markdown())
        console.print(f"  [green]+ {filename}[/green]")
        return filename
    except Exception as e:
        console.print(f"  [red]✗ {filename} rejected: {e}[/red]")
        return None


def _apply_update(update: dict) -> str | None:
    """Apply an update to an existing wiki page.

    Supported actions:
    - "rewrite_current_understanding": rewrites the Current Understanding section,
      updates the TLDR blockquote, and prepends a new Change Log entry.
    - "append": appends raw content to the end of the body (legacy fallback).
    - "revise": full body replacement (legacy fallback).

    Preserves frontmatter fields that shouldn't change (created date, original sources),
    then rewrites atomically.
    """
    filename = update.get("filename", "").strip()
    if not filename:
        return None

    try:
        dest_path = _safe_wiki_path(filename)
    except Exception as e:
        console.print(f"  [red]✗ {filename} rejected: {e}[/red]")
        return None

    if not dest_path.exists():
        console.print(f"  [yellow]  Update target not found: {filename} (skipping)[/yellow]")
        return None

    action = update.get("action", "append")
    reason = update.get("reason", "")

    try:
        existing = read_file(str(dest_path))
        page = WikiPage.from_markdown(existing, str(dest_path))

        # Update the 'updated' date but preserve 'created'
        page.frontmatter.updated = _today

        if action == "rewrite_current_understanding":
            new_body = _merge_current_understanding(
                body=page.body,
                new_tldr=update.get("new_tldr", ""),
                new_current_understanding=update.get("new_current_understanding", ""),
                changelog_entry=update.get("changelog_entry", reason or "Updated."),
            )
        elif action == "revise":
            new_body = update.get("content", page.body)
        else:  # "append" or anything else
            content_to_add = update.get("content", "")
            new_body = page.body.rstrip() + "\n\n" + content_to_add

        updated_page = WikiPage(
            frontmatter=page.frontmatter,
            body=new_body,
            filepath=str(dest_path),
        )
        atomic_write(str(dest_path), updated_page.to_markdown())
        console.print(f"  [blue]~ {filename}[/blue]" + (f" ({reason})" if reason else ""))
        return filename
    except Exception as e:
        console.print(f"  [red]✗ Failed to update {filename}: {e}[/red]")
        return None


def _merge_current_understanding(
    body: str,
    new_tldr: str,
    new_current_understanding: str,
    changelog_entry: str,
) -> str:
    """Rewrite the Current Understanding section and prepend a Change Log entry.

    Rules:
    - TLDR blockquote (first line starting with "> TLDR:") is replaced with new_tldr.
    - The "## Current Understanding" section content is replaced with new_current_understanding.
    - A new dated entry is prepended to the "## Change Log" section.
    - All other sections are preserved untouched.
    - If a section doesn't exist yet, it is appended.
    """
    lines = body.split("\n")
    new_log_line = f"- **{_today}** | source: compiler — {changelog_entry}"

    # --- Pass 1: replace TLDR blockquote ---
    if new_tldr:
        for i, line in enumerate(lines):
            if line.strip().startswith("> TLDR:"):
                lines[i] = f"> TLDR: {new_tldr.strip().removeprefix('TLDR:').strip()}"
                break

    # --- Pass 2: replace Current Understanding section ---
    if new_current_understanding:
        start = None
        end = None
        for i, line in enumerate(lines):
            if line.strip() == "## Current Understanding":
                start = i
                continue
            if start is not None and line.startswith("## ") and i > start:
                end = i
                break
        if start is not None:
            if end is None:
                end = len(lines)
            replacement = [
                "## Current Understanding",
                "",
                new_current_understanding.strip(),
                "",
            ]
            lines = lines[:start] + replacement + lines[end:]
        else:
            # Section not found — prepend after TLDR
            lines = [f"> TLDR: {new_tldr.strip()}", "", "## Current Understanding", "",
                     new_current_understanding.strip(), ""] + lines

    # --- Pass 3: prepend new entry to Change Log ---
    changelog_idx = None
    for i, line in enumerate(lines):
        if line.strip() == "## Change Log":
            changelog_idx = i
            break

    if changelog_idx is not None:
        # Insert after the "## Change Log" header (and any blank line after it)
        insert_at = changelog_idx + 1
        while insert_at < len(lines) and lines[insert_at].strip() == "":
            insert_at += 1
        lines.insert(insert_at, new_log_line)
    else:
        # No Change Log section yet — append one
        lines += ["", "---", "", "## Change Log", "", new_log_line]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Compile workflow (batch all unprocessed files)
# ---------------------------------------------------------------------------

def compile_all() -> dict:
    """Find and process all unprocessed raw files. Returns summary dict."""
    ensure_wiki_structure(settings.wiki_dir)
    unprocessed = find_unprocessed_files(settings.raw_dir, settings.wiki_dir)

    if not unprocessed:
        console.print("[green]Wiki is up to date — no unprocessed files found.[/green]")
        return {"processed": 0, "pages_created": [], "pages_updated": []}

    console.print(f"[bold]Found {len(unprocessed)} unprocessed file(s) in {settings.raw_dir}[/bold]")

    all_created: list[str] = []
    all_updated: list[str] = []
    processed = 0
    failed = 0

    for filepath, _ in unprocessed:
        try:
            result = ingest(filepath)
            if not result.get("skipped"):
                all_created.extend(result["pages_created"])
                all_updated.extend(result["pages_updated"])
                processed += 1
        except Exception as e:
            console.print(f"[red]✗ Failed to process {filepath}: {e}[/red]")
            failed += 1

    console.print(Panel(
        f"[bold green]Compilation complete[/bold green]\n"
        f"Files processed: {processed}  •  Failed: {failed}\n"
        f"Pages created: {len(all_created)}  •  Pages updated: {len(all_updated)}",
        title="Summary",
    ))
    return {"processed": processed, "pages_created": all_created, "pages_updated": all_updated}


# ---------------------------------------------------------------------------
# Lint workflow
# ---------------------------------------------------------------------------

def lint() -> dict:
    """Run deterministic checks + LLM quality review on the wiki."""
    console.print("[bold]Running wiki health checks...[/bold]\n")

    # Step 1: Deterministic structural checks (no LLM needed)
    pages = find_all_wiki_pages(settings.wiki_dir)
    issues = validate_wiki(settings.wiki_dir)
    issues.extend(check_thin_pages(pages))
    issues.extend(check_link_orphans(pages))
    console.print(f"[bold]Structural and maintenance checks:[/bold] {len(issues)} issue(s)")
    if issues:
        _print_grouped_issues(issues)
    if not issues:
        console.print("  [green]✓ All structural checks passed[/green]")

    # Step 2: LLM quality review on a sample of pages
    index_content = read_file(f"{settings.wiki_dir}/index.md")

    if not pages:
        console.print("\n[yellow]Wiki is empty — nothing to review.[/yellow]")
        append_log(settings.wiki_dir, LogEntry(
            operation="lint", subject="wiki health check",
            pages_created=[], pages_updated=[],
        ))
        return {"structural_issues": issues, "llm_issues": [], "health_score": None}

    # Sample up to 10 pages to keep the prompt manageable
    sample = list(pages.items())[:10]
    pages_text = ""
    for name, filepath in sample:
        content = read_file(filepath)
        pages_text += f"\n\n--- Page: {name} ---\n{content[:600]}"

    console.print("\n[bold]Running LLM quality review...[/bold]")
    try:
        user = (
            f"## Wiki Index\n\n{index_content}\n\n"
            f"## Page Samples (first {len(sample)} pages)\n{pages_text}"
        )
        _print_prompt_size({
            "system": LINT_SYSTEM_PROMPT,
            "index": index_content,
            "page_samples": pages_text,
        })
        raw = call_llm(LINT_SYSTEM_PROMPT, user, expect_json=True)
        result = json.loads(raw)

        score = result.get("health_score", "?")
        summary = result.get("summary", "")
        console.print(f"\n[bold]Health Score:[/bold] {score}/100")
        console.print(f"[dim]{summary}[/dim]\n")

        llm_issues = result.get("issues", [])
        if llm_issues:
            table = Table(title="LLM Suggestions", show_lines=True)
            table.add_column("Type", style="yellow", width=22)
            table.add_column("Page", style="cyan", width=28)
            table.add_column("Description + Suggestion")
            for issue in llm_issues:
                table.add_row(
                    issue.get("type", ""),
                    issue.get("page", ""),
                    f"{issue.get('description', '')}\n→ {issue.get('suggestion', '')}",
                )
            console.print(table)
        else:
            console.print("[green]No quality issues found by LLM review.[/green]")

        result = {
            "structural_issues": issues,
            "llm_issues": llm_issues,
            "health_score": score,
        }

    except Exception as e:
        console.print(f"[red]LLM review failed: {e}[/red]")
        result = {"structural_issues": issues, "llm_issues": [], "health_score": None}

    # Record lint run in log.md so the stats endpoint can report last_lint
    append_log(
        settings.wiki_dir,
        LogEntry(
            operation="lint",
            subject="wiki health check",
            pages_created=[],
            pages_updated=[],
        ),
    )
    return result


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    if len(sys.argv) < 2:
        console.print(
            "[bold]Usage:[/bold]\n"
            "  python -m src.compiler ingest <file>  — process one raw file\n"
            "  python -m src.compiler compile        — process all unprocessed files\n"
            "  python -m src.compiler lint           — run health checks"
        )
        sys.exit(1)

    command = sys.argv[1]

    if command == "ingest":
        if len(sys.argv) < 3:
            console.print("[red]Usage: python -m src.compiler ingest <filepath>[/red]")
            sys.exit(1)
        try:
            ingest(sys.argv[2])
        except (FileNotFoundError, RuntimeError) as e:
            console.print(f"[red]Error: {e}[/red]")
            sys.exit(1)

    elif command == "compile":
        compile_all()

    elif command == "lint":
        lint()

    else:
        console.print(f"[red]Unknown command: {command!r}[/red]")
        console.print("Available commands: ingest, compile, lint")
        sys.exit(1)


if __name__ == "__main__":
    main()
