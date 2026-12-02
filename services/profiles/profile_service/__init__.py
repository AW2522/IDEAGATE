"""M2 Profile, Session and Cache.

Postgres holds users, profiles, ideas, versions, verdicts and runs.
Redis caches verdicts with keys that include the profile and rubric versions.

Layers: routes (HTTP) -> services (rules) -> repositories (SQL).
"""
