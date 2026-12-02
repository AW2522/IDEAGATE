# 0002: How the Verdict Engine interprets rules the brief leaves open

| | |
|---|---|
| **Status** | Accepted |
| **Context** | Description Section 5 fixes the formulas, but some cases are not specified. M11 must be deterministic, so every open case needs one explicit rule. |
| **Decision** | 1. **Abstained dimension = failed evidence gate.** If a scorer abstains (no evidence), the verdict is INSUFFICIENT_EVIDENCE and the card names the missing dimensions (U10). A missing score is never guessed. <br>2. **Challenge cap.** At most two accepted objections count per dimension: score -1.0 at most, confidence -0.2 at most. <br>3. **Sensitivity re-runs the full decision**, gates included (a lower Differentiation can trip the Duplicate gate). 14 runs: 6 weights x 2 directions + least confident score x 2. <br>4. **Weakest dimension** = lowest score. Ties go to the larger weight. <br>5. **What would make this GO** tries single changes: each dimension raised in 0.5 steps, scope cut to available hours, risk blockers removed. Results are ordered by best verdict (stable GO first), then by the smallest change. Evidence gaps get no suggestion, because they need real evidence, not a hypothetical. <br>6. **Float safety.** Thresholds are compared with a 1e-9 tolerance, so 70.0 computed as 69.9999999 is still GO. |
| **Why** | Each rule follows the brief's intent: abstain instead of guess, models never decide, and the card explains itself. All six have unit tests. |
| **Cost** | What-if search is brute force (at most about 60 candidates x 15 decisions). Negligible for six dimensions. |
| **AI use** | Drafted by AI. Rules to be reviewed by both members before merge. |
