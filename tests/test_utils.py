"""
Unit tests for src/utils.py — Pydantic models, atomic I/O, index parsing, validation.
"""

import os
import textwrap
from pathlib import Path

import pytest
import yaml

from src.utils import (
    PageType,
    PageFrontmatter,
    RelatedLink,
    SourceRef,
    WikiPage,
    LogEntry,
    IndexEntry,
    atomic_write,
    read_file,
    ensure_wiki_structure,
    file_hash,
    parse_index,
    rebuild_index,
    add_to_index,
    append_log,
    extract_wikilinks,
    find_all_wiki_pages,
    validate_wiki,
    get_ingested_hashes,
    find_unprocessed_files,
    _extract_changelog_dates,
    _check_staleness,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_wiki(tmp_path):
    """A temporary wiki directory seeded with the standard structure."""
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    ensure_wiki_structure(str(wiki))
    return wiki


@pytest.fixture
def tmp_raw(tmp_path):
    """A temporary raw sources directory with one sample file."""
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "sample.md").write_text("# Sample Article\n\nContent here.", encoding="utf-8")
    return raw


@pytest.fixture
def valid_frontmatter_dict():
    return {
        "title": "Transformer Attention",
        "type": "concept",
        "tags": ["transformers", "attention"],
        "sources": [{"filename": "raw/article.md", "hash": "abc12345"}],
        "related": ["[[self-attention]]"],
        "confidence": "high",
        "created": "2026-04-05",
        "updated": "2026-04-05",
        "summary": "How transformers compute attention scores",
    }


# ---------------------------------------------------------------------------
# PageFrontmatter validation
# ---------------------------------------------------------------------------

class TestPageFrontmatter:
    def test_valid_frontmatter(self, valid_frontmatter_dict):
        fm = PageFrontmatter(**valid_frontmatter_dict)
        assert fm.title == "Transformer Attention"
        assert fm.type == PageType.CONCEPT
        assert fm.confidence == "high"

    def test_defaults_are_populated(self):
        fm = PageFrontmatter(title="Minimal Page", type="entity")
        assert fm.tags == []
        assert fm.sources == []
        assert fm.related == []
        assert fm.confidence == "medium"
        assert fm.created  # not empty
        assert fm.updated  # not empty

    def test_invalid_confidence_rejected(self, valid_frontmatter_dict):
        valid_frontmatter_dict["confidence"] = "very-high"
        with pytest.raises(Exception):
            PageFrontmatter(**valid_frontmatter_dict)

    def test_title_too_long_rejected(self, valid_frontmatter_dict):
        valid_frontmatter_dict["title"] = "x" * 201
        with pytest.raises(Exception):
            PageFrontmatter(**valid_frontmatter_dict)

    def test_empty_title_rejected(self, valid_frontmatter_dict):
        valid_frontmatter_dict["title"] = ""
        with pytest.raises(Exception):
            PageFrontmatter(**valid_frontmatter_dict)

    def test_all_page_types_accepted(self):
        for pt in ["concept", "entity", "comparison", "qa", "answer"]:
            fm = PageFrontmatter(title="Test", type=pt)
            assert fm.type == PageType(pt)

    def test_clean_related_accepts_plain_strings(self):
        fm = PageFrontmatter(title="T", type="concept", related=["[[a]]", "[[b]]"])
        names = [r.page for r in fm.related]
        assert "[[a]]" in names
        assert "[[b]]" in names

    def test_clean_related_accepts_rich_dicts(self):
        fm = PageFrontmatter(title="T", type="concept", related=[
            {"page": "[[a]]", "context": "why a is related"}
        ])
        assert fm.related[0].page == "[[a]]"
        assert fm.related[0].context == "why a is related"

    def test_clean_related_skips_empty_strings(self):
        fm = PageFrontmatter(title="T", type="concept", related=["[[a]]", ""])
        assert len(fm.related) == 1


# ---------------------------------------------------------------------------
# WikiPage round-trip
# ---------------------------------------------------------------------------

class TestWikiPage:
    def test_to_markdown_has_frontmatter_and_body(self, valid_frontmatter_dict):
        fm = PageFrontmatter(**valid_frontmatter_dict)
        page = WikiPage(frontmatter=fm, body="## TLDR\n\nSomething here.")
        md = page.to_markdown()
        assert md.startswith("---")
        assert "title: Transformer Attention" in md
        assert "## TLDR" in md

    def test_from_markdown_round_trip(self, valid_frontmatter_dict):
        fm = PageFrontmatter(**valid_frontmatter_dict)
        page = WikiPage(frontmatter=fm, body="## Body\n\nContent.")
        md = page.to_markdown()

        restored = WikiPage.from_markdown(md)
        assert restored.frontmatter.title == fm.title
        assert restored.frontmatter.type == fm.type
        assert "## Body" in restored.body

    def test_round_trip_preserves_rich_related(self):
        fm = PageFrontmatter(
            title="T", type="concept",
            related=[{"page": "[[rag]]", "context": "RAG uses transformers for encoding"}],
        )
        page = WikiPage(frontmatter=fm, body="body")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert len(restored.frontmatter.related) == 1
        assert restored.frontmatter.related[0].page == "[[rag]]"

    def test_round_trip_collapses_context_free_related(self):
        """Related links with no context should serialize as plain strings."""
        fm = PageFrontmatter(title="T", type="concept", related=["[[rag]]"])
        md = WikiPage(frontmatter=fm, body="body").to_markdown()
        # Should appear as a plain string, not a dict
        assert "page:" not in md
        assert "[[rag]]" in md

    def test_from_markdown_invalid_type_raises(self):
        bad_md = textwrap.dedent("""\
            ---
            title: Bad Page
            type: nonexistent_type
            confidence: high
            ---

            Body.
        """)
        with pytest.raises(Exception):
            WikiPage.from_markdown(bad_md)


# ---------------------------------------------------------------------------
# Atomic file I/O
# ---------------------------------------------------------------------------

class TestAtomicWrite:
    def test_writes_content_correctly(self, tmp_path):
        filepath = str(tmp_path / "test.md")
        atomic_write(filepath, "hello world")
        assert Path(filepath).read_text() == "hello world"

    def test_creates_parent_directories(self, tmp_path):
        filepath = str(tmp_path / "a" / "b" / "c.md")
        atomic_write(filepath, "nested content")
        assert Path(filepath).read_text() == "nested content"

    def test_no_tmp_files_left_on_success(self, tmp_path):
        atomic_write(str(tmp_path / "file.md"), "content")
        tmp_files = list(tmp_path.glob("*.tmp"))
        assert tmp_files == []

    def test_overwrite_existing_file(self, tmp_path):
        p = str(tmp_path / "file.md")
        atomic_write(p, "original")
        atomic_write(p, "updated")
        assert Path(p).read_text() == "updated"


class TestReadFile:
    def test_returns_content(self, tmp_path):
        p = tmp_path / "file.md"
        p.write_text("content", encoding="utf-8")
        assert read_file(str(p)) == "content"

    def test_returns_empty_string_for_missing(self, tmp_path):
        assert read_file(str(tmp_path / "nonexistent.md")) == ""


class TestFileHash:
    def test_same_content_same_hash(self, tmp_path):
        p1 = tmp_path / "a.md"
        p2 = tmp_path / "b.md"
        p1.write_bytes(b"identical content")
        p2.write_bytes(b"identical content")
        assert file_hash(str(p1)) == file_hash(str(p2))

    def test_different_content_different_hash(self, tmp_path):
        p1 = tmp_path / "a.md"
        p2 = tmp_path / "b.md"
        p1.write_bytes(b"content one")
        p2.write_bytes(b"content two")
        assert file_hash(str(p1)) != file_hash(str(p2))

    def test_hash_is_8_chars(self, tmp_path):
        p = tmp_path / "file.md"
        p.write_bytes(b"any content")
        assert len(file_hash(str(p))) == 8


# ---------------------------------------------------------------------------
# Wiki structure
# ---------------------------------------------------------------------------

class TestEnsureWikiStructure:
    def test_creates_expected_directories(self, tmp_path):
        wiki = tmp_path / "wiki"
        ensure_wiki_structure(str(wiki))
        for d in ["concepts", "entities", "comparisons", "qa", "answers"]:
            assert (wiki / d).is_dir()

    def test_creates_index_and_log(self, tmp_path):
        wiki = tmp_path / "wiki"
        ensure_wiki_structure(str(wiki))
        assert (wiki / "index.md").exists()
        assert (wiki / "log.md").exists()

    def test_idempotent(self, tmp_path):
        wiki = tmp_path / "wiki"
        ensure_wiki_structure(str(wiki))
        ensure_wiki_structure(str(wiki))  # second call must not raise or overwrite
        assert (wiki / "index.md").exists()


# ---------------------------------------------------------------------------
# Index operations
# ---------------------------------------------------------------------------

class TestParseIndex:
    def test_empty_index_returns_empty_sections(self, tmp_wiki):
        sections = parse_index(str(tmp_wiki))
        for key in ["concepts", "entities", "comparisons", "qa", "answers"]:
            assert sections[key] == []

    def test_parses_entries_correctly(self, tmp_wiki):
        content = textwrap.dedent("""\
            # Index

            ## Concepts
            - [[transformer-attention]] — How transformers compute attention scores

            ## Entities
            - [[openai]] — AI research company and API provider

            ## Comparisons

            ## QA

            ## Answers
        """)
        atomic_write(str(tmp_wiki / "index.md"), content)
        sections = parse_index(str(tmp_wiki))
        assert len(sections["concepts"]) == 1
        assert sections["concepts"][0].name == "transformer-attention"
        assert sections["entities"][0].name == "openai"

    def test_add_to_index_no_duplicates(self, tmp_wiki):
        entry = IndexEntry(name="rag", summary="Retrieval-Augmented Generation", page_type=PageType.CONCEPT)
        add_to_index(str(tmp_wiki), [entry])
        add_to_index(str(tmp_wiki), [entry])  # add same entry twice
        sections = parse_index(str(tmp_wiki))
        names = [e.name for e in sections["concepts"]]
        assert names.count("rag") == 1

    def test_rebuild_index_round_trip(self, tmp_wiki):
        entries = [
            IndexEntry(name="concept-a", summary="Summary A", page_type=PageType.CONCEPT),
            IndexEntry(name="entity-b", summary="Summary B", page_type=PageType.ENTITY),
        ]
        add_to_index(str(tmp_wiki), entries)
        sections = parse_index(str(tmp_wiki))
        assert any(e.name == "concept-a" for e in sections["concepts"])
        assert any(e.name == "entity-b" for e in sections["entities"])


# ---------------------------------------------------------------------------
# Log operations
# ---------------------------------------------------------------------------

class TestAppendLog:
    def test_appends_entry_to_log(self, tmp_wiki):
        entry = LogEntry(
            operation="ingest",
            subject="sample.md",
            source="raw/sample.md",
            pages_created=["concepts/test.md"],
            file_hash="abc12345",
        )
        append_log(str(tmp_wiki), entry)
        log_content = read_file(str(tmp_wiki / "log.md"))
        assert "ingest" in log_content
        assert "sample.md" in log_content
        assert "abc12345" in log_content

    def test_multiple_entries_accumulate(self, tmp_wiki):
        for i in range(3):
            append_log(str(tmp_wiki), LogEntry(operation="query", subject=f"question-{i}"))
        log_content = read_file(str(tmp_wiki / "log.md"))
        assert log_content.count("query") == 3


# ---------------------------------------------------------------------------
# Wikilink extraction
# ---------------------------------------------------------------------------

class TestExtractWikilinks:
    def test_finds_single_link(self):
        assert extract_wikilinks("See [[transformer-attention]]") == ["transformer-attention"]

    def test_finds_multiple_links(self):
        links = extract_wikilinks("See [[rag]] and also [[finetuning]] for details.")
        assert set(links) == {"rag", "finetuning"}

    def test_no_links_returns_empty(self):
        assert extract_wikilinks("No links here.") == []

    def test_ignores_partial_brackets(self):
        links = extract_wikilinks("Not [[a link] or [not either]]")
        # Only [[a link] has both opening brackets but incomplete — should not match
        assert "a link" not in links

    def test_extracts_links_from_frontmatter_style(self):
        text = 'related: ["[[page-one]]", "[[page-two]]"]'
        links = extract_wikilinks(text)
        assert "page-one" in links
        assert "page-two" in links

    def test_no_false_positives_on_array_access(self):
        assert extract_wikilinks("Use array[index] and dict[key] normally.") == []


# ---------------------------------------------------------------------------
# Wiki validation
# ---------------------------------------------------------------------------

def _write_page(wiki_dir: Path, section: str, name: str, body: str = "", related: list = None):
    """Helper: write a minimal valid wiki page."""
    fm = PageFrontmatter(
        title=name.replace("-", " ").title(),
        type=section.rstrip("s") if section != "comparisons" else "comparison",
        related=related or [],
    )
    page = WikiPage(frontmatter=fm, body=body)
    path = wiki_dir / section / f"{name}.md"
    atomic_write(str(path), page.to_markdown())
    return name


class TestValidateWiki:
    def test_empty_wiki_has_no_issues(self, tmp_wiki):
        issues = validate_wiki(str(tmp_wiki))
        assert issues == []

    def test_orphan_page_detected(self, tmp_wiki):
        """Page on disk but not in index.md → ORPHAN issue."""
        _write_page(tmp_wiki, "concepts", "orphan-concept")
        # Don't add to index
        issues = validate_wiki(str(tmp_wiki))
        assert any("ORPHAN" in i for i in issues)

    def test_missing_file_detected(self, tmp_wiki):
        """Index references a page that has no file on disk → MISSING issue."""
        add_to_index(str(tmp_wiki), [
            IndexEntry(name="ghost-page", summary="doesn't exist", page_type=PageType.CONCEPT)
        ])
        issues = validate_wiki(str(tmp_wiki))
        assert any("MISSING" in i for i in issues)

    def test_broken_wikilink_detected(self, tmp_wiki):
        """Page links to a page that doesn't exist → BROKEN_LINK issue."""
        name = _write_page(tmp_wiki, "concepts", "real-page", body="See [[nonexistent-page]].")
        add_to_index(str(tmp_wiki), [
            IndexEntry(name=name, summary="A real page", page_type=PageType.CONCEPT)
        ])
        issues = validate_wiki(str(tmp_wiki))
        assert any("BROKEN_LINK" in i for i in issues)

    def test_valid_wikilink_no_issue(self, tmp_wiki):
        """Internal link that resolves → no issue."""
        a = _write_page(tmp_wiki, "concepts", "page-a", body="See [[page-b]].")
        b = _write_page(tmp_wiki, "concepts", "page-b", body="See [[page-a]].")
        add_to_index(str(tmp_wiki), [
            IndexEntry(name=a, summary="A", page_type=PageType.CONCEPT),
            IndexEntry(name=b, summary="B", page_type=PageType.CONCEPT),
        ])
        issues = validate_wiki(str(tmp_wiki))
        assert not any("BROKEN_LINK" in i for i in issues)

    def test_invalid_frontmatter_detected(self, tmp_wiki):
        """Page with invalid frontmatter → INVALID_FRONTMATTER issue."""
        bad_md = "---\ntitle: \"\"\ntype: concept\n---\n\nBody."
        atomic_write(str(tmp_wiki / "concepts" / "bad-page.md"), bad_md)
        add_to_index(str(tmp_wiki), [
            IndexEntry(name="bad-page", summary="bad", page_type=PageType.CONCEPT)
        ])
        issues = validate_wiki(str(tmp_wiki))
        assert any("INVALID_FRONTMATTER" in i for i in issues)


# ---------------------------------------------------------------------------
# Hash tracking / deduplication
# ---------------------------------------------------------------------------

class TestHashTracking:
    def test_get_ingested_hashes_empty_log(self, tmp_wiki):
        hashes = get_ingested_hashes(str(tmp_wiki))
        assert hashes == set()

    def test_get_ingested_hashes_after_append(self, tmp_wiki):
        append_log(str(tmp_wiki), LogEntry(operation="ingest", subject="f.md", file_hash="abc12345"))
        hashes = get_ingested_hashes(str(tmp_wiki))
        assert "abc12345" in hashes

    def test_find_unprocessed_files_all_new(self, tmp_wiki, tmp_raw):
        unprocessed = find_unprocessed_files(str(tmp_raw), str(tmp_wiki))
        assert len(unprocessed) == 1
        assert "sample.md" in unprocessed[0][0]

    def test_find_unprocessed_files_skips_ingested(self, tmp_wiki, tmp_raw):
        sample = tmp_raw / "sample.md"
        h = file_hash(str(sample))
        append_log(str(tmp_wiki), LogEntry(operation="ingest", subject="sample.md", file_hash=h))
        unprocessed = find_unprocessed_files(str(tmp_raw), str(tmp_wiki))
        assert unprocessed == []

    def test_find_unprocessed_ignores_dotfiles(self, tmp_wiki, tmp_raw):
        (tmp_raw / ".hidden").write_text("hidden", encoding="utf-8")
        unprocessed = find_unprocessed_files(str(tmp_raw), str(tmp_wiki))
        assert all(".hidden" not in fp for fp, _ in unprocessed)


# ---------------------------------------------------------------------------
# RelatedLink model
# ---------------------------------------------------------------------------

class TestRelatedLink:
    def test_plain_string_page_name(self):
        link = RelatedLink(page="[[transformer-architecture]]")
        assert link.page_name() == "transformer-architecture"

    def test_page_name_without_brackets(self):
        link = RelatedLink(page="plain-name")
        assert link.page_name() == "plain-name"

    def test_context_defaults_to_empty(self):
        link = RelatedLink(page="[[rag]]")
        assert link.context == ""

    def test_rich_link_with_context(self):
        link = RelatedLink(page="[[chromadb]]", context="Used as a vector store in RAG")
        assert link.context == "Used as a vector store in RAG"
        assert link.page_name() == "chromadb"


# ---------------------------------------------------------------------------
# Staleness detection
# ---------------------------------------------------------------------------

class TestStaleness:
    def test_extract_changelog_dates_finds_entries(self):
        body = textwrap.dedent("""\
            > TLDR: Something.

            ## Current Understanding

            Content.

            ---

            ## Change Log

            - **2026-04-01** | source: paper.md — Updated.
            - **2026-01-15** | source: old.md — Initial.
        """)
        dates = _extract_changelog_dates(body)
        assert "2026-04-01" in dates
        assert "2026-01-15" in dates

    def test_extract_changelog_dates_empty_body(self):
        assert _extract_changelog_dates("No change log here.") == []

    def test_stale_when_changelog_newer_than_updated(self, tmp_wiki):
        """Rule 1: Change Log has entry newer than frontmatter 'updated' → STALE."""
        body = textwrap.dedent("""\
            > TLDR: Something.

            ## Current Understanding

            Old content.

            ---

            ## Change Log

            - **2026-04-01** | source: new.md — Something changed.
        """)
        fm = PageFrontmatter(
            title="Stale Page",
            type=PageType.CONCEPT,
            updated="2026-01-01",
            created="2026-01-01",
        )
        page = WikiPage(frontmatter=fm, body=body)
        path = tmp_wiki / "concepts" / "stale-page.md"
        atomic_write(str(path), page.to_markdown())

        pages = {"stale-page": str(path)}
        issues = _check_staleness(str(tmp_wiki), pages)
        assert any("stale-page" in i for i in issues)

    def test_not_stale_when_dates_match(self, tmp_wiki):
        """Rule 1: Change Log date equals frontmatter updated → not stale."""
        body = textwrap.dedent("""\
            > TLDR: Current.

            ## Current Understanding

            Content.

            ---

            ## Change Log

            - **2026-04-05** | source: src.md — Initial.
        """)
        fm = PageFrontmatter(
            title="Fresh Page",
            type=PageType.CONCEPT,
            updated="2026-04-05",
            created="2026-04-05",
        )
        page = WikiPage(frontmatter=fm, body=body)
        path = tmp_wiki / "concepts" / "fresh-page.md"
        atomic_write(str(path), page.to_markdown())

        pages = {"fresh-page": str(path)}
        issues = _check_staleness(str(tmp_wiki), pages)
        assert not any("fresh-page" in i for i in issues)

    def test_stale_when_related_page_updated_more_recently(self, tmp_wiki):
        """Rule 2: page not updated for 30+ days, related page updated more recently → STALE."""
        old_body = "> TLDR: Old.\n\n## Current Understanding\n\nOld content."
        new_body = "> TLDR: New.\n\n## Current Understanding\n\nNew content."

        old_fm = PageFrontmatter(
            title="Old Page", type=PageType.CONCEPT,
            updated="2026-01-01", created="2026-01-01",
            related=[{"page": "[[new-page]]", "context": "related concept"}],
        )
        new_fm = PageFrontmatter(
            title="New Page", type=PageType.CONCEPT,
            updated="2026-04-05", created="2026-04-05",
        )

        old_path = tmp_wiki / "concepts" / "old-page.md"
        new_path = tmp_wiki / "concepts" / "new-page.md"
        atomic_write(str(old_path), WikiPage(frontmatter=old_fm, body=old_body).to_markdown())
        atomic_write(str(new_path), WikiPage(frontmatter=new_fm, body=new_body).to_markdown())

        pages = {"old-page": str(old_path), "new-page": str(new_path)}
        issues = _check_staleness(str(tmp_wiki), pages)
        # old-page should be flagged (it's the stale one)
        assert any("STALE: Page 'old-page'" in i for i in issues)
        # new-page should NOT be flagged as stale (it was recently updated)
        assert not any("STALE: Page 'new-page'" in i for i in issues)
