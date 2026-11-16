# Schéma d'architecture - Agent de gestion de base de données

```mermaid
flowchart LR
    U[Utilisateur] --> UI[Interface Streamlit]
    UI -->|requête HTTP| API[API FastAPI]

    subgraph AGENT[Agent LangGraph]
        ORCH[Orchestrateur] -->|API Ollama| LLM[Qwen2.5-Coder 7B]
        ORCH --> T1[get_slow_queries]
        ORCH --> T2[get_schema]
        ORCH --> T3[run_explain]
        ORCH --> T4[test_hypothetical_index]
        ORCH --> T5[run_readonly_query]
    end

    API --> ORCH
    T1 -->|pg_stat_statements| DB[(PostgreSQL 16 - TPC-H)]
    T2 -->|information_schema| DB
    T3 -->|EXPLAIN ANALYZE| DB
    T4 -->|HypoPG| DB
    T5 -->|lecture seule| DB
    ORCH -->|diagnostic, index, SQL| API
    API -->|JSON| UI