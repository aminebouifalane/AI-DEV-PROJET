# Démonstration (T17, issue #18)

Responsable : Amine Bouifalane · Relecture : Wissal Faquih · 4 décembre 2026.
Diaporama : [`docs/diaporama.md`](diaporama.md) (Marp, export PDF : voir le README).

> Chaque chiffre annoncé à l'oral vient d'un fichier versionné, cité entre crochets. Les valeurs affichées en direct
> (temps, part du temps total) peuvent varier : **lire l'écran**, ne pas réciter les chiffres de ce document.

## 1. Ce qui est exigé, et écarts

| Source | Exigence | Ce que fait cette démo |
|---|---|---|
| L1 (1.3, 1.4) | Rien sur la démo ; scénario principal F1 → F2, scénario secondaire F3 ; chaque fonctionnalité démontrable | E1 → E2 (F1, F2), puis E3 (F3) |
| L4 (T17) | Diaporama prêt ; démo répétée une fois en moins de 10 min | `docs/diaporama.md` ; scénario de 9 min (section 3) ; répétition à consigner (section 6) |
| Issue #18 | Diaporama (problème, architecture, données, modèles, résultats, limites), chiffres de `results/` ; parcours 3.4 puis F3 ; « de `docker compose up` au script `CREATE INDEX` » | Idem, voir écarts |
| Vidéo | Aucun document n'en demande | Pas de vidéo |

**Écarts (L1 prime ; L1 ne dit rien de la démo, donc aucun conflit avec L1) :**

1. **« De `docker compose up` »** (issue #18) : la démo lance **la base seule** dans Docker et **l'API et l'interface en
   local**. Dans le conteneur, `/recommend` sur Q18 a pris 97,7 s contre 15,3 s hors Docker, et deux passages de la
   suite de tests ont échoué pendant que `api` et `ui` tournaient [PR #56]. La commande de départ est donc
   `docker compose up -d db`.
2. **Parcours 3.4 de L3** : L3 annonçait « index manquant (91 %) » et « M2 classe l'index en 1er ». C'est faux d'après
   la mesure [rapport, annexe A]. La démo montre ce qui a été mesuré, y compris l'échec de M2.
3. **Durée de T17** : 1 jour dans L4, 1 h 30 réellement. Le diaporama est en Markdown (Marp), sans travail graphique.

## 2. Avant la démo (J-15 min)

```bash
docker compose up -d db                       # attendre (healthy)
.venv/Scripts/python scripts/check_demo.py    # doit finir par « Prêt pour la démo. »
```

`check_demo.py` contrôle, sans rien modifier et sans trace dans `pg_stat_statements` (`track = none` passé à la
connexion admin) :

- base `agent_db_postgres` healthy ;
- **aucun autre conteneur Docker en marche** (mémoire de la VM : 3,67 Go [PR #56]). Le script affiche la commande
  `docker stop …` **mais n'arrête rien lui-même** : c'est à nous de décider ;
- `.env` : `DB_URL` en `readonly_user` sur **`127.0.0.1`** (`localhost` coûte environ 2 s par connexion sous Windows
  [PR #54]) ;
- ports 8000 et 8501 libres ;
- seules les clés primaires sont indexées dans `tpch` et `tpch_sf01` ;
- `pg_stat_statements` non vide et Q18 dans le top 10 de E1 (requête même de l'agent, `EXPLAIN` exclus). Si ce
  contrôle échoue, `pg_stat_statements` a été effacé par un arrêt brutal : relancer `run_workload.py` (≈ 20 min).

Puis, dans deux terminaux :

```bash
.venv/Scripts/uvicorn src.api.main:app            # terminal 1
.venv/Scripts/streamlit run src/ui/app.py         # terminal 2, http://localhost:8501
```

**Projecteur pâle : passer au thème clair (T20)**, sans rien modifier dans les fichiers (bash) :
`UI_THEME=clair .venv/Scripts/streamlit run src/ui/app.py --theme.base light --theme.primaryColor "#1F4E79" --theme.backgroundColor "#F5F7FA" --theme.secondaryBackgroundColor "#E3E9F1" --theme.textColor "#0E2A47"`

**Chauffe (cache chaud)** : ouvrir E1, sélectionner la ligne de Q18 dans le tableau, cliquer « Analyser » une fois,
attendre le résultat, puis revenir à E1.
Le temps de E2 sur Q18 varie selon le cache, **de 18 à 35 s** lors de nos essais. Cette chauffe ne pollue pas le
classement : `readonly_user` a `pg_stat_statements.track = none` [PR #53].

**Pendant la démo, ne lancer aucun test** (`pytest`) : les tests avec base font des `EXPLAIN ANALYZE` lourds et
ralentissent l'agent [PR #56].

E3 propose une liste d'exemples (requêtes de `data/workload/queries.jsonl` et cas écrits de `tests/eval/cases.yaml`) :
Q17 s'y choisit par « q17 · tpch_sf01 · charge TPC-H ». En secours, garder dans le presse-papiers la requête Q17 :

```sql
select
    sum(l_extendedprice) / 7.0 as avg_yearly
from lineitem, part
where p_partkey = l_partkey
    and p_brand = 'Brand#23'
    and p_container = 'MED BOX'
    and l_quantity < (
        select 0.2 * avg(l_quantity) from lineitem where l_partkey = p_partkey
    )
```

## 3. Scénario minuté (9 min + 1 min de marge)

| Temps | Écran | Action | À dire (chiffres et sources) |
|---|---|---|---|
| 0:00 – 0:45 | Terminal | Montrer la sortie de `check_demo.py` | « La base n'a que ses clés primaires. L'agent se connecte en `readonly_user` : il ne peut rien créer, par ses droits et pas seulement par son code. » |
| 0:45 – 2:00 | **E1** « Requêtes lentes » (base `tpch`) | Montrer l'en-tête (badges « Lecture seule (readonly_user) » et « API joignable »), Q18 en tête du tableau | « Le top 10 vient de `pg_stat_statements`. La cause affichée ici est **estimée sans exécution** (M1-est, `EXPLAIN` seul) : le tableau ne lance aucune requête lourde. » Lire la part de Q18 à l'écran (18,9 % au relevé du 4 décembre ; 20,4 % dans l'export de T3 [rapport, 5.1]). |
| 2:00 – 2:40 | E1 → **E2** | Cliquer la ligne de Q18, puis « Analyser » ; attente de 18 à 35 s, les 5 étapes de l'agent sont listées (sans suivi de leur avancement) | Pendant l'attente : « L'agent est un graphe d'états LangGraph, sans LLM : plan `EXPLAIN ANALYZE`, caractéristiques, M1, candidats, M2, vérification HypoPG, rapport en français par gabarits. » |
| 2:40 – 3:30 | E2, bandeau de 3 indicateurs puis onglet « Diagnostic » | Cause et 3 caractéristiques décisives | « M1 dit `jointure_inadaptee`, confiance 0,981 ; la caractéristique décisive est `est_n_seq_scan` = 2 [`results/t10_q18.json`]. Les règles, en second avis, disent `saine`. » |
| 3:30 – 4:30 | E2, onglet « Recommandation » | Montrer les 3 candidats de M2 au statut « Rejeté (< 20 %) » (lignes grises), puis l'index « Proposé » (ligne verte) | « Les 3 index préférés de M2, sur `orders`, ont un gain vérifié de **0 %** : HypoPG les rejette. L'index proposé, `lineitem (l_orderkey, l_quantity)`, vient d'une règle hors du domaine de M2 : gain vérifié **43,9 %**, coût 672 597 → 377 554 [`results/t10_q18.json`]. **Honnêtement : cette règle a été conçue après avoir vu Q18** ; Q18 ne prouve donc pas sa valeur [rapport, 6.1]. » |
| 4:30 – 5:00 | E2, onglet « Recommandation », script | Bouton de copie en haut à droite du bloc « Copier le script » | « L'agent propose, l'humain applique. Créé réellement en T16, puis supprimé, cet index fait gagner **88,2 %** de temps sur Q18 [`results/real_gains.json`]. » **Fin du parcours 3.4.** |
| 5:00 – 6:30 | **E3** « Estimation », base `tpch_sf01` | Choisir « q17 · tpch_sf01 · charge TPC-H » dans la liste d'exemples (base remplie seule), « Estimer » | « Rien n'est exécuté : seulement un `EXPLAIN`. » Montrer le badge **« Estimation non fiable »** et **« Alerte de lenteur non évaluable »**. « Q17 prend réellement 16,6 s ; M3 prédit 1,2 s [PR #52]. M3 n'a jamais vu de sous-requête corrélée (SubPlan) : l'écran le dit au lieu d'afficher un chiffre qui aurait l'air sûr. » |
| 6:30 – 8:00 | **Modèles** | Lire les cartes M1 (« Atteint ») et M2 (« Manqué »), puis la matrice de confusion de M1 | « M1 : F1 macro **0,933** sur 6 gabarits jamais vus, contre 0,706 pour nos règles ✅. **Notre échec : M2**, top-1 **0,388** pour 0,70 visé, moins bien qu'une règle simple de DBA (0,420) [`results/m2_metrics.json`]. Vous venez de le voir sur Q18. » Puis : « L'agent trouve la bonne cause sur **7 cas lents sur 12**, pour 9 visés : **7 sur 9** sur nos requêtes écrites, **0 sur 3** sur les requêtes TPC-H réelles [`results/metrics.json`]. Notre leçon : nos données synthétiques sont trop faciles. » |
| 8:00 – 9:00 | Terminal | Relancer `check_demo.py` | « Après la démo, toujours les seules clés primaires : l'agent n'a rien modifié (0 modification de structure sur les 24 cas du jeu de test [`results/metrics.json`]). » |
| 9:00 – 10:00 | – | Marge | Questions, ou plan B. |

## 4. Plans B

| Incident | Réaction |
|---|---|
| E2 dépasse 60 s | Continuer à parler ; à 90 s, ouvrir `results/t10_q18.json` (même résultat, mesuré en T10) et le dire. |
| API injoignable ou erreur 503 | `check_demo.py`, puis relancer uvicorn ; sinon `.venv/Scripts/python scripts/run_agent.py q18 --db tpch` (≈ 40 s). |
| E1 vide | `pg_stat_statements` effacé (arrêt brutal) : impossible à corriger pendant la démo (≈ 20 min). Passer à E3, puis montrer `results/t10_q18.json`. |
| Port 8000 ou 8501 occupé | Un ancien uvicorn ou Streamlit, ou les conteneurs `api` et `ui` : `docker compose stop api ui`, ou fermer le processus. |
| Q18 n'est pas en tête de E1 | Sans importance : sélectionner la ligne de Q18 à son rang, puis « Analyser ». |

## 5. Phrase de soutenance (Amine)

« Sur Q18, l'agent propose un index qui fait gagner 88 % du temps réel, sans rien modifier dans la base. Mais ce succès
vient d'une règle ajoutée après avoir vu Q18, pas de M2 : ses 3 index préférés avaient un gain nul. Notre plus grande
leçon est là : 7 sur 9 sur nos requêtes, 0 sur 3 sur des requêtes réelles. »

## 6. Répétition (critère de L4 et de l'issue #18)

À remplir après la répétition chronométrée, de `docker compose up -d db` au script `CREATE INDEX` :

| Date | Durée totale | Durée de E2 sur Q18 | Incidents |
|---|---|---|---|
| | | | |
