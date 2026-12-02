# 0001: Use Postgres + pgvector as the vector store

| | |
|---|---|
| **Status** | Accepted |
| **Context** | The knowledge base (M6) needs vector search, keyword search and metadata filters (date, source, niche). The whole system must run on one development laptop with 7.6 GB RAM inside minikube. |
| **Options** | (1) Separate vector database (Qdrant / Chroma) next to Postgres. (2) Postgres with the pgvector extension, plus Postgres full-text search. |
| **Decision** | Option 2. |
| **Why** | One stateful service instead of two: less memory, one backup and one PVC. Vector similarity, full-text search and filters run in one SQL query, which makes hybrid search simple. Card IDs stay foreign keys to the cards table, so every chunk keeps its card id. |
| **Cost** | Slower than a dedicated engine at millions of vectors. Not relevant at our scale (thousands of cards). |
| **AI use** | Drafted by AI. Options and reasoning to be checked by the team. |
