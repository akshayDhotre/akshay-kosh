"""
Akshay Kosh agent: answers questions using a local LLM (Ollama or OpenAI-compatible, e.g. llama-server) + wiki.

CLI:
    python -m src.agent ask "Your question here"
    python -m src.agent ask "Your question here" --save
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from .utils import (
    Settings,
    WikiPage,
    LogEntry,
    IndexEntry,
    PageFrontmatter,
    PageType,
    atomic_write,
    read_file,
    add_to_index,
    append_log,
    ensure_wiki_structure,
    parse_index,
    find_all_wiki_pages,
)

console = Console()
settings = Settings()

MAX_TOOL_ITERATIONS = 5
LOCAL_LLM_TIMEOUT = 120  # seconds


def _normalize_openai_choice_to_chat_message(payload: dict) -> dict[str, Any]:
    """Turn OpenAI /v1/chat/completions JSON into Ollama-like {"message": {...}}."""

    choices = payload.get("choices") or []
    if not choices:
        return {"message": {"role": "assistant", "content": "", "tool_calls": []}}

    raw = (choices[0].get("message") or {})

    normalized_tools: list[dict[str, Any]] = []
    for tc in raw.get("tool_calls") or []:
        fn = tc.get("function") or {}
        name = fn.get("name") or ""
        args = fn.get("arguments")
        parsed: dict[str, Any]
        if isinstance(args, str):
            try:
                parsed = json.loads(args) if (args and args.strip()) else {}
            except json.JSONDecodeError:
                parsed = {}
        elif isinstance(args, dict):
            parsed = args
        else:
            parsed = {}

        normalized_tools.append({
            "id": tc.get("id", ""),
            "function": {"name": name, "arguments": parsed},
        })

    msg: dict[str, Any] = {
        "role": "assistant",
        "content": raw.get("content") or "",
        "tool_calls": normalized_tools,
    }
    return {"message": msg}


# ---------------------------------------------------------------------------
# Local LLM HTTP clients (Ollama-native vs OpenAI-compatible)
# ---------------------------------------------------------------------------

def _call_ollama(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """POST Ollama /api/chat — returns upstream JSON."""

    payload: dict[str, Any] = {
        "model": settings.local_llm_model,
        "messages": messages,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools

    base = settings.local_llm_base_url.rstrip("/")
    try:
        resp = httpx.post(
            f"{base}/api/chat",
            json=payload,
            timeout=LOCAL_LLM_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()

    except httpx.ConnectError:
        raise RuntimeError(
            f"Cannot connect to Ollama at {settings.local_llm_base_url}.\n"
            "Is Ollama running? Start it with: ollama serve\n"
            f"Then pull the model: ollama pull {settings.local_llm_model}"
        )
    except httpx.TimeoutException:
        raise RuntimeError(
            f"Ollama request timed out after {LOCAL_LLM_TIMEOUT}s. "
            "The model may be loading — try again in a moment."
        )
    except httpx.HTTPStatusError as e:
        raise RuntimeError(
            f"Ollama API error {e.response.status_code}: {e.response.text[:200]}"
        )


def _coerce_messages_for_openai_api(messages: list[dict]) -> list[dict]:
    """OpenAI-format chat expects assistant tool_calls function.arguments as JSON strings."""

    out: list[dict[str, Any]] = []
    for m in messages:
        m_copy: dict[str, Any] = dict(m)
        if m_copy.get("role") != "assistant" or not m_copy.get("tool_calls"):
            out.append(m_copy)
            continue
        fixed_tc: list[dict[str, Any]] = []
        for tc in m_copy["tool_calls"]:
            tc_copy = dict(tc)
            fn = dict(tc_copy.get("function") or {})
            args = fn.get("arguments")
            if isinstance(args, dict):
                fn["arguments"] = json.dumps(args)
            tc_copy["function"] = fn
            fixed_tc.append(tc_copy)
        m_copy["tool_calls"] = fixed_tc
        out.append(m_copy)
    return out


def _call_openai_chat_completions(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """POST OpenAI-compatible /v1/chat/completions — returns Ollama-shaped {"message": ...}."""

    payload: dict[str, Any] = {
        "model": settings.local_llm_model,
        "messages": _coerce_messages_for_openai_api(messages),
        "stream": False,
    }
    if tools:
        payload["tools"] = tools

    base = settings.local_llm_base_url.rstrip("/")
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.local_llm_api_key:
        headers["Authorization"] = f"Bearer {settings.local_llm_api_key}"

    try:
        resp = httpx.post(
            f"{base}/v1/chat/completions",
            json=payload,
            headers=headers,
            timeout=LOCAL_LLM_TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
        return _normalize_openai_choice_to_chat_message(body)

    except httpx.ConnectError:
        raise RuntimeError(
            f"Cannot connect to local OpenAI-compat server at {settings.local_llm_base_url}.\n"
            "Is llama-server (or equivalent) running? Example:\n"
            "  llama-server -hf your-org/model-GGUF --port 8080"
        )
    except httpx.TimeoutException:
        raise RuntimeError(
            f"Local LLM request timed out after {LOCAL_LLM_TIMEOUT}s. "
            "The model may be loading — try again in a moment."
        )
    except httpx.HTTPStatusError as e:
        raise RuntimeError(
            f"OpenAI-compat API error {e.response.status_code}: {e.response.text[:200]}"
        )


def _call_chat_api(messages: list[dict], tools: list[dict] | None = None) -> dict:
    """Dispatch to Ollama or OpenAI-compat chat; unified Ollama-shaped return."""

    if settings.local_llm_api == "openai":
        return _call_openai_chat_completions(messages, tools)
    return _call_ollama(messages, tools)


def _check_model_supports_tools() -> bool:
    """Infer whether tool-calling is available for this server + model."""

    if settings.local_llm_api == "openai":
        return settings.local_llm_supports_tools

    try:
        base = settings.local_llm_base_url.rstrip("/")
        resp = httpx.get(
            f"{base}/api/show",
            params={"name": settings.local_llm_model},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            capabilities = data.get("details", {}).get("capabilities", [])
            return "tools" in capabilities
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Wiki search tool (used both in tool-calling and two-step modes)
# ---------------------------------------------------------------------------

SEARCH_WIKI_TOOL = {
    "type": "function",
    "function": {
        "name": "search_wiki",
        "description": (
            "Search the personal knowledge wiki for pages relevant to a topic. "
            "Returns the full content of the most relevant pages."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search terms to find relevant wiki pages",
                }
            },
            "required": ["query"],
        },
    },
}


def search_wiki(query: str) -> str:
    """Find wiki pages relevant to a query using keyword matching.

    Scores pages by overlap of query words against page names, index summaries,
    and body previews. Returns concatenated content of up to 5 best matches.
    """
    query_words = set(query.lower().split())
    pages = find_all_wiki_pages(settings.wiki_dir)

    if not pages:
        return "The wiki is empty. No pages have been compiled yet."

    # Build a summary lookup from the index
    index_sections = parse_index(settings.wiki_dir)
    summaries: dict[str, str] = {}
    for entries in index_sections.values():
        for e in entries:
            summaries[e.name] = e.summary.lower()

    scored: list[tuple[float, str, str]] = []
    for name, filepath in pages.items():
        name_words = set(name.replace("-", " ").split())
        summary_words = set(summaries.get(name, "").split())
        combined = name_words | summary_words

        # Bonus for query words appearing in the body preview
        content = read_file(filepath)
        body_words = set(content[:400].lower().split())

        score = (
            len(query_words & combined) * 2.0
            + len(query_words & body_words) * 0.5
        )
        scored.append((score, name, filepath))

    # Sort descending by score, take top 5
    scored.sort(key=lambda x: -x[0])
    top = [item for item in scored if item[0] > 0][:5]

    # If nothing scored, fall back to the first 3 pages
    if not top:
        top = scored[:3]

    results = []
    for _, name, filepath in top:
        content = read_file(filepath)
        results.append(f"### Wiki Page: {name}\n\n{content}")

    return "\n\n---\n\n".join(results)


# ---------------------------------------------------------------------------
# Agent query strategies
# ---------------------------------------------------------------------------

def _tool_loop(question: str) -> tuple[str, list[str]]:
    """Tool-calling agent loop for Ollama models that support tool use.

    Runs up to MAX_TOOL_ITERATIONS. Returns (answer, list_of_source_page_names).
    """
    messages: list[dict] = [
        {
            "role": "system",
            "content": (
                "You are a knowledgeable assistant for the user's personal kosh. "
                "Use the search_wiki tool to find relevant information before answering. "
                "Always search before answering. Cite the wiki pages you reference."
            ),
        },
        {"role": "user", "content": question},
    ]
    sources: list[str] = []

    for iteration in range(MAX_TOOL_ITERATIONS):
        response = _call_chat_api(messages, tools=[SEARCH_WIKI_TOOL])
        msg = response.get("message", {})
        tool_calls = msg.get("tool_calls", [])

        if not tool_calls:
            # No tool calls — this is the final synthesized answer
            return msg.get("content", ""), sources

        # Execute tool calls and feed results back into the conversation
        messages.append({
            "role": "assistant",
            "content": msg.get("content", ""),
            "tool_calls": tool_calls,
        })

        for tc in tool_calls:
            fn = tc.get("function", {})
            if fn.get("name") == "search_wiki":
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                query = args.get("query", question)
                wiki_result = search_wiki(query)

                # Track which pages were surfaced
                for line in wiki_result.split("\n"):
                    if line.startswith("### Wiki Page: "):
                        page_name = line.replace("### Wiki Page: ", "").strip()
                        if page_name not in sources:
                            sources.append(page_name)

                tool_followup: dict[str, Any] = {"role": "tool", "content": wiki_result}
                tid = tc.get("id")
                if tid:
                    tool_followup["tool_call_id"] = tid
                messages.append(tool_followup)

    # Reached max iterations — ask the model to give a final answer now
    console.print(
        f"[yellow]  Max iterations ({MAX_TOOL_ITERATIONS}) reached, "
        "requesting final answer...[/yellow]"
    )
    messages.append({
        "role": "user",
        "content": "Please synthesize a final answer based on what you've found.",
    })
    final = _call_chat_api(messages)
    return final.get("message", {}).get("content", ""), sources


def _two_step(question: str) -> tuple[str, list[str]]:
    """Two-step strategy for models without tool support.

    Step 1: Ask the model which wiki pages are relevant (by name).
    Step 2: Load those pages and ask the model to synthesize an answer.

    Returns (answer, list_of_source_page_names).
    """
    index_content = read_file(f"{settings.wiki_dir}/index.md")
    all_pages = find_all_wiki_pages(settings.wiki_dir)

    # Step 1: Identify relevant pages
    step1 = [
        {
            "role": "system",
            "content": (
                "You are a knowledge routing assistant. Given a question and a wiki index, "
                "identify which wiki pages are most relevant to answer the question. "
                'Respond with valid JSON only: {"pages": ["page-name-1", "page-name-2"]}'
            ),
        },
        {
            "role": "user",
            "content": f"Question: {question}\n\nWiki Index:\n{index_content}",
        },
    ]

    response = _call_chat_api(step1)
    raw = response.get("message", {}).get("content", "")

    selected_pages: list[str] = []
    try:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = "\n".join(cleaned.split("\n")[1:-1])
        data = json.loads(cleaned)
        selected_pages = data.get("pages", [])
    except (json.JSONDecodeError, KeyError):
        # Fallback: pick pages whose names appear in the model's response
        for name in all_pages:
            if name in raw:
                selected_pages.append(name)

    # Validate: only keep pages that actually exist on disk
    valid_pages = [p for p in selected_pages if p in all_pages]

    # If none resolved, fall back to keyword search
    if not valid_pages:
        fallback = search_wiki(question)
        for line in fallback.split("\n"):
            if line.startswith("### Wiki Page: "):
                name = line.replace("### Wiki Page: ", "").strip()
                if name in all_pages and name not in valid_pages:
                    valid_pages.append(name)

    valid_pages = valid_pages[:5]  # cap to avoid context overflow

    # Step 2: Load pages and synthesize answer
    pages_context = ""
    for page_name in valid_pages:
        filepath = all_pages.get(page_name, "")
        if filepath:
            content = read_file(filepath)
            pages_context += f"\n\n### {page_name}\n\n{content}"

    if not pages_context:
        pages_context = "No relevant wiki pages found."

    step2 = [
        {
            "role": "system",
            "content": (
                "You are a knowledgeable assistant for the user's personal kosh. "
                "Answer the user's question using the provided wiki pages as your primary source. "
                "Be thorough and accurate. Reference the wiki pages you use."
            ),
        },
        {
            "role": "user",
            "content": f"Question: {question}\n\nRelevant Wiki Pages:{pages_context}",
        },
    ]

    response = _call_chat_api(step2)
    answer = response.get("message", {}).get("content", "")
    return answer, valid_pages


# ---------------------------------------------------------------------------
# Main ask function (public API used by server.py and CLI)
# ---------------------------------------------------------------------------

def ask(question: str, save: bool = False) -> dict:
    """Answer a question using the wiki + configured local LLM.

    Returns: {"answer": str, "sources": list[str], "saved_as": str | None}
    """
    ensure_wiki_structure(settings.wiki_dir)

    header = "Akshay Kosh"
    if settings.kosh_owner:
        header = f"{settings.kosh_owner}'s Kosh"
    console.rule(f"[bold teal]{header}[/bold teal]")
    console.print(f"\n[bold cyan]Question:[/bold cyan] {question}")
    console.print("[dim]Querying local model...[/dim]")

    use_tools = _check_model_supports_tools()
    strategy = "tool-calling" if use_tools else "two-step"
    console.print(f"[dim]Strategy: {strategy} ({settings.local_llm_model})[/dim]\n")

    if use_tools:
        answer, sources = _tool_loop(question)
    else:
        answer, sources = _two_step(question)

    if not answer:
        answer = "I couldn't find a relevant answer in the wiki. Try ingesting more sources."

    console.print(
        Panel(Markdown(answer), title="[bold green]Answer[/bold green]", border_style="green")
    )
    if sources:
        console.print(f"[dim]Sources: {', '.join(sources)}[/dim]")

    saved_as: str | None = None
    if save:
        saved_as = _save_answer(question, answer, sources)

    append_log(
        settings.wiki_dir,
        LogEntry(
            operation="query",
            subject=question[:80],
            source=f"local:{settings.local_llm_model}",
            pages_created=[saved_as] if saved_as else [],
            pages_updated=[],
        ),
    )

    return {"answer": answer, "sources": sources, "saved_as": saved_as}


def save_answer(question: str, answer: str, sources: list[str]) -> str | None:
    """Persist an already generated answer without querying the local LLM again."""
    ensure_wiki_structure(settings.wiki_dir)
    saved_as = _save_answer(question, answer, sources)
    append_log(
        settings.wiki_dir,
        LogEntry(
            operation="save_answer",
            subject=question[:80],
            source="web:displayed-answer",
            pages_created=[saved_as] if saved_as else [],
            pages_updated=[],
        ),
    )
    return saved_as


def _save_answer(question: str, answer: str, sources: list[str]) -> str | None:
    """Persist a query answer as a new page in wiki/answers/."""
    # Build a URL-safe slug from the question
    slug_raw = question.lower()[:60]
    slug = "-".join(
        "".join(c if c.isalnum() or c == " " else "" for c in slug_raw).split()
    )[:50]
    if not slug:
        slug = "answer"

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dest_path = Path(settings.wiki_dir) / f"answers/{slug}.md"

    # Avoid overwriting existing answers
    counter = 1
    while dest_path.exists():
        dest_path = Path(settings.wiki_dir) / f"answers/{slug}-{counter}.md"
        counter += 1

    try:
        fm = PageFrontmatter(
            title=question[:100],
            type=PageType.ANSWER,
            tags=["query-answer"],
            related=[f"[[{s}]]" for s in sources],
            confidence="medium",
            created=today,
            updated=today,
            summary=question[:120],
        )
        body = f"## Question\n\n{question}\n\n## Answer\n\n{answer}"
        page = WikiPage(frontmatter=fm, body=body, filepath=str(dest_path))
        atomic_write(str(dest_path), page.to_markdown())

        add_to_index(
            settings.wiki_dir,
            [IndexEntry(name=dest_path.stem, summary=question[:120], page_type=PageType.ANSWER)],
        )
        console.print(f"[green]Answer saved as: {dest_path.stem}[/green]")
        return dest_path.stem
    except Exception as e:
        console.print(f"[red]Failed to save answer: {e}[/red]")
        return None


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    if len(sys.argv) < 2 or sys.argv[1] != "ask":
        console.print(
            "[bold]Usage:[/bold]\n"
            '  python -m src.agent ask "Your question"\n'
            '  python -m src.agent ask "Your question" --save'
        )
        sys.exit(1)

    if len(sys.argv) < 3:
        console.print('[red]Usage: python -m src.agent ask "Your question" [--save][/red]')
        sys.exit(1)

    question = sys.argv[2]
    save = "--save" in sys.argv

    try:
        ask(question, save=save)
    except RuntimeError as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    main()
