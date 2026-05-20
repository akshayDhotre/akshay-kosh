---
title: Transformer Self-Attention Mechanism
type: concept
tags:
- transformers
- deep learning
- attention
- neural networks
sources:
- filename: raw/transformer-attention-explained.md
  hash: c7f7496c
related:
- page: "[[rag-vs-finetuning]]"
  context: Both RAG and fine-tuning build on transformer models whose expressiveness comes from self-attention.
- page: "[[prompt-engineering]]"
  context: Effective prompting exploits how attention distributes over context tokens.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: The core mechanism behind Transformer models — allows every token to attend to every other token in O(n²).
---

> TLDR: Self-attention lets every position in a sequence attend to every other position simultaneously, capturing long-range dependencies in a single pass — replacing sequential RNNs with a parallelizable, scalable architecture.

## Current Understanding

Self-attention is the defining innovation of the Transformer (Vaswani et al., 2017). Each token in the input is projected into three vectors — Query (Q), Key (K), and Value (V) — via learned weight matrices. The attention score between two positions is the dot product of one token's query with another's key, scaled by √d_k to prevent saturation in softmax, then used as a weighted sum over the values.

Multi-head attention runs several independent Q/K/V projections in parallel (typically 8–16 heads), each learning to attend to different aspects of the input — syntax, coreference, positional proximity — without explicit supervision. The heads' outputs are concatenated and projected back to model dimension.

Self-attention is permutation-invariant by construction; positional information is injected via encodings added to embeddings. The original paper used fixed sinusoidal encodings; modern architectures use learned positional encodings or rotary embeddings (RoPE, ALiBi) that generalize to longer sequences.

## Key Details

### Computational Complexity

Self-attention is O(n²) in sequence length — every token attends to every other token. This is the primary bottleneck for long contexts:

- **Flash Attention** (Dao et al., 2022): IO-aware kernel that avoids materializing the full n×n attention matrix, reducing memory from O(n²) to O(n) while producing identical output.
- **Sparse attention**: Attend to a structured or learned subset of tokens.
- **Linear attention**: Approximate full attention in O(n) using kernel methods.

### Why Self-Attention Enables Scale

The architecture has weak inductive biases — no assumptions about locality, hierarchy, or structure. This makes training on small data harder but allows the model to learn arbitrary patterns at scale. The Chinchilla scaling laws (Hoffmann et al., 2022) show performance improves predictably with model size, dataset tokens, and compute — a property RNNs and CNNs do not exhibit as cleanly.

---

## Change Log

- **2026-05-11** | source: transformer-attention-explained.md — Initial compilation. Covered self-attention mechanics, multi-head attention, positional encoding, O(n²) complexity, Flash Attention, and scaling properties.
