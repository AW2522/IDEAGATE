# 0013: Fine-tuned scoring model (M10, M10t)

Status: Accepted (2026-12-05)

## Context

The brief asks for a 1B-3B open model fine-tuned with LoRA or QLoRA on our own scoring data
(at least 300 examples, at least 60 checked by hand, split by idea), served in its own container
behind `POST /score`, `/health` and `/ready`, with a fallback to the hosted model, and a comparison
of the base, fine-tuned and hosted models (Project Guide 6). The goal is not a smarter model than
the hosted one: it is a cheaper and more consistent one that follows the rubric format and the
evidence rule.

Constraints: no local GPU (laptop: 2-4 CPU threads, 7.6 GB RAM), a free GPU only on Kaggle or
Colab, and the Groq free tier (200,000 tokens per model per day) for drafting labels.

## Options

Base model:
1. **Qwen2.5-1.5B-Instruct (chosen):** strong JSON following for its size, 32k context, Apache 2.0;
   about 1 GB as GGUF q4_k_m, so it runs on the laptop and in the CI cluster.
2. Llama-3.2-3B-Instruct: better judgment, but twice the CPU latency and memory.
3. Llama-3.2-1B / Gemma-3-1B: faster, but weaker at following the evidence-id format.

Training:
1. **QLoRA with Unsloth on a Kaggle T4 (chosen):** 4-bit base, LoRA adapters on all attention and
   MLP projections; fits 16 GB, about 6 minutes for 3 epochs; exports GGUF directly.
2. Plain PEFT + TRL: same method, slower and more memory; GGUF export needs llama.cpp by hand.
3. Full fine-tuning: does not fit a free GPU for a 1.5B model.

Serving:
1. **llama.cpp server + the M9 scorer image in an M10 role, two containers in one pod (chosen):**
   the scorer image already builds the rubric prompt, validates the JSON against the schema,
   retries once and checks evidence ids, so M10's `/score` reuses that code (`SCORER_MODE=model`).
   llama.cpp listens on localhost only; `/ready` is 200 once the weights are loaded.
2. llama-cpp-python inside a FastAPI app: one container, but a native build and a heavy
   dependency for the same behaviour.
3. llama.cpp's own OpenAI endpoint only: no `/score` as the brief requires.

## Decision

- **Data (M10t):** `finetune/build_dataset.py` builds each example with M9's own `build_prompt`,
  real M6 evidence and four student profiles; teacher models on Groq draft the label under the
  evidence rule (a label that cites no real id is corrected once, else dropped). The 60 test rows
  are reviewed (`finetune/data/review.json`; 8 fixed, 36 non-product rows dropped). Split by idea
  (20% test); 10% of training ideas are validation. Cards in the retrieval labelled set are never used.
- **Training:** rank 16, alpha 16, dropout 0, learning rate 2e-4, cosine schedule, 3 epochs,
  batch 2 x gradient accumulation 4, seed 13, loss on the assistant reply only, the epoch with the
  lowest validation loss is kept. 18.5 M of 1.56 B weights trained (1.18%). Settings, versions and
  the loss history are in `finetune/train_settings.json`.
- **Weights:** not in Git. The GGUF is the release asset `model-scorer-v1`; the image downloads it
  and checks its sha256 at build time.
- **Fallback:** M9 asks M10's `/score` first. M10 answers 502 when the output is invalid twice
  (retry once inside M10); on any M10 error or timeout M9 scores with the hosted model, counts it
  (`scorer_model_fallbacks_total`) and logs it.
- **Timeout:** M3 gives each agent 30 s. On 2 CPU threads M10 needs about 35-40 s per score
  (measured), so M9 waits at most `MODEL_TIMEOUT_SECONDS=25`: on this hardware slower scores fall
  back to the hosted model instead of stalling the run. On a faster node (or a GPU) M10 answers
  within the limit; raising both timeouts makes M10 the scorer for every call.

## Results

Measured on the 60 checked test rows (`finetune/results/comparison.md`, per-row answers in
`finetune/results/<model>.jsonl`); local models on 2 CPU threads in llama.cpp:

| model | MAE | within 1 | abstain agreement | valid JSON | real evidence ids | median latency | cost per score |
|---|---|---|---|---|---|---|---|
| base Qwen2.5-1.5B (q4_k_m) | 2.64 | 23% | 73% | 92% | 93% | 64.4 s | $0 |
| **fine-tuned v1 (q4_k_m)** | **1.82** | **43%** | **93%** | **100%** | **98%** | **43.8 s** | **$0** |
Fine-tuning cut the mean error by a third, doubled the share within one point, made every
answer valid JSON and taught the model to answer briefly (about 100 tokens instead of 200+), which
is also why it is faster than the base model on the same hardware.

The hosted model (`openai/gpt-oss-20b` on Groq, the model M9 uses) is measured by the same
script. The Groq free tier allows 200,000 tokens per model per day and the dataset build had used
that day's quota, so the run saves each answered row and resumes as the quota frees up. All three
models on the same rows (`comparison.md`, second table; refreshed as rows arrive):

| model (same 28 test rows) | MAE | within 1 | abstain agreement | valid JSON | real evidence ids | median latency | cost per score |
|---|---|---|---|---|---|---|---|
| base Qwen2.5-1.5B (q4_k_m) | 2.29 | 38% | 75% | 82% | 100% | 74.5 s | $0 |
| **fine-tuned v1 (q4_k_m)** | **1.36** | **61%** | **100%** | **100%** | **96%** | **38.4 s** | **$0** |
| hosted `openai/gpt-oss-20b` (Groq) | 0.69 | 85% | 93% | 100% | 81% | 0.8 s | $0.000137 |

The hosted 20B model is still the most accurate, which is expected for a model 13 times larger;
the fine-tuned model closed most of the gap from the base model, never broke the output format,
cited invented evidence ids less often than the hosted model (4% against 19% of its scores), and
costs nothing per call. The hosted models also drafted the labels (gpt-oss-20b drafted 4 of the
60 test labels, gpt-oss-120b 30, qwen3.8-27b 26), so the hosted row is an optimistic reference.

A free second hosted reference (NVIDIA Nemotron 3.5 Super through OpenRouter) was tried and
dropped: it is a reasoning model, spent the 700-token answer budget on hidden reasoning and
returned empty answers; `evaluate.py` now turns reasoning off for OpenRouter models.

**Where fine-tuning did not help: risk.** Error by dimension for the fine-tuned model: competition
1.40, feasibility 1.33, learning 1.60, demand/pain 1.89, differentiation 1.89, **risk 2.89**. On the
risk rubric 5 means *safe*, and most test ideas are developer tools labelled 5 (no personal data, no
regulated domain). The fine-tuned model, like the base model, gave most of them 0 or abstained,
e.g. for `card_32148d479b1ab15d` (turn a codebase into a knowledge graph; label 5): `"score": 0.0,
"confidence": 0.95 ... "generating interactive knowledge graphs from codebases ... which likely
handles sensitive data and requires legal review."` The cited cards say nothing about sensitive
data: the model invented the risk. On the other five dimensions "the evidence does not show it" means
a *low* score, and with only 67 risk rows among 403 training rows the model carried that pattern
over to risk, where missing risk evidence should mean a *high* score. Fixes, in order of effort:
state the direction of the scale in the risk rubric prompt ("5 = no risk found"), add risk
examples with score 5 and short reasons, or score risk with rules only (its features already
measure personal data and regulated domains). Until then the M11 risk gate should keep using the
hosted model for risk, or the rules.

## Consequences

- Scores from M10 cost nothing per call and stay in the cluster (no evidence leaves it).
- The pod needs about 1.1 GiB of memory (measured: 1.03 GiB with the model loaded) and uses
  `Recreate` so two copies never run at once on a small node.
- The labels were drafted by a model and reviewed by an AI second pass; a human check of the 60
  test rows is still recommended before the numbers are final.
