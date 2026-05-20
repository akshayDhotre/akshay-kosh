---
title: Transformer Self-Attention — Q&A
type: qa
tags:
- transformers
- attention
- deep learning
sources:
- filename: raw/transformer-attention-explained.md
  hash: c7f7496c
related:
- page: "[[transformer-attention]]"
  context: This QA page covers the concept in depth.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: 4 Q&A pairs covering self-attention mechanics, multi-head attention, complexity, and scaling.
---

**Q: Why does self-attention scale as O(n²)?**
A: Every token attends to every other token. For a sequence of length n, this is n×n attention scores to compute and store. Flash Attention works around the memory cost by using IO-aware tiling — it never materializes the full matrix — but the compute is still O(n²).

---

**Q: Why is the √d_k scaling factor necessary?**
A: Without scaling, dot products between high-dimensional Q and K vectors grow large, pushing softmax into regions with near-zero gradients. Training would stall. Dividing by √d_k keeps the distribution in a numerically stable range.

---

**Q: What does each attention head specialize in?**
A: Heads specialize without any explicit supervision — the behavior emerges from training. Empirically, different heads track syntactic dependencies, coreference, positional proximity, and semantic similarity. This is one reason multi-head attention is more expressive than a single large attention operation.

---

**Q: Why can't self-attention learn token order on its own?**
A: Self-attention computes scores as pairwise dot products — position information is not encoded in the operation. The same sequence in a different order produces the same attention matrix (up to row/column permutation). Positional encodings (sinusoidal or learned RoPE/ALiBi) must be added to the input embeddings to inject order.
