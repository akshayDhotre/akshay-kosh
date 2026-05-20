"""
Integration tests for src/compiler.py — ingest workflow with mocked LLM.
"""

import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from src.utils import (
    PageFrontmatter, WikiPage, PageType, IndexEntry,
    ensure_wiki_structure, parse_index, read_file,
    get_ingested_hashes, atomic_write,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_llm_response(wiki_dir: str, source_file: str) -> str:
    """Build a realistic LLM JSON response for a single source file."""
    return json.dumps({
        "analysis": "Source covers self-attention and multi-head attention mechanisms.",
        "new_pages": [
            {
                "filename": "concepts/transformer-attention.md",
                "frontmatter": {
                    "title": "Transformer Self-Attention",
                    "type": "concept",
                    "tags": ["transformers", "attention"],
                    "sources": [{"filename": source_file, "hash": "test1234"}],
                    "related": [],
                    "confidence": "high",
                    "created": "2026-04-05",
                    "updated": "2026-04-05",
                    "summary": "Mechanism by which transformers relate all positions simultaneously",
                },
                "body": "## TLDR\n\nSelf-attention allows every token to attend to every other token.\n\n## Details\n\nFull explanation here.",
            }
        ],
        "updated_pages": [],
        "qa_pairs": [
            {
                "filename": "qa/transformer-attention-qa.md",
                "frontmatter": {
                    "title": "Q&A: Transformer Attention",
                    "type": "qa",
                    "tags": ["transformers"],
                    "sources": [{"filename": source_file, "hash": "test1234"}],
                    "related": ["[[transformer-attention]]"],
                    "confidence": "high",
                    "created": "2026-04-05",
                    "updated": "2026-04-05",
                    "summary": "Q&A pairs for Transformer Attention (2 questions)",
                },
                "body": "## Q: What is self-attention?\n\nAnswer one.\n\n## Q: Why does it scale?\n\nAnswer two.",
            }
        ],
        "index_entries": [
            {"name": "transformer-attention", "summary": "Self-attention mechanism in Transformers", "page_type": "concept"},
            {"name": "transformer-attention-qa", "summary": "Q&A: Transformer Attention", "page_type": "qa"},
        ],
    })


# ---------------------------------------------------------------------------
# Ingest workflow
# ---------------------------------------------------------------------------

class TestIngestWorkflow:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path, monkeypatch):
        self.wiki_dir = str(tmp_path / "wiki")
        self.raw_dir = str(tmp_path / "raw")
        Path(self.raw_dir).mkdir()
        ensure_wiki_structure(self.wiki_dir)

        # Patch settings to use tmp directories
        monkeypatch.setenv("WIKI_DIR", self.wiki_dir)
        monkeypatch.setenv("RAW_DIR", self.raw_dir)
        monkeypatch.setenv("SCHEMA_PATH", "./SCHEMA.md")

        # Re-import settings after env patch so the module picks up the new dirs
        import importlib
        import src.compiler as compiler_module
        self.compiler = compiler_module

        # Override module-level settings object in compiler
        from src.utils import Settings
        patched_settings = Settings(
            wiki_dir=self.wiki_dir,
            raw_dir=self.raw_dir,
            schema_path="./SCHEMA.md",
        )
        monkeypatch.setattr(compiler_module, "settings", patched_settings)

    def _write_raw(self, name: str = "article.md", content: str = "# Article\n\nContent.") -> str:
        path = Path(self.raw_dir) / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_ingest_creates_pages(self):
        source = self._write_raw()
        llm_response = _make_llm_response(self.wiki_dir, source)

        with patch.object(self.compiler, "call_llm", return_value=llm_response):
            result = self.compiler.ingest(source)

        assert not result["skipped"]
        assert len(result["pages_created"]) == 2  # concept + qa

    def test_ingest_writes_concept_file(self):
        source = self._write_raw()
        llm_response = _make_llm_response(self.wiki_dir, source)

        with patch.object(self.compiler, "call_llm", return_value=llm_response):
            self.compiler.ingest(source)

        page_path = Path(self.wiki_dir) / "concepts" / "transformer-attention.md"
        assert page_path.exists()

        # Validate it parses correctly
        page = WikiPage.from_markdown(page_path.read_text(encoding="utf-8"))
        assert page.frontmatter.title == "Transformer Self-Attention"
        assert page.frontmatter.type == PageType.CONCEPT

    def test_ingest_updates_index(self):
        source = self._write_raw()
        llm_response = _make_llm_response(self.wiki_dir, source)

        with patch.object(self.compiler, "call_llm", return_value=llm_response):
            self.compiler.ingest(source)

        sections = parse_index(self.wiki_dir)
        concept_names = [e.name for e in sections["concepts"]]
        assert "transformer-attention" in concept_names

    def test_ingest_appends_log(self):
        source = self._write_raw()
        llm_response = _make_llm_response(self.wiki_dir, source)

        with patch.object(self.compiler, "call_llm", return_value=llm_response):
            self.compiler.ingest(source)

        log = read_file(str(Path(self.wiki_dir) / "log.md"))
        assert "ingest" in log
        assert "article.md" in log

    def test_ingest_skips_already_processed(self):
        source = self._write_raw()
        llm_response = _make_llm_response(self.wiki_dir, source)

        call_count = 0
        def fake_call_llm(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return llm_response

        with patch.object(self.compiler, "call_llm", side_effect=fake_call_llm):
            self.compiler.ingest(source)
            result = self.compiler.ingest(source)  # second call

        assert result["skipped"]
        assert call_count == 1  # LLM called only once

    def test_ingest_skips_empty_file(self):
        source = self._write_raw(content="   ")
        with patch.object(self.compiler, "call_llm") as mock_llm:
            result = self.compiler.ingest(source)
        mock_llm.assert_not_called()
        assert result["skipped"]

    def test_invalid_llm_page_rejected(self):
        """Pages with bad frontmatter from LLM should be skipped, not crash."""
        source = self._write_raw()
        bad_response = json.dumps({
            "analysis": "ok",
            "new_pages": [
                {
                    "filename": "concepts/bad-page.md",
                    "frontmatter": {
                        "title": "",         # invalid: empty title
                        "type": "concept",
                    },
                    "body": "body text",
                }
            ],
            "updated_pages": [],
            "qa_pairs": [],
            "index_entries": [],
        })

        with patch.object(self.compiler, "call_llm", return_value=bad_response):
            result = self.compiler.ingest(source)

        assert len(result["pages_created"]) == 0
        bad_path = Path(self.wiki_dir) / "concepts" / "bad-page.md"
        assert not bad_path.exists()

    def test_file_not_found_raises(self):
        with pytest.raises(FileNotFoundError):
            self.compiler.ingest("/nonexistent/path/file.md")


class TestUpdateWorkflow:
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
            wiki_dir=self.wiki_dir, raw_dir=self.raw_dir,
        ))

    def _write_existing_page(self):
        """Write a page that will be the target of an update."""
        fm = PageFrontmatter(
            title="Existing Concept",
            type=PageType.CONCEPT,
            summary="An existing concept page",
        )
        page = WikiPage(frontmatter=fm, body="## TLDR\n\nOriginal content.")
        path = Path(self.wiki_dir) / "concepts" / "existing-concept.md"
        atomic_write(str(path), page.to_markdown())
        return str(path)

    def test_append_update_adds_content(self):
        self._write_existing_page()
        source = Path(self.raw_dir) / "new.md"
        source.write_text("# New Source\n\nContent.")

        update_response = json.dumps({
            "analysis": "Adds to existing concept.",
            "new_pages": [],
            "updated_pages": [
                {
                    "filename": "concepts/existing-concept.md",
                    "action": "append",
                    "content": "## New Section\n\nAdded by update.",
                    "reason": "New information from second source",
                }
            ],
            "qa_pairs": [],
            "index_entries": [],
        })

        with patch.object(self.compiler, "call_llm", return_value=update_response):
            result = self.compiler.ingest(str(source))

        assert "concepts/existing-concept.md" in result["pages_updated"]
        page_path = Path(self.wiki_dir) / "concepts" / "existing-concept.md"
        content = page_path.read_text()
        assert "Original content" in content
        assert "Added by update" in content

    def test_update_nonexistent_page_skipped(self):
        source = Path(self.raw_dir) / "new.md"
        source.write_text("# Source\n\nContent.")

        response = json.dumps({
            "analysis": "ok",
            "new_pages": [],
            "updated_pages": [
                {
                    "filename": "concepts/nonexistent-page.md",
                    "action": "append",
                    "content": "Some content",
                    "reason": "test",
                }
            ],
            "qa_pairs": [],
            "index_entries": [],
        })

        with patch.object(self.compiler, "call_llm", return_value=response):
            result = self.compiler.ingest(str(source))

        assert result["pages_updated"] == []


# ---------------------------------------------------------------------------
# LLM retry logic
# ---------------------------------------------------------------------------

class TestCompileWorkflow:
    """Tests for compile_all() — batch processing of unprocessed files."""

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
            wiki_dir=self.wiki_dir, raw_dir=self.raw_dir, schema_path="./SCHEMA.md",
        ))

    def _write_raw(self, name: str, content: str = "# Article\n\nContent.") -> str:
        p = Path(self.raw_dir) / name
        p.write_text(content, encoding="utf-8")
        return str(p)

    def test_compile_processes_only_unprocessed(self):
        """compile_all skips files whose hash is already in log.md."""
        from src.utils import file_hash, append_log, LogEntry

        # Write 3 files; mark 1 as already ingested
        f1 = self._write_raw("file1.md")
        f2 = self._write_raw("file2.md", "# F2\n\nContent.")
        f3 = self._write_raw("file3.md", "# F3\n\nContent.")
        h1 = file_hash(f1)
        append_log(self.wiki_dir, LogEntry(operation="ingest", subject="file1.md", file_hash=h1))

        llm_response = _make_llm_response(self.wiki_dir, "any.md")
        call_count = 0

        def fake_llm(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return llm_response

        with patch.object(self.compiler, "call_llm", side_effect=fake_llm):
            result = self.compiler.compile_all()

        # 2 files processed (file2, file3); file1 skipped
        assert result["processed"] == 2
        assert call_count == 2

    def test_compile_on_empty_raw_dir_is_noop(self):
        result = self.compiler.compile_all()
        assert result["processed"] == 0


class TestLintWorkflow:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path, monkeypatch):
        self.wiki_dir = str(tmp_path / "wiki")
        ensure_wiki_structure(self.wiki_dir)

        import src.compiler as compiler_module
        self.compiler = compiler_module
        from src.utils import Settings
        monkeypatch.setattr(compiler_module, "settings", Settings(
            wiki_dir=self.wiki_dir, schema_path="./SCHEMA.md",
        ))

    def test_lint_runs_deterministic_checks_first(self):
        """validate_wiki() must be called before any LLM call."""
        call_order = []

        with patch("src.compiler.validate_wiki", side_effect=lambda *a: (call_order.append("deterministic") or [])):
            with patch.object(self.compiler, "call_llm", side_effect=lambda *a, **k: (call_order.append("llm") or '{"issues":[],"health_score":100,"summary":"ok"}')):
                self.compiler.lint()

        assert call_order[0] == "deterministic"

    def test_lint_appends_log_entry(self):
        from src.utils import read_file
        lint_response = '{"issues":[],"health_score":100,"summary":"all good"}'

        with patch.object(self.compiler, "call_llm", return_value=lint_response):
            self.compiler.lint()

        log = read_file(str(Path(self.wiki_dir) / "log.md"))
        assert "lint" in log

    def test_lint_returns_structural_issues(self):
        from src.utils import atomic_write, add_to_index, IndexEntry, PageType
        # Create a page that isn't in the index (orphan)
        atomic_write(
            str(Path(self.wiki_dir) / "concepts" / "orphan.md"),
            "---\ntitle: Orphan\ntype: concept\n---\nBody."
        )
        lint_response = '{"issues":[],"health_score":90,"summary":"ok"}'

        with patch.object(self.compiler, "call_llm", return_value=lint_response):
            result = self.compiler.lint()

        assert any("ORPHAN" in i for i in result["structural_issues"])


class TestLLMRetry:
    def test_call_llm_retries_on_failure(self, monkeypatch):
        """call_llm retries up to 3 times before raising."""
        import src.compiler as compiler_module

        call_count = 0
        def always_fail(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            raise RuntimeError("API error")

        monkeypatch.setattr(compiler_module, "_call_provider", always_fail)
        monkeypatch.setattr(compiler_module.time, "sleep", lambda _: None)  # skip sleep

        with pytest.raises(RuntimeError, match="failed after 3 attempts"):
            compiler_module.call_llm("system", "user")

        assert call_count == 3

    def test_call_llm_succeeds_on_second_attempt(self, monkeypatch):
        """call_llm returns successfully if a retry succeeds."""
        import src.compiler as compiler_module

        call_count = 0
        def fail_then_succeed(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("First attempt fails")
            return '{"ok": true}'

        monkeypatch.setattr(compiler_module, "_call_provider", fail_then_succeed)
        monkeypatch.setattr(compiler_module.time, "sleep", lambda _: None)

        result = compiler_module.call_llm("system", "user", expect_json=True)
        assert result == '{"ok": true}'
        assert call_count == 2

    def test_call_llm_strips_markdown_fences(self, monkeypatch):
        """call_llm strips ```json ... ``` fences before validating JSON."""
        import src.compiler as compiler_module

        fenced = '```json\n{"key": "value"}\n```'
        monkeypatch.setattr(compiler_module, "_call_provider", lambda *a, **k: fenced)
        monkeypatch.setattr(compiler_module.time, "sleep", lambda _: None)

        result = compiler_module.call_llm("system", "user", expect_json=True)
        assert '"key"' in result


class TestProviderDispatch:
    """_call_provider routes to the right SDK based on COMPILER_PROVIDER."""

    def test_unknown_provider_raises(self, monkeypatch):
        import src.compiler as compiler_module
        from src.utils import Settings

        monkeypatch.setattr(
            compiler_module, "settings",
            Settings(compiler_provider="nope", openai_api_key="x"),
        )
        with pytest.raises(ValueError, match="Unknown COMPILER_PROVIDER"):
            compiler_module._call_provider("sys", "usr")

    def test_openai_missing_key_raises(self, monkeypatch):
        import src.compiler as compiler_module
        from src.utils import Settings

        monkeypatch.setattr(
            compiler_module, "settings",
            Settings(compiler_provider="openai", openai_api_key=""),
        )
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
            compiler_module._call_provider("sys", "usr")

    def test_anthropic_missing_key_raises(self, monkeypatch):
        import src.compiler as compiler_module
        from src.utils import Settings

        monkeypatch.setattr(
            compiler_module, "settings",
            Settings(compiler_provider="anthropic", anthropic_api_key=""),
        )
        with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
            compiler_module._call_provider("sys", "usr")

    def test_gemini_missing_key_raises(self, monkeypatch):
        import src.compiler as compiler_module
        from src.utils import Settings

        monkeypatch.setattr(
            compiler_module, "settings",
            Settings(compiler_provider="gemini", google_api_key=""),
        )
        with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
            compiler_module._call_provider("sys", "usr")

    def test_gemini_provider_alias_google_also_works(self, monkeypatch):
        import src.compiler as compiler_module
        from src.utils import Settings

        monkeypatch.setattr(
            compiler_module, "settings",
            Settings(compiler_provider="google", google_api_key=""),
        )
        with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
            compiler_module._call_provider("sys", "usr")
