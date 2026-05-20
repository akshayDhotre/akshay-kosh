---
title: RAG vs Fine-tuning
type: comparison
tags:
- RAG
- fine-tuning
- LLM
- knowledge
sources:
- filename: raw/rag-vs-finetuning-tradeoffs.md
  hash: d10b273f
related:
- page: "[[transformer-attention]]"
  context: Both RAG and fine-tuning operate on transformer-based models.
- page: "[[prompt-engineering]]"
  context: Prompt engineering is the first line of adaptation before reaching for RAG or fine-tuning.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: RAG injects knowledge at inference time; fine-tuning bakes behavior into weights. Facts belong in RAG, behavior in fine-tuning.
---

> TLDR: RAG and fine-tuning solve different problems and are usually complementary — use RAG for updatable facts and source traceability, fine-tuning for consistent reasoning style and output format.

## Current Understanding

**Retrieval-Augmented Generation (RAG)** augments an LLM at inference time by retrieving relevant documents from a vector or keyword store and prepending them to the prompt. The model synthesizes its answer from the retrieved context, not from memorized weights. This makes knowledge immediately updatable and each claim traceable to a source passage.

**Fine-tuning** continues gradient descent on a pre-trained model using domain-specific input/output pairs. It changes the model's weights, teaching it new reasoning patterns, output formats, or vocabulary — not new facts. Common approaches are full fine-tuning, LoRA/QLoRA (parameter-efficient), and instruction tuning.

The most common mistake is using fine-tuning to inject factual knowledge (product catalogs, pricing, policies). When those facts change, the model must be retrained. RAG handles this case with no retraining and full traceability.

**Rule of thumb: facts belong in RAG, behavior belongs in fine-tuning.**

## Key Details

### Decision Framework

| Concern | RAG | Fine-tuning |
|---|---|---|
| Knowledge updates frequently | ✓ | |
| Need traceability per claim | ✓ | |
| Large document corpus | ✓ | |
| Consistent output format | | ✓ |
| Domain-specific reasoning style | | ✓ |
| Edge / offline deployment | | ✓ |
| Low inference latency | | ✓ |

### RAG Limitations

Retrieval quality is the bottleneck — a poor retrieval step produces a confidently wrong answer. Context window limits constrain how many passages can land in the prompt, so chunking strategy matters significantly. RAG also cannot teach the model new reasoning styles.

### Fine-tuning Limitations

Expensive and slow when knowledge changes. Catastrophic forgetting can degrade general capability. Requires 100–10,000 high-quality labeled examples depending on task. Hallucinations are not eliminated — the training style changes, not the fundamental architecture.

### Production Combination

High-quality systems typically do both: fine-tune the base model for format consistency and domain reasoning, then add RAG for factual grounding. This gives a model that "thinks" like a domain expert while always citing current, verified sources.

---

## Change Log

- **2026-05-11** | source: rag-vs-finetuning-tradeoffs.md — Initial compilation. Covered core strengths and limitations of both approaches, the common fine-tuning-for-facts mistake, the decision framework table, and production combination patterns.
