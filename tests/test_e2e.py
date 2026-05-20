"""
End-to-end tests: WikiPage round-trip and index parse-rebuild cycle.
Maps to the 'integrity' section of tests.yaml.
"""

import textwrap
from pathlib import Path

import pytest

from src.utils import (
    PageFrontmatter, PageType, WikiPage, IndexEntry,
    atomic_write, ensure_wiki_structure,
    add_to_index, parse_index, rebuild_index,
)


# ---------------------------------------------------------------------------
# WikiPage markdown round-trip
# ---------------------------------------------------------------------------

class TestWikiPageRoundTrip:
    """tests.yaml integrity: WikiPage survives markdown roundtrip."""

    def _make_page(self, **overrides):
        defaults = dict(
            title="Test Page",
            type="concept",
            tags=["ml", "transformers"],
            body="# Test\n\nContent with [[wikilinks]].",
        )
        defaults.update(overrides)
        body = defaults.pop("body")
        fm = PageFrontmatter(**defaults)
        return WikiPage(frontmatter=fm, body=body)

    def test_title_preserved(self):
        page = self._make_page(title="My Test Page")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.title == "My Test Page"

    def test_type_preserved(self):
        page = self._make_page(type="comparison")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.type == PageType.COMPARISON

    def test_tags_preserved(self):
        page = self._make_page(tags=["rag", "retrieval", "search"])
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.tags == ["rag", "retrieval", "search"]

    def test_body_preserved(self):
        body = "# Title\n\nParagraph with [[link-one]] and [[link-two]]."
        page = self._make_page(body=body)
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.body.strip() == body.strip()

    def test_confidence_preserved(self):
        page = self._make_page(confidence="low")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.confidence == "low"

    def test_sources_preserved(self):
        page = self._make_page(sources=[{"filename": "raw/article.md", "hash": "abc12345"}])
        restored = WikiPage.from_markdown(page.to_markdown())
        assert len(restored.frontmatter.sources) == 1
        assert restored.frontmatter.sources[0].filename == "raw/article.md"

    def test_rich_related_preserved(self):
        page = self._make_page(related=[
            {"page": "[[rag]]", "context": "RAG is a related technique"}
        ])
        restored = WikiPage.from_markdown(page.to_markdown())
        assert len(restored.frontmatter.related) == 1
        assert restored.frontmatter.related[0].page == "[[rag]]"

    def test_summary_preserved(self):
        page = self._make_page(summary="A short summary of this page")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.summary == "A short summary of this page"

    def test_dates_preserved(self):
        page = self._make_page(created="2026-01-01", updated="2026-04-05")
        restored = WikiPage.from_markdown(page.to_markdown())
        assert restored.frontmatter.created == "2026-01-01"
        assert restored.frontmatter.updated == "2026-04-05"

    def test_wikilinks_in_body_survive_roundtrip(self):
        body = "See [[transformer-architecture]] and [[chromadb]] for details."
        page = self._make_page(body=body)
        restored = WikiPage.from_markdown(page.to_markdown())
        assert "[[transformer-architecture]]" in restored.body
        assert "[[chromadb]]" in restored.body

    def test_frontmatter_separator_present(self):
        page = self._make_page()
        md = page.to_markdown()
        assert md.startswith("---\n")
        # Second --- delimiter
        assert md.count("---") >= 2


# ---------------------------------------------------------------------------
# Index parse-rebuild cycle
# ---------------------------------------------------------------------------

class TestIndexRoundTrip:
    """tests.yaml integrity: Index survives parse-rebuild cycle."""

    @pytest.fixture
    def tmp_wiki(self, tmp_path):
        wiki = tmp_path / "wiki"
        ensure_wiki_structure(str(wiki))
        return wiki

    def _seed_entries(self, n: int, page_type: PageType = PageType.CONCEPT) -> list[IndexEntry]:
        return [
            IndexEntry(
                name=f"page-{i:02d}",
                summary=f"Summary for page {i}",
                page_type=page_type,
            )
            for i in range(n)
        ]

    def test_count_preserved_after_cycle(self, tmp_wiki):
        """tests.yaml: entries: 10, count_preserved: true."""
        entries = self._seed_entries(10)
        add_to_index(str(tmp_wiki), entries)

        sections = parse_index(str(tmp_wiki))
        rebuilt = rebuild_index(str(tmp_wiki), sections)
        atomic_write(str(tmp_wiki / "index.md"), rebuilt)

        sections_after = parse_index(str(tmp_wiki))
        total_after = sum(len(v) for v in sections_after.values())
        assert total_after == 10

    def test_no_data_loss_after_cycle(self, tmp_wiki):
        """tests.yaml: no_data_loss: true — names and summaries intact."""
        entries = self._seed_entries(5)
        add_to_index(str(tmp_wiki), entries)

        sections = parse_index(str(tmp_wiki))
        rebuilt = rebuild_index(str(tmp_wiki), sections)
        atomic_write(str(tmp_wiki / "index.md"), rebuilt)

        sections_after = parse_index(str(tmp_wiki))
        names_after = {e.name for e in sections_after["concepts"]}
        summaries_after = {e.summary for e in sections_after["concepts"]}

        for entry in entries:
            assert entry.name in names_after
            assert entry.summary in summaries_after

    def test_mixed_types_survive_cycle(self, tmp_wiki):
        concept = IndexEntry(name="rag", summary="Retrieval Augmented Generation", page_type=PageType.CONCEPT)
        entity = IndexEntry(name="chromadb", summary="Vector database", page_type=PageType.ENTITY)
        comparison = IndexEntry(name="rag-vs-finetuning", summary="A comparison", page_type=PageType.COMPARISON)

        add_to_index(str(tmp_wiki), [concept, entity, comparison])

        sections = parse_index(str(tmp_wiki))
        rebuilt = rebuild_index(str(tmp_wiki), sections)
        atomic_write(str(tmp_wiki / "index.md"), rebuilt)

        sections_after = parse_index(str(tmp_wiki))
        assert any(e.name == "rag" for e in sections_after["concepts"])
        assert any(e.name == "chromadb" for e in sections_after["entities"])
        assert any(e.name == "rag-vs-finetuning" for e in sections_after["comparisons"])

    def test_duplicate_entries_not_created_by_cycle(self, tmp_wiki):
        """Running add_to_index twice + rebuild should not duplicate entries."""
        entry = IndexEntry(name="unique-page", summary="Only once", page_type=PageType.CONCEPT)
        add_to_index(str(tmp_wiki), [entry])

        # Simulate a second run that re-adds the same entry
        add_to_index(str(tmp_wiki), [entry])

        sections = parse_index(str(tmp_wiki))
        names = [e.name for e in sections["concepts"]]
        assert names.count("unique-page") == 1
