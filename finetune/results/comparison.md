## Each model on every test row it answered

| model | n | mae | within_1 | abstain_agreement | valid_json | real_evidence | latency_s | cost_per_score_usd |
|---|---|---|---|---|---|---|---|---|
| base | 60 | 2.64 | 0.23 | 0.73 | 0.92 | 0.93 | 64.36 | 0.0 |
| finetuned | 60 | 1.82 | 0.43 | 0.93 | 1.0 | 0.98 | 43.75 | 0.0 |
| hosted | 28 | 0.69 | 0.85 | 0.93 | 1.0 | 0.81 | 0.76 | 0.000137 |

## Same 28 rows for every model

| model | n | mae | within_1 | abstain_agreement | valid_json | real_evidence | latency_s | cost_per_score_usd |
|---|---|---|---|---|---|---|---|---|
| base | 28 | 2.29 | 0.38 | 0.75 | 0.82 | 1.0 | 74.47 | 0.0 |
| finetuned | 28 | 1.36 | 0.61 | 1.0 | 1.0 | 0.96 | 38.37 | 0.0 |
| hosted | 28 | 0.69 | 0.85 | 0.93 | 1.0 | 0.81 | 0.76 | 0.000137 |
