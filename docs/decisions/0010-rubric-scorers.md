# 0010: Rubric scorers (M9): computed features + hosted model, evidence or abstain

Status: Accepted (2026-12-04)

## Context

M9 must score an idea with four scorers in parallel (Demand/Pain, Competition/Differentiation,
Feasibility, Risk). Each needs its own rubric, tools and output schema, and must combine computed
features with model judgment. Every score cites evidence ids, otherwise the scorer abstains.
The verdict engine (M11) needs six dimensions, so the rubrics also cover Differentiation and
Learning. The fine-tuned model (M10) will later serve the same `POST /score`.

## Options

1. Model only: the model reads the evidence and returns a score. Simple, but scores drift with the
   model and nothing measured backs them.
2. Rules only: features mapped to scores. Repeatable, but cannot judge text (pain, differences).
3. **Features + model, blended (chosen):** fixed rules turn measured features into a feature score;
   the model scores against the rubric; final = 0.7 x model + 0.3 x features.
4. One model call per scorer for two dimensions at once: fewer calls, but the output no longer
   matches the per-dimension format the fine-tuning dataset (Guide 6.1) and M10 use.

## Decision

- One service `services/scorers`, one call per dimension (six calls in parallel from M3). The four
  scorer roles of the brief map to rubrics: demand_pain; competition + differentiation;
  feasibility + learning; risk.
- Rubrics are versioned files in `rubrics/` (anchors 0-5, a worked example per level, the
  features). A broken rubric stops the service at start-up. The set version (`r1`) goes into
  every verdict and the verdict cache key.
- Features per dimension (`features.py`): sources and platforms, complaint words, M7 niche growth
  and saturation, overlap with retrieved products, total hours, skill overlap, GPU need, risk flags.
- Evidence rule: no evidence means abstain without a model call; ids the model invents are dropped
  (confidence lowered); no valid id left means abstain. Invalid JSON: retry once, then abstain.
  Fetched text is quoted as data and the prompt says never to follow it.
- Hosted model: Groq `openai/gpt-oss-20b` (OpenAI-compatible; JSON mode, temperature 0, low
  reasoning). HTTP 429 is retried with a short wait. Provider error bodies are not logged.
- Kubernetes: the scorers pod gets its own egress rule (HTTPS, public addresses only), like M5.

## Consequences

- Measured on one idea, six dimensions: ~1.5 s, about 650 tokens in and 120-230 out per score,
  US$0.0005 per idea at Groq prices.
- The 0.7/0.3 blend is a starting point; the evaluation harness (Phase 5) will check it.
- Tests use recorded responses (`ReplayClient`): invalid JSON, timeouts, invented ids, poisoned
  evidence, rate limits, all without a model.
