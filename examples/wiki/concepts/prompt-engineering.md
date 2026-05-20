---
title: Prompt Engineering Techniques
type: concept
tags:
- prompt engineering
- LLM
- chain-of-thought
- few-shot
sources:
- filename: raw/prompt-engineering-techniques.md
  hash: aeec88a9
related:
- page: "[[transformer-attention]]"
  context: Effective prompting exploits how attention distributes over tokens in context.
- page: "[[rag-vs-finetuning]]"
  context: Prompt engineering is the first adaptation lever before committing to RAG or fine-tuning.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: Core techniques for reliably eliciting desired outputs from LLMs — persona, CoT, few-shot, structured output, and sampling controls.
---

> TLDR: Prompt engineering shapes the conditional distribution over LLM completions — specificity beats vagueness, examples outperform instructions, and complex tasks should be decomposed into pipelines.

## Current Understanding

Prompt engineering works because LLMs are probabilistic next-token predictors: the prompt defines the probability distribution the model samples from. Core techniques manipulate this distribution without changing model weights.

Seven principal techniques, in rough order of impact:

1. **Role / Persona prompting** — Assigning a persona (e.g. "You are a senior Python engineer…") primes the model to activate patterns associated with that expertise. More compact and effective than listing requirements.

2. **Chain-of-Thought (CoT)** — Eliciting intermediate reasoning steps ("Let's think step by step") improves performance on multi-step problems. Few-shot CoT shows 2–3 examples of reasoning, not just input→output. Most valuable for arithmetic, logic, multi-constraint problems.

3. **Few-shot examples** — 2–5 examples demonstrating format, tone, and edge-case handling are often more effective than instructions. Examples should cover hard cases, not just the typical case. Ordering matters: models weight recent examples more heavily — put the most important example last.

4. **Structured output specification** — For machine-parseable output, explicitly specify the format with a concrete example. In production, use provider-native structured output (OpenAI `response_format`, Anthropic tool use) rather than relying on prompt-only enforcement.

5. **Negative constraints** — Explicitly listing prohibited behaviors ("Do NOT include apologies or meta-commentary") is often more effective than describing desired behavior alone.

6. **Context management** — For long documents: full context (risks "lost in the middle" attention degradation), summarization (loses detail), or chunked retrieval (extract relevant sections first, then re-query).

7. **Temperature and sampling** — Temperature 0.0–0.3 for deterministic tasks; 0.7–1.0 for creative tasks. Self-consistency (Wang et al., 2022): sample multiple CoT paths, majority-vote the answer.

## Key Details

### Principles That Transfer Across Models

- Specificity beats vagueness: "List 5 action items with owners and deadlines" beats "provide recommendations."
- Show don't tell: one concrete example outperforms a paragraph of instructions.
- Decompose complex tasks: a prompt asking the model to do six things degrades on all six — use a pipeline.
- Iterate empirically: test on 20+ representative examples before deploying. Intuitive prompts frequently fail on edge cases.
- System prompt vs user prompt: system prompt sets persistent persona, format, and constraints; user prompt sets the actual task content.

---

## Change Log

- **2026-05-11** | source: prompt-engineering-techniques.md — Initial compilation. Covered seven core techniques (persona, CoT, few-shot, structured output, negative constraints, context management, sampling), self-consistency, and transferable principles.
