"""
Robustness tests: atomic writes, LLM output rejection, graceful degradation.
Maps to the 'robustness' principles from SPEC.md and tests.yaml edge cases.
"""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from src.utils import (
    PageFrontmatter, PageType, WikiPage,
    atomic_write, read_file, ensure_wiki_structure,
    validate_wiki, find_all_wiki_pages, add_to_index, IndexEntry,
)


# ---------------------------------------------------------------------------
# Atomic write guarantees
# ---------------------------------------------------------------------------

class TestAtomicWriteRobustness:
    def test_no_tmp_files_on_success(self, tmp_path):
        """tests.yaml: no_tmp_files_left: true."""
        atomic_write(str(tmp_path / "file.md"), "content")
        tmp_files = list(tmp_path.glob("*.tmp"))
        assert tmp_files == []

    def test_content_matches_after_write(self, tmp_path):
        """tests.yaml: content_matches: true."""
        content = "# Hello World\n\nThis is content."
        p = str(tmp_path / "test-atomic.md")
        atomic_write(p, content)
        assert Path(p).read_text(encoding="utf-8") == content

    def test_file_exists_after_write(self, tmp_path):
        """tests.yaml: file_exists: true."""
        p = str(tmp_path / "test.md")
        atomic_write(p, "hello")
        assert Path(p).exists()

    def test_original_unchanged_if_write_raises(self, tmp_path):
        """tests.yaml: original_unchanged: true — simulate crash mid-write.

        If the rename step fails, the original file should be unmodified and
        no .tmp file should be left behind.
        """
        p = tmp_path / "file.md"
        p.write_text("original content", encoding="utf-8")

        # Patch os.replace to raise after writing the tmp file
        with patch("src.utils.os.replace", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                atomic_write(str(p), "new content")

        # Original file is unchanged
        assert p.read_text(encoding="utf-8") == "original content"
        # No .tmp files remain
        assert list(tmp_path.glob("*.tmp")) == []

    def test_concurrent_writes_to_same_path_dont_corrupt(self, tmp_path):
        """Multiple sequential writes to the same path all succeed cleanly."""
        p = str(tmp_path / "target.md")
        for i in range(10):
            atomic_write(p, f"content version {i}")
        assert Path(p).read_text(encoding="utf-8") == "content version 9"


# ---------------------------------------------------------------------------
# LLM output rejection
# ---------------------------------------------------------------------------

class TestLLMOutputRejection:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path, monkeypatch):
        self.wiki_dir = str(tmp_path / "wiki")
        self.raw_dir = str(tmp_path / "raw")
        Path(self.raw_dir).mkdir()
        ensure_wiki_structure(self.wiki_dir)

        import src.compiler as compiler_module
        self.compiler = compiler_module
        from src.utils import Settings
        monkeypatch.setattr(compiler_module, "settings", Settings(
            wiki_dir=self.wiki_dir,
            raw_dir=self.raw_dir,
            schema_path="./SCHEMA.md",
        ))

    def _write_raw(self, content: str = "# Article\n\nContent.") -> str:
        p = Path(self.raw_dir) / "article.md"
        p.write_text(content, encoding="utf-8")
        return str(p)

    def test_page_with_empty_title_rejected(self):
        """Pydantic validation rejects pages with empty title; file not written."""
        source = self._write_raw()
        bad_response = json.dumps({
            "analysis": "ok",
            "new_pages": [{"filename": "concepts/bad.md",
                           "frontmatter": {"title": "", "type": "concept"},
                           "body": "body"}],
            "updated_pages": [], "qa_pairs": [], "index_entries": [],
        })
        with patch.object(self.compiler, "call_llm", return_value=bad_response):
            result = self.compiler.ingest(source)

        assert len(result["pages_created"]) == 0
        assert not (Path(self.wiki_dir) / "concepts" / "bad.md").exists()

    def test_page_with_invalid_type_rejected(self):
        """Pydantic validation rejects unknown page types."""
        source = self._write_raw()
        bad_response = json.dumps({
            "analysis": "ok",
            "new_pages": [{"filename": "concepts/bad.md",
                           "frontmatter": {"title": "Valid Title", "type": "blogpost"},
                           "body": "body"}],
            "updated_pages": [], "qa_pairs": [], "index_entries": [],
        })
        with patch.object(self.compiler, "call_llm", return_value=bad_response):
            result = self.compiler.ingest(source)

        assert len(result["pages_created"]) == 0

    def test_valid_pages_written_despite_invalid_siblings(self):
        """Good pages are still written even if other pages in the same batch fail validation."""
        source = self._write_raw()
        response = json.dumps({
            "analysis": "ok",
            "new_pages": [
                {
                    "filename": "concepts/bad.md",
                    "frontmatter": {"title": "", "type": "concept"},
                    "body": "bad",
                },
                {
                    "filename": "concepts/good.md",
                    "frontmatter": {
                        "title": "Good Page", "type": "concept",
                        "tags": [], "sources": [], "related": [],
                        "confidence": "high",
                        "created": "2026-04-06", "updated": "2026-04-06",
                        "summary": "A valid page",
                    },
                    "body": "## Current Understanding\n\nGood content.",
                },
            ],
            "updated_pages": [], "qa_pairs": [], "index_entries": [],
        })
        with patch.object(self.compiler, "call_llm", return_value=response):
            result = self.compiler.ingest(source)

        assert any("concepts/good.md" in p for p in result["pages_created"])
        assert not (Path(self.wiki_dir) / "concepts" / "bad.md").exists()
        assert (Path(self.wiki_dir) / "concepts" / "good.md").exists()

    def test_non_json_llm_response_retried_then_raises(self, monkeypatch):
        """call_llm raises RuntimeError after 3 attempts if response is not valid JSON."""
        import src.compiler as compiler_module
        monkeypatch.setattr(compiler_module, "_call_provider", lambda *a, **k: "this is not json")
        monkeypatch.setattr(compiler_module.time, "sleep", lambda _: None)

        with pytest.raises(RuntimeError, match="failed after 3 attempts"):
            compiler_module.call_llm("system", "user", expect_json=True)


# ---------------------------------------------------------------------------
# Graceful degradation
# ---------------------------------------------------------------------------

class TestGracefulDegradation:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path, monkeypatch):
        self.wiki_dir = str(tmp_path / "wiki")
        ensure_wiki_structure(self.wiki_dir)
        self.tmp_path = tmp_path

        import src.agent as agent_module
        self.agent = agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=self.wiki_dir))

    def test_empty_wiki_returns_graceful_response(self):
        """tests.yaml agent.query: empty wiki → no crash, indicates_empty: true."""
        result = self.agent.search_wiki("anything at all")
        assert isinstance(result, str)
        assert len(result) > 0
        assert "empty" in result.lower() or "no pages" in result.lower()

    def test_search_wiki_never_raises_on_garbage_query(self):
        """search_wiki is robust to arbitrary query strings."""
        for query in ["", "!@#$%^&*()", "a" * 1000, "\x00\xff"]:
            result = self.agent.search_wiki(query)  # must not raise
            assert isinstance(result, str)

    def test_validate_wiki_on_empty_wiki_returns_no_issues(self, tmp_path):
        """An empty but structurally correct wiki should pass validation."""
        wiki = tmp_path / "clean_wiki"
        ensure_wiki_structure(str(wiki))
        issues = validate_wiki(str(wiki))
        assert issues == []

    def test_update_nonexistent_page_is_silently_skipped(self, tmp_path, monkeypatch):
        """Compiler silently skips update targets that don't exist on disk."""
        import src.compiler as compiler_module
        from src.utils import Settings

        raw_dir = str(tmp_path / "raw")
        wiki_dir = str(tmp_path / "wiki")
        Path(raw_dir).mkdir()
        ensure_wiki_structure(wiki_dir)
        monkeypatch.setattr(compiler_module, "settings", Settings(
            wiki_dir=wiki_dir, raw_dir=raw_dir, schema_path="./SCHEMA.md",
        ))

        source = Path(raw_dir) / "source.md"
        source.write_text("# Source\n\nContent.", encoding="utf-8")

        response = json.dumps({
            "analysis": "ok", "new_pages": [],
            "updated_pages": [{"filename": "concepts/ghost.md",
                                "action": "append", "content": "extra", "reason": "test"}],
            "qa_pairs": [], "index_entries": [],
        })
        with patch.object(compiler_module, "call_llm", return_value=response):
            result = compiler_module.ingest(str(source))  # must not raise

        assert result["pages_updated"] == []


# ---------------------------------------------------------------------------
# Agent loop guard
# ---------------------------------------------------------------------------

class TestAgentLoopGuard:
    def test_tool_loop_respects_max_iterations(self, tmp_path, monkeypatch):
        """tests.yaml agent.query: iterations_lte: 5."""
        wiki = tmp_path / "wiki"
        ensure_wiki_structure(str(wiki))

        import src.agent as agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki)))

        always_tool = {
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "search_wiki", "arguments": {"query": "test"}}}],
            }
        }
        final = {"message": {"role": "assistant", "content": "Final answer."}}

        responses = [always_tool] * agent_module.MAX_TOOL_ITERATIONS + [final]
        call_count = 0

        def fake_chat(messages, **kwargs):
            nonlocal call_count
            call_count += 1
            return responses[min(call_count - 1, len(responses) - 1)]

        with patch.object(agent_module, "_call_chat_api", side_effect=fake_chat):
            answer, sources = agent_module._tool_loop("question")

        assert call_count <= agent_module.MAX_TOOL_ITERATIONS + 1
        assert len(answer) > 0
