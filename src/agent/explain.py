"""T10 : gabarits d'explication en français (livrable 1, F1 : 3 à 5 lignes, chiffres du plan).

Aucun modèle de langage : chaque phrase est un gabarit rempli avec la prédiction et les
caractéristiques du plan. Les valeurs mesurées (act_*) ne sont citées que si le plan a été exécuté.
"""

from __future__ import annotations

MAX_LIGNES = 5

CAUSES = {
    "index_manquant": "index manquant",
    "tri_disque": "tri sur disque",
    "jointure_inadaptee": "jointure inadaptée",
    "mauvaise_estimation": "mauvaise estimation des statistiques",
    "fonction_colonne": "fonction sur une colonne filtrée",
    "saine": "requête saine",
}

LIBELLES = {
    "est_total_cost": "coût total estimé",
    "est_plan_rows": "lignes estimées en sortie",
    "est_n_nodes": "nombre de nœuds du plan",
    "est_n_seq_scan": "balayages séquentiels",
    "est_n_index_scan": "parcours d'index",
    "est_n_nested_loop": "boucles imbriquées",
    "est_n_join": "jointures",
    "est_n_sort": "tris",
    "est_has_subplan": "sous-requête (SubPlan)",
    "est_max_seq_scan_cost_share": "part du coût du plus gros balayage séquentiel",
    "est_func_in_filter": "fonction dans un filtre",
    "est_n_hash_merge_join": "jointures par hachage ou fusion",
    "est_max_nl_outer_rows": "lignes prévues côté extérieur d'une boucle imbriquée",
    "est_max_sort_bytes": "volume à trier prévu (octets)",
    "est_max_depth": "profondeur du plan",
    "act_exec_time_ms": "temps d'exécution (ms)",
    "act_max_seq_scan_rows_read": "lignes lues par le plus gros balayage séquentiel",
    "act_top_seq_scan_removed_ratio": "part des lignes rejetées par le filtre",
    "act_sort_disk_kb": "tri écrit sur disque (Ko)",
    "act_shared_read_blks": "blocs lus sur disque",
    "act_max_est_error": "écart maximal estimé / réel (facteur)",
    "act_max_inner_loops": "répétitions du côté interne",
    "act_max_hash_batches": "lots de la table de hachage",
    "act_root_est_error": "écart estimé / réel à la racine (facteur)",
    "act_shared_hit_ratio": "part des blocs trouvés en mémoire",
}

CONSEILS = {
    "mauvaise_estimation": "Conseil : mettre à jour les statistiques (ANALYZE) des tables "
    "concernées ; l'agent ne le fait pas lui-même.",
    "fonction_colonne": "Conseil : réécrire la condition sans fonction sur la colonne, ou "
    "envisager un index sur l'expression (décision humaine, hors périmètre de l'agent).",
    "saine": "Rien à corriger : aucune recommandation.",
}


def fr(x: float | None, dec: int = 0) -> str:
    """Nombre au format français : espace pour les milliers, virgule décimale."""
    if x is None:
        return "?"
    s = f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def pct(x: float, dec: int = 0) -> str:
    return f"{fr(x * 100, dec)} %"


def _valeur(var: str, v: float) -> str:
    if var in {"est_max_seq_scan_cost_share", "act_top_seq_scan_removed_ratio",
               "act_shared_hit_ratio"}:  # fmt: skip
        return pct(v)
    if var in {"act_max_est_error", "act_root_est_error"}:
        return fr(v, 1)
    return fr(v)


def ligne_chiffres(cause: str, f: dict, executed: bool) -> str:
    g = f.get
    if cause == "index_manquant":
        if executed:
            rows = fr(g("act_max_seq_scan_rows_read"))
            removed = pct(g("act_top_seq_scan_removed_ratio", 0.0))
            return (
                f"Le plus gros balayage séquentiel lit {rows} lignes "
                f"et en rejette {removed} par le filtre."
            )
        return (
            f"Un balayage séquentiel représente {pct(g('est_max_seq_scan_cost_share', 0.0))} "
            "du coût estimé du plan."
        )
    if cause == "tri_disque":
        if executed and g("act_sort_disk_kb", 0.0) > 0:
            kb = fr(g("act_sort_disk_kb"))
            return f"Le tri a écrit {kb} Ko sur disque : il n'a pas tenu en mémoire."
        return f"Le plus gros tri prévu porte sur {fr(g('est_max_sort_bytes', 0.0) / 1e6, 1)} Mo."
    if cause == "jointure_inadaptee":
        outer = fr(g("est_max_nl_outer_rows", 0.0))
        if executed:
            return (
                f"Boucle imbriquée : côté interne exécuté {fr(g('act_max_inner_loops'))} fois ; "
                f"{outer} lignes prévues côté extérieur."
            )
        return f"Boucle imbriquée avec {outer} lignes prévues côté extérieur."
    if cause == "mauvaise_estimation":
        if executed:
            return (
                "Le nombre de lignes est mal estimé par l'optimiseur "
                f"(écart d'un facteur {fr(g('act_max_est_error'), 1)})."
            )
        return "L'écart entre lignes estimées et réelles ne peut pas être vérifié sans exécution."
    if cause == "fonction_colonne":
        return (
            "Une fonction est appliquée à une colonne filtrée lue par balayage séquentiel : "
            "un index B-tree sur la colonne brute ne peut pas servir."
        )
    temps = f"{fr(g('act_exec_time_ms'))} ms, " if executed else ""
    return f"Aucun signal de lenteur dominant ({temps}coût estimé {fr(g('est_total_cost'))})."


def ligne_decisives(decisives: list[dict]) -> str:
    if not decisives:
        return "Aucune caractéristique ne pousse nettement vers cette cause."
    parts = [f"{LIBELLES.get(d['variable'], d['variable'])} = {_valeur(d['variable'], d['valeur'])}"
             for d in decisives]  # fmt: skip
    return "Caractéristiques qui ont le plus pesé : " + " ; ".join(parts) + "."


def ligne_recommandation(diag: dict, reco: dict | None) -> str:
    if not diag["recherche_index"]:
        return CONSEILS.get(diag["cause"], "Aucune recommandation d'index.")
    if reco is None or not reco["proposes"]:
        n = len(reco["verifies"]) if reco else 0
        return (
            f"Aucun index vérifié ({n} testés par HypoPG) ne dépasse "
            f"{fr(reco['seuil_gain_pct'] if reco else 20)} % de gain : aucune proposition."
        )
    best = reco["proposes"][0]
    return (
        f"Index proposé : {best['ddl']} Gain vérifié par HypoPG : {fr(best['gain_pct'], 1)} % "
        f"(coût estimé {fr(best['cout_avant'])} → {fr(best['cout_apres'])})."
    )


def explication(diag: dict, features: dict, executed: bool, reco: dict | None) -> list[str]:
    """3 à 5 lignes : cause et confiance, chiffres, caractéristiques décisives, recommandation,
    puis une note (hors domaine en priorité, sinon second avis des règles s'il diffère)."""
    lignes = [
        f"Cause {'prédite' if executed else 'estimée sans exécution'} : "
        f"{CAUSES[diag['cause']]} (confiance {pct(diag['confiance'])}, {diag['modele']}).",
        ligne_chiffres(diag["cause"], features, executed),
        ligne_decisives(diag["decisives"]),
        ligne_recommandation(diag, reco),
    ]
    if diag["hors_domaine"]:
        lignes.append(f"Attention : {diag['hors_domaine']}.")
    elif diag["regles"]["cause"] != diag["cause"]:
        lignes.append(
            f"Second avis (règles) : {CAUSES[diag['regles']['cause']]}, "
            f"{diag['regles']['justification']}."
        )
    return lignes[:MAX_LIGNES]
