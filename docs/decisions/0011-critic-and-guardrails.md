# 0011: Critic and guardrails (M12): rules first, model second, unverified means rejected

Status: Accepted (2026-12-04)

## Context

M12 must stop unsupported claims and manipulation: a claim check against evidence
(`POST /check`), injection defence (fetched text is data), an input rail and approval above budget.
Challenges (U8) and the Skeptic (M8) send claims with evidence ids; an accepted claim lowers a score.

## Options

1. Model only: the model judges every claim. Costs a call per claim; a fake id could still pass.
2. Rules only: a claim passes if its ids were retrieved. Free, but "the quote says X" is never checked.
3. **Rules first, then the model, fail closed (chosen):** code rejects claims without ids, with ids
   that were not retrieved, with instructions in the claim, or backed only by poisoned evidence.
   The rest go to the model in one call with only their cited quotes. If the model fails or answers
   invalid JSON twice, the claim is not supported.

For the input rail: a model-based moderation call per input (cost, latency) or **plain rules**
(chosen: injection patterns shared with M5, a short list of clearly harmful purposes, redaction of
e-mail addresses and phone numbers).

## Decision

- New service `services/critic`: `POST /check` and `POST /screen`, metrics for blocked inputs and
  claim outcomes (dashboard).
- The injection patterns moved from M5 to `ideagate_common/guard.py`, so M5 and M12 use one list.
  The model client moved to `ideagate_common/llm.py` (M9 and M12).
- M3 screens the idea text before retrieval (a blocked input fails the run with the reason, and no
  agent or model sees it) and sends challenges to `/check`. Approval above budget is M3's existing
  budget stop.

## Consequences

- Live: an injected idea was blocked before retrieval; a challenge citing a fake id was rejected by
  rule; a challenge citing real ids was rejected by the model because the quotes did not show the
  same users. The check is strict by design: an unsupported objection must not move a verdict.
- The harmful list is short and can miss cases or flag a legitimate security course idea; it is
  a first rail, not moderation.
- About 300 tokens in, 150 out per check (US$0.00007).
