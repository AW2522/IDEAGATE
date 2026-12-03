"""M1 API Gateway: the only entrance to the system.

Authenticates users (JWT), applies rate limits and input validation, and forwards
requests to internal services. Internal service addresses come from the environment.
"""
