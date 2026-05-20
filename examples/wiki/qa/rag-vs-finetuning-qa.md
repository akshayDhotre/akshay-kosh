---
title: RAG vs Fine-tuning — Q&A
type: qa
tags:
- RAG
- fine-tuning
- LLM
sources:
- filename: raw/rag-vs-finetuning-tradeoffs.md
  hash: d10b273f
related:
- page: "[[rag-vs-finetuning]]"
  context: This QA page covers the comparison in depth.
confidence: high
created: "2026-05-11"
updated: "2026-05-11"
summary: 4 Q&A pairs covering when to choose RAG vs fine-tuning, common mistakes, and production patterns.
---

**Q: What is the most common mistake when choosing between RAG and fine-tuning?**
A: Using fine-tuning to inject factual knowledge. If you fine-tune on a product catalog or policy document, you must retrain every time that data changes, you cannot trace which document supports a specific claim, and the model still hallucinates about items it partially learned. Facts belong in a retrieval system; fine-tuning is for teaching behavior, reasoning style, and output format.

---

**Q: When should I choose RAG over fine-tuning?**
A: Choose RAG when knowledge changes frequently, when you need source traceability per claim, when you have a large document corpus, or when data privacy constraints prevent sending training data to a model provider.

---

**Q: When should I fine-tune rather than use RAG?**
A: Fine-tune when you need consistent output format (e.g., always returns JSON in a specific schema), domain-specific reasoning style that RAG cannot teach via context, edge/offline deployment where retrieval infrastructure isn't available, or low-latency requirements where a smaller fine-tuned model can outperform a larger base model.

---

**Q: Can RAG and fine-tuning be combined?**
A: Yes — high-quality production systems typically do both. Fine-tune the base model for domain reasoning style and output format consistency, then add RAG for factual grounding and traceability. The fine-tuned model "thinks" like a domain expert; RAG ensures it always cites current, verified facts.
