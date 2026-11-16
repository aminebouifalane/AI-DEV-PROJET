# Agent de gestion de base de données (Projet n° 11)

**Étudiante :** Wissal Faquih (`@wissalfaquih-dotcom`)

## Sujet et objectif
Agent intelligent capable de détecter automatiquement les requêtes SQL les plus coûteuses sur une base PostgreSQL (`pg_stat_statements`), d'expliquer la cause de leur lenteur à partir de `EXPLAIN ANALYZE`, et de recommander des index vérifiés sans écriture réelle grâce à l'extension **HypoPG**.

## Installation et lancement

1. **Cloner le dépôt et configurer l'environnement :**
   ```bash
   git clone https://github.com/aminebouifalane/AI-DEV-PROJET.git
   cd AI-DEV-PROJET
   cp .env.example .env