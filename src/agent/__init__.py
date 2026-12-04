"""T10 : agent de diagnostic et de recommandation d'index (graphe d'états LangGraph, sans LLM).

Point d'entrée : src.agent.graph.analyze_sql / analyze_queryid / slow_queries.
Connexion attendue : DB_URL (readonly_user), en autocommit. L'agent ne crée jamais d'index réel.
"""
