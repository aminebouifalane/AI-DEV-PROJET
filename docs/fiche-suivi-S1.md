# Fiche de Suivi - Semaine 1 (S1)
**Étudiante :** Wissal Faquih (`@wissalfaquih-dotcom`)  
**Projet :** Agent de gestion de base de données PostgreSQL (Projet n° 11)

## Récapitulatif des réalisations (S1-1 à S1-5)

* **S1-1 : Initialisation du dépôt**
  * Création de la structure du projet, du fichier `.gitignore` adapté à Python/Docker et du `README.md` initial.
* **S1-2 : Établissement des rôles**
  * Ajout du fichier `docs/equipe.md` formalisant les informations et les rôles de l'équipe.
* **S1-3 : Environnement reproductible**
  * Configuration de `docker-compose.yml` (PostgreSQL 16 avec `pg_stat_statements` et Ollama).
  * Définition des dépendances dans `requirements.txt` et du fichier d'environnement modèle `.env.example`.
* **S1-4 : Squelette de l'application et tests**
  * Création du squelette FastAPI dans `src/api/main.py`.
  * Implémentation et validation du premier test unitaire de santé avec `pytest` (`tests/test_api.py`).
* **S1-5 : Données d'essai et architecture**
  * Intégration d'un échantillon minimal TPC-H dans `data/sample/` (`schema.sql` et `pg_stat_statements_sample.csv`).
  * Rédaction du schéma d'architecture complet avec diagramme Mermaid dans `docs/architecture.md`.

## Objectif Semaine 2
* Démarrage du développement des agents LangGraph, connexion au LLM local et implémentation des outils de diagnostic SQL (EXPLAIN ANALYZE & HypoPG).