# 0012: Idea generator (M8): gap-driven debate with an evidence-checked Skeptic

Status: Accepted (2026-12-04)

## Context

Discover must turn trends and gaps into ideas for one student. The brief's debate: the Ideator and
Gap Analyst propose, the Skeptic argues against each idea with evidence, the Critic (M12) keeps
only objections backed by evidence, at most 3 rounds; defeated ideas are dropped; every idea cites
its gap evidence; ideas fit the profile and are not renamed copies; survivors go through Validate.

## Options

1. One model call that writes ideas: cheap, but no debate and nothing stops a copied product.
2. Free-form multi-agent chat until agreement: hard to bound, test or trace.
3. **A fixed loop (chosen):** Gap Analyst (code) picks M7 gaps that fit the interests and loads
   their evidence; Ideator (model) writes one idea per gap; Skeptic (model) objects using the most
   similar existing products from M6; M12 checks the objections; an accepted fatal objection
   (renamed copy, or cannot work) drops the idea and its gap gets a new idea next round, told why.

## Decision

- Service `services/generator` (`POST /generate`), one Ideator call per round for all open gaps,
  one Skeptic call and one M12 check per idea. Ideas that cite no evidence of their own gap are
  rejected by code. Every step is a `DebateEvent` in the response.
- M3 Discover: scouts, M7 gaps, M8 debate, then a new VALIDATING step: one Validate run per
  survivor, one after another, and the ideas ranked by verdict (GO, PIVOT, INSUFFICIENT_EVIDENCE,
  NO-GO) and score.
- The model client limits concurrent calls (3 per service) and waits out HTTP 429.

## Consequences

- Groq's free tier allows 8,000 tokens per minute and 1,000 requests per day. A Validate run uses
  about 10,000 tokens, so Discover validates its ideas in sequence: a full Discover took about
  3-4 minutes. A paid tier (or the fine-tuned M10 model) removes the wait.
- Measured: the debate for 3 ideas took 40 s, about 6,700 tokens (US$0.0009). The Skeptic rarely
  marks an objection fatal and the Critic is strict, so most first-round ideas survive.
- Ideas for thin gaps often end INSUFFICIENT_EVIDENCE: the scorers abstain rather than guess.
