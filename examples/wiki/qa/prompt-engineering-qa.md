---
title: Prompt Engineering — Q&A
type: qa
tags:
- prompt engineering
- LLM
- chain-of-thought
sources:
- filename: raw/prompt-engineering-techniques.md
  hash: aeec88a9
related:
- page: "[[prompt-engineering]]"
  context: This QA page covers the concept in depth.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: 4 Q&A pairs covering CoT, few-shot ordering, structured output, and when to use each technique.
---

**Q: When is Chain-of-Thought prompting most valuable?**
A: On multi-step tasks — arithmetic, logical reasoning, multi-constraint problems, code generation. For simple factual lookups, CoT adds tokens without benefit. Self-consistency (running multiple CoT paths at temperature > 0 and majority-voting) further improves accuracy on math benchmarks.

---

**Q: Why does example ordering matter in few-shot prompting?**
A: Models exhibit recency bias in attention — examples closer to the query have more influence on the completion. The most important example (especially one covering an edge case) should come last. Early examples still help establish format and tone.

---

**Q: What is the difference between system prompt and user prompt usage?**
A: System prompts set persistent behavior — persona, output format, constraints, what to avoid. They remain constant across turns. User prompts carry the actual task content and vary per request. Mixing behavioral constraints into user prompts adds noise and inconsistency; keeping them in the system prompt is more reliable.

---

**Q: When should I use provider-native structured output instead of prompt-only format instructions?**
A: Always in production. Prompt-only format enforcement fails on edge cases — the model can output partial JSON or add prose before the object. OpenAI's `response_format`, Anthropic's tool use, and similar features enforce the schema at the decoding level, eliminating format errors entirely.
