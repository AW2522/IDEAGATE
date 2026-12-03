# 0003: Verdict cache keys include every version that can change a verdict

| | |
|---|---|
| **Status** | Accepted |
| **Context** | Verdicts are cached in Redis (M2) to save model cost. Guide Section 12 warns that a key without the profile and rubric version serves old answers after a rule change. |
| **Options** | (1) Key by idea id only, and delete entries when something changes. (2) Key by every input version: `verdict:{idea}:v{idea_version}:p{profile_version}:{rubrics}:{weights}:{engine}`. |
| **Decision** | Option 2, with a TTL (24 h by default). |
| **Why** | Nothing has to remember to delete entries: a changed profile, rubric, weight set or engine simply produces a different key, and old entries expire. The profile `version` goes up only when the profile actually changes, so saving an unchanged profile keeps the cache warm. Hits and misses are Prometheus counters, so cache hits are visible on the dashboard. Five tests check that each version change causes a miss. |
| **Cost** | Old entries take memory until their TTL ends. Small at our scale. |
| **AI use** | Drafted by AI. Reasoning to be checked by the team. |
