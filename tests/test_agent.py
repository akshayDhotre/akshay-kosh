"""
Unit tests for src/agent.py — query flow with mocked Ollama.
"""

import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from src.utils import (
    PageFrontmatter, WikiPage, PageType, IndexEntry,
    atomic_write, ensure_wiki_structure, add_to_index,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def wiki_with_pages(tmp_path):
    """A wiki with 3 seeded pages and a populated index."""
    wiki = tmp_path / "wiki"
    ensure_wiki_structure(str(wiki))

    pages = [
        ("concepts", "transformer-attention",
         "## TLDR\n\nSelf-attention lets tokens attend to all others.\n\n## Details\n\nQ·Kᵀ scaled dot product."),
        ("comparisons", "rag-vs-finetuning",
         "## TLDR\n\nRAG for updatable facts; fine-tuning for behavior.\n\n## When to Use\n\nDetails here."),
        ("concepts", "prompt-engineering",
         "## TLDR\n\nDesigning inputs to reliably elicit desired outputs."),
    ]

    for section, name, body in pages:
        fm = PageFrontmatter(
            title=name.replace("-", " ").title(),
            type="concept" if section == "concepts" else "comparison",
            summary=f"Summary of {name}",
        )
        page = WikiPage(frontmatter=fm, body=body)
        dest = wiki / section / f"{name}.md"
        atomic_write(str(dest), page.to_markdown())

    add_to_index(str(wiki), [
        IndexEntry(name="transformer-attention", summary="Self-attention mechanism", page_type=PageType.CONCEPT),
        IndexEntry(name="rag-vs-finetuning", summary="RAG vs fine-tuning tradeoffs", page_type=PageType.COMPARISON),
        IndexEntry(name="prompt-engineering", summary="Prompting techniques", page_type=PageType.CONCEPT),
    ])

    return wiki


def _ollama_response(content: str, tool_calls: list | None = None) -> dict:
    """Build a mock Ollama API response."""
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {"message": msg}


# ---------------------------------------------------------------------------
# search_wiki utility
# ---------------------------------------------------------------------------

class TestSearchWiki:
    @pytest.fixture(autouse=True)
    def patch_settings(self, tmp_path, monkeypatch, wiki_with_pages):
        import src.agent as agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki_with_pages)))
        self.agent = agent_module

    def test_returns_relevant_pages(self):
        result = self.agent.search_wiki("transformer attention")
        assert "transformer-attention" in result

    def test_returns_message_for_empty_wiki(self, tmp_path, monkeypatch):
        import src.agent as agent_module
        from src.utils import Settings
        empty_wiki = tmp_path / "empty_wiki"
        ensure_wiki_structure(str(empty_wiki))
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(empty_wiki)))
        result = agent_module.search_wiki("anything")
        assert "empty" in result.lower()

    def test_limits_to_5_results(self):
        # search_wiki should return at most 5 pages regardless of wiki size
        result = self.agent.search_wiki("concept")
        page_headers = [l for l in result.split("\n") if l.startswith("### Wiki Page:")]
        assert len(page_headers) <= 5


# ---------------------------------------------------------------------------
# Two-step query strategy
# ---------------------------------------------------------------------------

class TestTwoStep:
    @pytest.fixture(autouse=True)
    def patch_settings(self, monkeypatch, wiki_with_pages):
        import src.agent as agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki_with_pages)))
        self.agent = agent_module
        self.wiki_path = wiki_with_pages

    def test_two_step_returns_answer_and_sources(self):
        step1_response = _ollama_response('{"pages": ["transformer-attention"]}')
        step2_response = _ollama_response("Self-attention computes Q·Kᵀ/√d_k dot products.")

        with patch.object(self.agent, "_call_chat_api", side_effect=[step1_response, step2_response]):
            answer, sources = self.agent._two_step("How does self-attention work?")

        assert "attention" in answer.lower() or len(answer) > 0
        assert "transformer-attention" in sources

    def test_two_step_falls_back_to_keyword_search_on_bad_json(self):
        step1_response = _ollama_response("transformer-attention is relevant")  # not JSON
        step2_response = _ollama_response("The answer is: self-attention computes scores.")

        with patch.object(self.agent, "_call_chat_api", side_effect=[step1_response, step2_response]):
            answer, sources = self.agent._two_step("What is self-attention?")

        assert len(answer) > 0  # got an answer despite bad JSON from step 1

    def test_two_step_limits_pages_to_5(self):
        many_pages = list(self.agent.find_all_wiki_pages(str(self.wiki_path)).keys()) * 3
        step1_response = _ollama_response(json.dumps({"pages": many_pages}))
        step2_response = _ollama_response("Answer here.")

        with patch.object(self.agent, "_call_chat_api", side_effect=[step1_response, step2_response]):
            answer, sources = self.agent._two_step("question")

        # sources capped at 5
        assert len(sources) <= 5


# ---------------------------------------------------------------------------
# Tool-calling agent loop
# ---------------------------------------------------------------------------

class TestToolLoop:
    @pytest.fixture(autouse=True)
    def patch_settings(self, monkeypatch, wiki_with_pages):
        import src.agent as agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki_with_pages)))
        self.agent = agent_module

    def test_tool_loop_calls_search_and_gets_answer(self):
        # First call: model invokes search_wiki tool
        tool_call_response = _ollama_response("", tool_calls=[{
            "function": {
                "name": "search_wiki",
                "arguments": {"query": "self-attention"},
            }
        }])
        # Second call: model synthesizes the answer
        final_response = _ollama_response("Self-attention is computed via Q·Kᵀ/√d_k.")

        with patch.object(self.agent, "_call_chat_api", side_effect=[tool_call_response, final_response]):
            answer, sources = self.agent._tool_loop("How does self-attention work?")

        assert len(answer) > 0
        assert "transformer-attention" in sources

    def test_tool_loop_enforces_max_iterations(self):
        """If the model never produces a final text response, we bail out at MAX_TOOL_ITERATIONS."""
        import src.agent as agent_module

        always_tools = _ollama_response("", tool_calls=[{
            "function": {"name": "search_wiki", "arguments": {"query": "test"}}
        }])
        final = _ollama_response("Final answer after forced stop.")

        responses = [always_tools] * agent_module.MAX_TOOL_ITERATIONS + [final]

        with patch.object(agent_module, "_call_chat_api", side_effect=responses):
            answer, sources = agent_module._tool_loop("question")

        assert len(answer) > 0


# ---------------------------------------------------------------------------
# Top-level ask() function
# ---------------------------------------------------------------------------

class TestAsk:
    @pytest.fixture(autouse=True)
    def patch_settings(self, monkeypatch, wiki_with_pages):
        import src.agent as agent_module
        from src.utils import Settings
        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki_with_pages)))
        self.agent = agent_module
        self.wiki_path = wiki_with_pages

    def test_ask_returns_expected_shape(self):
        with patch.object(self.agent, "_check_model_supports_tools", return_value=False):
            with patch.object(self.agent, "_two_step", return_value=("An answer.", ["transformer-attention"])):
                result = self.agent.ask("How does attention work?")

        assert "answer" in result
        assert "sources" in result
        assert "saved_as" in result
        assert result["saved_as"] is None

    def test_ask_save_writes_answer_page(self):
        with patch.object(self.agent, "_check_model_supports_tools", return_value=False):
            with patch.object(self.agent, "_two_step", return_value=("Great answer.", ["transformer-attention"])):
                result = self.agent.ask("What is attention?", save=True)

        assert result["saved_as"] is not None
        saved_path = self.wiki_path / "answers" / f"{result['saved_as']}.md"
        assert saved_path.exists()

        page = WikiPage.from_markdown(saved_path.read_text())
        assert page.frontmatter.type == PageType.ANSWER
        assert "Great answer." in page.body

    def test_ask_raises_on_ollama_connection_error(self):
        with patch.object(self.agent, "_check_model_supports_tools", return_value=False):
            with patch.object(self.agent, "_call_chat_api", side_effect=RuntimeError("Cannot connect")):
                with pytest.raises(RuntimeError, match="Cannot connect"):
                    self.agent.ask("question")

    def test_ask_uses_tools_when_supported(self):
        final_response = _ollama_response("Answer via tool calling.")

        with patch.object(self.agent, "_check_model_supports_tools", return_value=True):
            with patch.object(self.agent, "_call_chat_api", return_value=final_response):
                result = self.agent.ask("question")

        assert result["answer"] == "Answer via tool calling."

    def test_ask_falls_back_to_two_step_when_tools_not_supported(self):
        with patch.object(self.agent, "_check_model_supports_tools", return_value=False):
            with patch.object(self.agent, "_two_step", return_value=("Two-step answer.", [])) as mock_ts:
                result = self.agent.ask("question")

        mock_ts.assert_called_once()
        assert result["answer"] == "Two-step answer."


# ---------------------------------------------------------------------------
# OpenAI-compat normalization (llama-server /v1/chat/completions)
# ---------------------------------------------------------------------------

class TestOpenAiCompatHelpers:
    def test_normalize_chat_completion_maps_choice_to_message_shape(self):
        from src.agent import _normalize_openai_choice_to_chat_message

        payload = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "Hello there!",
                    },
                }
            ]
        }
        out = _normalize_openai_choice_to_chat_message(payload)
        assert out["message"]["role"] == "assistant"
        assert out["message"]["content"] == "Hello there!"
        assert out["message"]["tool_calls"] == []

    def test_normalize_parses_stringified_tool_arguments(self):
        from src.agent import _normalize_openai_choice_to_chat_message

        payload = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "search_wiki",
                                    "arguments": '{"query": "transformer"}',
                                },
                            }
                        ],
                    }
                }
            ]
        }
        out = _normalize_openai_choice_to_chat_message(payload)
        tc = out["message"]["tool_calls"][0]
        assert tc["id"] == "call_1"
        assert tc["function"]["arguments"] == {"query": "transformer"}

    def test_coerce_dict_tool_arguments_to_json_strings_for_api(self):
        from src.agent import _coerce_messages_for_openai_api

        msgs = [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {
                            "name": "search_wiki",
                            "arguments": {"query": "wiki"},
                        },
                    }
                ],
            }
        ]
        coerced = _coerce_messages_for_openai_api(msgs)
        assert coerced[0]["tool_calls"][0]["function"]["arguments"] == '{"query": "wiki"}'

    def test_tool_loop_passes_tool_call_id_to_follow_up_when_present(self, monkeypatch, wiki_with_pages):
        import src.agent as agent_module
        from src.utils import Settings

        monkeypatch.setattr(agent_module, "settings", Settings(wiki_dir=str(wiki_with_pages)))

        tool_call_response = _ollama_response("", tool_calls=[{
            "id": "call_xyz",
            "function": {"name": "search_wiki", "arguments": {"query": "transformer"}},
        }])
        final_response = _ollama_response("Done.")

        calls: list = []

        def capture(messages: list, tools=None):
            calls.append(messages)
            if len(calls) == 1:
                return tool_call_response
            return final_response

        with patch.object(agent_module, "_call_chat_api", side_effect=capture):
            answer, sources = agent_module._tool_loop("How does transformer attention work?")

        assert answer == "Done."
        assert len(calls) >= 2
        second_turn_msgs = calls[1]
        tool_msgs = [m for m in second_turn_msgs if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assert tool_msgs[0].get("tool_call_id") == "call_xyz"
        assert len(sources) >= 1
