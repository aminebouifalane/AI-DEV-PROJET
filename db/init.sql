-- Initialisation de la base analysée (tâche T1).
-- Lancé par db/initdb/00-init.sh avec les variables psql :
--   main_db     base TPC-H au facteur d'échelle 1 (déjà créée par l'image : POSTGRES_DB)
--   sf01_db     base TPC-H au facteur d'échelle 0,1 (créée ici)
--   ro_password mot de passe de readonly_user
-- Les tables TPC-H sont créées et chargées ensuite par la tâche T2.

\set ON_ERROR_STOP on

-- 1. Base au facteur 0,1 --------------------------------------------------------
CREATE DATABASE :"sf01_db";

-- 2. Rôle en lecture seule de l'agent ------------------------------------------------
-- pg_read_all_data  : SELECT sur toutes les tables, y compris celles créées plus tard par T2.
-- pg_read_all_stats : voir le texte des requêtes de tous les rôles dans pg_stat_statements
--                     (sinon l'agent ne voit que « <insufficient privilege> »).
CREATE ROLE readonly_user
    LOGIN PASSWORD :'ro_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    CONNECTION LIMIT 20;

GRANT pg_read_all_data, pg_read_all_stats TO readonly_user;

-- Garde-fous de session (premier niveau ; le second niveau, ce sont les droits).
ALTER ROLE readonly_user SET default_transaction_read_only = on;
ALTER ROLE readonly_user SET statement_timeout = '120s';
ALTER ROLE readonly_user SET idle_in_transaction_session_timeout = '60s';
-- T10 : les requêtes de l'agent (EXPLAIN ANALYZE, HypoPG, lecture du classement) n'entrent pas
-- dans pg_stat_statements, sinon elles fausseraient le classement qu'il lit. La charge tourne en
-- postgres et reste suivie. Base déjà créée : même commande, une fois, avec DB_ADMIN_URL.
ALTER ROLE readonly_user SET pg_stat_statements.track = 'none';

-- 3. Base « postgres » : aucune table temporaire pour les rôles ordinaires ---------------
REVOKE TEMPORARY ON DATABASE postgres FROM PUBLIC;

-- 4. Base TPC-H facteur 1 ------------------------------------------------------------
\connect :"main_db"
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
CREATE EXTENSION IF NOT EXISTS hypopg;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE TEMPORARY ON DATABASE :"main_db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"main_db" TO readonly_user;

-- 5. Base TPC-H facteur 0,1 ----------------------------------------------------------
\connect :"sf01_db"
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
CREATE EXTENSION IF NOT EXISTS hypopg;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE TEMPORARY ON DATABASE :"sf01_db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"sf01_db" TO readonly_user;
