---
marp: true
paginate: true
title: Agent de gestion de base de données (projet n° 11)
footer: "Projet n° 11 · Amine Bouifalane, Wissal Faquih · EMSI IA-DEV · décembre 2026"
style: |
  section { font-size: 24px; }
  table { font-size: 20px; }
  .source { font-size: 15px; color: #666; }
  section.dense { font-size: 20px; }
  section.dense table { font-size: 18px; }
  section.dense .source { font-size: 13px; }
---

# Agent de gestion de base de données

**Un agent qui propose des index PostgreSQL, sans jamais modifier la base**

Amine Bouifalane · Wissal Faquih
Projet n° 11 · IA-DEV, EMSI, 5e année IA & Big Data

<span class="source">Chaque chiffre de ce diaporama vient d'un fichier versionné du dépôt, cité en bas de diapositive.</span>

---

## 1. Problème

- Les lenteurs d'une application viennent souvent de **quelques requêtes SQL** mal écrites ou privées d'index.
- Aujourd'hui, le développeur doit :
  1. repérer ces requêtes dans `pg_stat_statements` ;
  2. lire un plan `EXPLAIN ANALYZE` de plusieurs centaines de lignes ;
  3. deviner quel index créer, puis le tester.
- **Notre agent** : repère les requêtes coûteuses (F1), explique la cause (F1), propose un index vérifié (F2), estime le temps d'une requête sans l'exécuter (F3).
- **Contrainte** : aucun LLM ni modèle pré-entraîné. Trois modèles entraînés par nous.

<span class="source">Source : L1 (`docs/semaine1/1-descriptif.md`), sections 1.1 à 1.4.</span>

---

## 2. Architecture

```
Streamlit (E1, E2, E3, Modèles) ──HTTP──▶ FastAPI ──▶ Agent LangGraph (graphe d'états, sans LLM)
   aucune connexion à la base               │          plan → caractéristiques → M1 → candidats
                                            │          → M2 → vérification HypoPG → gabarits FR
                                            ▼
                    PostgreSQL 16 + pg_stat_statements + HypoPG  (rôle readonly_user)
```

- **Lecture seule à deux niveaux** : transactions en lecture seule et droits du rôle (aucun `CREATE`).
- **HypoPG** : index hypothétique, coût estimé avant / après, **aucune écriture**.
- Docker Compose (3 services), GitHub Actions (ruff, pytest contre l'image de la base, non-régression de M1).

<span class="source">Sources : L1, 1.5 ; PR #53 (agent), #54 (API), #55 (interface), #56 (Docker, CI).</span>

---

## 3. Données

| Jeu | Contenu | Usage |
|---|---|---|
| Base | TPC-H générée par `dbgen`, SF 0,1 et SF 1, clés primaires seules | base analysée |
| **D1** | **3 388 plans**, 30 gabarits, 6 classes de défauts introduits (2 573 en entraînement, 815 sur 6 gabarits mis de côté) | M1, M1-est, M3 |
| **D2** | 20 700 paires (requête, index candidat) avec gain HypoPG | M2 |
| Confirmation | **50 index créés réellement** : écart médian HypoPG / coût réel 0,14 point, HypoPG / temps réel 19,45 points | contrôle de D2 |
| Jeu de test | **24 cas** figés avant tout passage (12 lents, 12 sains) | agent |

- Validation `GroupKFold` **par gabarit** : on évalue sur des gabarits jamais vus.

<span class="source">Sources : `results/m1_metrics.json` (`effectifs`) ; `results/d2_confirmation.json` (`tous`) ; `results/metrics.json` (`jeu_de_test`) ; D2 : PR #47.</span>

---

## 4. Modèles

| Modèle | Rôle | Entrées | Algorithme |
|---|---|---|---|
| **M1** | Cause parmi 6 classes | plan exécuté (`est_*` + `act_*`) | LightGBM |
| **M1-est** | Même cause, sans exécution | plan estimé (`est_*` seules) | LightGBM |
| **M2** | Gain d'un index candidat (%) | statistiques de la colonne et du plan | LightGBM (régression) |
| **M3** | Temps d'exécution (log) | plan estimé (`est_*` seules) | LightGBM (régression) |

- **Pas de fuite** : M1-est et M3 n'utilisent que ce qui est connu **avant** l'exécution.
- 6 classes : `index_manquant`, `tri_disque`, `jointure_inadaptee`, `mauvaise_estimation`, `fonction_colonne`, `saine`.
- Graine fixe (42) : deux entraînements donnent des fichiers identiques.

<span class="source">Sources : `docs/models/` ; `results/m1_metrics.json`, `m2_metrics.json`, `m3_metrics.json`.</span>

---

## 5. Démonstration

1. **E1** : top 10 de `pg_stat_statements`, cause estimée sans exécution.
2. **E2 sur Q18** : cause, candidats de M2 rejetés par HypoPG, index proposé, script `CREATE INDEX`.
3. **E3 sur Q17** : estimation sans exécution, marquée « non fiable ».
4. **Page Modèles** : réussites et échec de M2.

<span class="source">Scénario minuté : `docs/demo.md`.</span>

---

## 6. Résultats face aux objectifs de L1

| Élément | Indicateur | Objectif | Mesuré | |
|---|---|---|---|---|
| M1 | F1 macro, 6 gabarits mis de côté | ≥ 0,85 et > règles | **0,933** (règles 0,706) | ✅ |
| M2 | Top-1 ; Spearman | ≥ 0,70 ; ≥ 0,7 | **0,388 ; 0,590** | ❌ |
| M3 | R² (log du temps) ; erreur relative médiane | ≥ 0,7 ; ≤ 50 % | **0,793 ; 28,7 %** | ✅ |
| Agent | Cause correcte, 12 cas lents | ≥ 9 sur 12 | **7 sur 12** | ❌ |
| Agent | Gain de temps réel médian | ≥ 50 % | **91,8 %** (4 cas) | ✅ |
| Agent | Modifications de structure | 0 | **0** | ✅ |

**4 objectifs atteints sur 6.** M2 fait moins bien qu'une règle simple de DBA (top-1 0,420).

<span class="source">Source : `results/metrics.json` (`modeles`, `agent`) ; gain réel recopié de `results/real_gains.json`.</span>

---

## 7. Q18 : un succès à nuancer

- Cause M1 : `jointure_inadaptee` (0,981).
- **Les 3 index préférés de M2 ont un gain vérifié de 0 %** : HypoPG les rejette.
- Index proposé `lineitem (l_orderkey, l_quantity)` : gain HypoPG **43,9 %** (coût 672 597 → 377 554), gain réel **88,2 %** (21 253 ms → 2 510 ms).
- **Mais** : cet index vient d'une règle « clé de `GROUP BY` + colonne agrégée » **conçue après avoir vu Q18**. Q18 montre que la chaîne fonctionne ; il ne prouve ni la valeur de M2 ni celle de la règle.

<span class="source">Sources : `results/t10_q18.json` (`recommandation`) ; `results/real_gains.csv` (ligne Q18 : temps avant / après, gain réel).</span>

---

<!-- _class: dense -->

## 8. Ce que nous avons appris

| | Cause correcte (M1) |
|---|---|
| Requêtes écrites par nous (h01 à h09) | **7 sur 9** |
| Requêtes TPC-H réelles (Q17, Q18, Q20) | **0 sur 3** |

- Les 3 requêtes réelles sont prédites `jointure_inadaptee`, **avec une confiance de 0,97 à 1,00** : la confiance de M1 ne sert pas d'alarme.
- Nos défauts synthétiques sont **trop nets** : M1 généralise à d'autres gabarits **du même générateur**, pas à des requêtes réelles.
- Aucun plan de D1 ne contient de sous-requête corrélée (SubPlan) : Q17 et Q20 sont **hors domaine**.
- Nos règles simples trouvent 9 sur 12. Les mettre en priorité aurait atteint l'objectif, mais **cette piste a été trouvée en lisant le jeu de test** : nous ne l'avons pas appliquée.

<span class="source">Sources : `results/metrics.json` (`agent.cause_cas_lents` : `erreurs`, `regles_T4_second_avis`) ; `results/t14_cas.json` (`confiance`) ; `docs/t16-analyse-erreurs.md`, sections 3 et 5.</span>

---

<!-- _class: dense -->

## 9. Limites

- **Jeu de test petit** (12 cas lents, dont 9 écrits par nous) et désormais connu : une nouvelle version demande un nouveau jeu.
- **Gain réel sur 4 cas sur 12** (les 8 autres n'ont reçu aucune proposition), en cache chaud, sur une seule machine.
- **M3 sur les plans normaux** : R² 0,564, sous-estimation pour 39 requêtes sur 45 ; aucun temps au-delà de 9,9 s dans D1, donc l'alerte à 30 s ne s'est jamais déclenchée.
- **M2 oublie le bon index** : sur Q20, `lineitem (l_partkey)` n'est jamais vérifié. HypoPG empêche une proposition inutile, pas un oubli.
- `/recommend` synchrone (jusqu'à 120 s) ; CI sans TPC-H.

<span class="source">Sources : `results/metrics.json` ; `results/real_gains.json` ; `results/m3_workload_check.json` (`resume`, `requetes`) ; `results/m3_metrics.json` (`seuil_lenteur`).</span>

---

## 10. Pistes

1. **M2** : un modèle de classement par requête (LambdaRank) plutôt qu'une régression.
2. **D1** : des gabarits de jointure dont le défaut n'est pas la jointure, des plans avec SubPlan, des erreurs d'estimation par corrélation.
3. **Combinaison modèle / règles** : évaluer la priorité aux règles hors domaine sur un **nouveau** jeu de requêtes réelles, étiqueté avant tout passage.
4. **M3** : entraîner aussi sur des plans aux réglages normaux et sur des requêtes de plus de 10 s.

**L'agent propose, l'humain applique : 0 modification de structure.**

<span class="source">Source : `docs/rapport.md`, section 8.</span>
