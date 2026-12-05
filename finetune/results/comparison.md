## Each model on every test row it answered

| model | n | mae | within_1 | abstain_agreement | valid_json | real_evidence | latency_s | cost_per_score_usd |
|---|---|---|---|---|---|---|---|---|
| base | 60 | 2.64 | 0.23 | 0.73 | 0.92 | 0.93 | 64.36 | 0.0 |
| finetuned | 60 | 1.82 | 0.43 | 0.93 | 1.0 | 0.98 | 43.75 | 0.0 |
| hosted | 30 | 0.68 | 0.86 | 0.93 | 1.0 | 0.82 | 0.76 | 0.000137 |

## Same 30 rows for every model

| model | n | mae | within_1 | abstain_agreement | valid_json | real_evidence | latency_s | cost_per_score_usd |
|---|---|---|---|---|---|---|---|---|
| base | 30 | 2.26 | 0.35 | 0.77 | 0.83 | 1.0 | 72.71 | 0.0 |
| finetuned | 30 | 1.33 | 0.6 | 1.0 | 1.0 | 0.97 | 36.28 | 0.0 |
| hosted | 30 | 0.68 | 0.86 | 0.93 | 1.0 | 0.82 | 0.76 | 0.000137 |
