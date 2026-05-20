"""
Tests for src/server.py — FastAPI endpoints.

Uses FastAPI's synchronous TestClient (starlette-based) so pytest-asyncio
is not required.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.utils import (
    PageFrontmatter, WikiPage, PageType, IndexEntry,
    atomic_write, ensure_wiki_structure, add_to_index,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def wiki_with_pages(tmp_path):
    """A populated wiki in a temp directory."""
    wiki = tmp_path / "wiki"
    ensure_wiki_structure(str(wiki))

    pages = [
        ("concepts", "transformers", "concept",
         "Self-attention lets tokens attend to all others."),
        ("comparisons", "rag-vs-finetuning", "comparison",
         "RAG for facts, fine-tuning for behaviour."),
        ("qa", "transformers-qa", "qa",
         "## Q: What is self-attention?\n\nQ·Kᵀ dot product."),
    ]
    for section, name, ptype, body in pages:
        fm = PageFrontmatter(
            title=name.replace("-", " ").title(),
            type=ptype,
            summary=f"Summary of {name}",
            related=(
                [{"page": "[[transformers]]", "context": "Core architecture"}]
                if name != "transformers" else []
            ),
        )
        page = WikiPage(frontmatter=fm, body=body)
        dest = wiki / section / f"{name}.md"
        atomic_write(str(dest), page.to_markdown())

    add_to_index(str(wiki), [
        IndexEntry(name="transformers", summary="Transformer architecture", page_type=PageType.CONCEPT),
        IndexEntry(name="rag-vs-finetuning", summary="RAG vs fine-tuning", page_type=PageType.COMPARISON),
        IndexEntry(name="transformers-qa", summary="Q&A: Transformers", page_type=PageType.QA),
    ])
    return wiki


@pytest.fixture
def client(wiki_with_pages, tmp_path, monkeypatch):
    """A FastAPI TestClient configured to use the temp wiki."""
    import src.server as server_module
    from src.utils import Settings

    patched = Settings(
        wiki_dir=str(wiki_with_pages),
        raw_dir=str(tmp_path / "raw"),
    )
    monkeypatch.setattr(server_module, "settings", patched)
    return TestClient(server_module.app)


# ---------------------------------------------------------------------------
# /api/health
# ---------------------------------------------------------------------------

class TestHealth:
    def test_health_returns_ok(self, client):
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


# ---------------------------------------------------------------------------
# GET /api/wiki/pages
# ---------------------------------------------------------------------------

class TestListPages:
    def test_returns_sections(self, client):
        r = client.get("/api/wiki/pages")
        assert r.status_code == 200
        body = r.json()
        assert "sections" in body
        for section in ["concepts", "comparisons", "qa"]:
            assert section in body["sections"]

    def test_sections_contain_entries(self, client):
        r = client.get("/api/wiki/pages")
        concepts = r.json()["sections"]["concepts"]
        assert any(e["name"] == "transformers" for e in concepts)


# ---------------------------------------------------------------------------
# GET /api/wiki/pages/{section}/{page_name}
# ---------------------------------------------------------------------------

class TestGetPage:
    def test_existing_page_returns_content(self, client):
        r = client.get("/api/wiki/pages/concepts/transformers")
        assert r.status_code == 200
        body = r.json()
        assert "frontmatter" in body
        assert "body" in body
        assert "html" in body

    def test_frontmatter_fields_present(self, client):
        r = client.get("/api/wiki/pages/concepts/transformers")
        fm = r.json()["frontmatter"]
        assert fm["title"] == "Transformers"
        assert fm["type"] == "concept"

    def test_missing_page_returns_404(self, client):
        r = client.get("/api/wiki/pages/concepts/nonexistent")
        assert r.status_code == 404

    def test_invalid_section_returns_400(self, client):
        r = client.get("/api/wiki/pages/invalid-section/transformers")
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# GET /api/wiki/graph
# ---------------------------------------------------------------------------

class TestGetGraph:
    def test_returns_nodes_and_edges(self, client):
        r = client.get("/api/wiki/graph")
        assert r.status_code == 200
        body = r.json()
        assert "nodes" in body
        assert "edges" in body

    def test_nodes_include_all_pages(self, client):
        r = client.get("/api/wiki/graph")
        node_ids = {n["id"] for n in r.json()["nodes"]}
        assert "transformers" in node_ids
        assert "rag-vs-finetuning" in node_ids


# ---------------------------------------------------------------------------
# GET /api/wiki/stats
# ---------------------------------------------------------------------------

class TestGetStats:
    def test_returns_expected_fields(self, client):
        """tests.yaml: has_fields: [total_pages, by_type, total_words, total_wikilinks,
                                    orphan_pages, stale_pages]"""
        r = client.get("/api/wiki/stats")
        assert r.status_code == 200
        body = r.json()
        for field in ["total_pages", "by_type", "total_words",
                      "total_wikilinks", "orphan_pages", "stale_pages"]:
            assert field in body, f"Missing field: {field}"

    def test_total_pages_is_accurate(self, client):
        r = client.get("/api/wiki/stats")
        assert r.json()["total_pages"] == 3

    def test_by_type_breakdown(self, client):
        r = client.get("/api/wiki/stats")
        by_type = r.json()["by_type"]
        assert by_type["concepts"] == 1
        assert by_type["comparisons"] == 1
        assert by_type["qa"] == 1


# ---------------------------------------------------------------------------
# POST /api/chat
# ---------------------------------------------------------------------------

class TestChat:
    def test_chat_returns_answer_and_sources(self, client):
        """tests.yaml: POST /api/chat → {answer, sources}."""
        mock_result = {
            "answer": "Self-attention computes Q·Kᵀ/√d_k.",
            "sources": ["transformers"],
            "saved_as": None,
        }
        with patch("src.server.agent_ask", return_value=mock_result):
            r = client.post("/api/chat", json={"question": "What is RAG?"})

        assert r.status_code == 200
        body = r.json()
        assert "answer" in body
        assert "sources" in body

    def test_empty_question_returns_400(self, client):
        r = client.post("/api/chat", json={"question": "   "})
        assert r.status_code == 400

    def test_ollama_error_returns_503(self, client):
        with patch("src.server.agent_ask", side_effect=RuntimeError("Ollama not running")):
            r = client.post("/api/chat", json={"question": "What is RAG?"})
        assert r.status_code == 503


# ---------------------------------------------------------------------------
# POST /api/compiler/ingest
# ---------------------------------------------------------------------------

class TestCompilerIngest:
    def test_ingest_accepts_file_inside_raw_dir(self, client, tmp_path):
        raw = tmp_path / "raw"
        raw.mkdir(exist_ok=True)
        source = raw / "note.md"
        source.write_text("hello", encoding="utf-8")

        mock_result = {"pages_created": [], "pages_updated": [], "skipped": False}
        with patch("src.compiler.ingest", return_value=mock_result) as mock_ingest:
            r = client.post("/api/compiler/ingest", json={"filepath": "note.md"})

        assert r.status_code == 200
        assert r.json() == mock_result
        assert Path(mock_ingest.call_args.args[0]).resolve() == source.resolve()

    def test_ingest_rejects_file_outside_raw_dir(self, client, tmp_path):
        private_file = tmp_path / "secrets.md"
        private_file.write_text("secret", encoding="utf-8")

        r = client.post("/api/compiler/ingest", json={"filepath": str(private_file)})

        assert r.status_code == 400
        assert "RAW_DIR" in r.json()["detail"]

    def test_ingest_rejects_relative_traversal(self, client):
        r = client.post("/api/compiler/ingest", json={"filepath": "../.env"})

        assert r.status_code == 400
        assert "RAW_DIR" in r.json()["detail"]


# ---------------------------------------------------------------------------
# GET /api/wiki/validate
# ---------------------------------------------------------------------------

class TestValidate:
    def test_clean_wiki_is_healthy(self, client):
        r = client.get("/api/wiki/validate")
        assert r.status_code == 200
        body = r.json()
        assert "issues" in body
        assert "healthy" in body
        assert body["healthy"] is True

    def test_broken_link_detected(self, client, wiki_with_pages):
        broken_fm = PageFrontmatter(title="Broken Page", type=PageType.CONCEPT)
        broken_page = WikiPage(frontmatter=broken_fm, body="See [[ghost-page]].")
        atomic_write(
            str(wiki_with_pages / "concepts" / "broken-page.md"),
            broken_page.to_markdown(),
        )
        add_to_index(str(wiki_with_pages), [
            IndexEntry(name="broken-page", summary="broken", page_type=PageType.CONCEPT)
        ])

        r = client.get("/api/wiki/validate")
        body = r.json()
        assert body["healthy"] is False
        assert any("BROKEN_LINK" in i for i in body["issues"])
