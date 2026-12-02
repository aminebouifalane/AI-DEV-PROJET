"""Diagnostic par règles (T4) : la méthode de référence à laquelle M1 sera comparé (T7).

Une règle par classe, évaluées dans un ordre fixe ; la première qui s'applique donne la cause.
Chaque règle renvoie aussi une justification chiffrée, en français.
Les seuils sont choisis à la main : c'est précisément ce que le modèle M1 doit améliorer.
"""

from __future__ import annotations

from collections.abc import Callable

CLASSES = [
    "index_manquant",
    "tri_disque",
    "jointure_inadaptee",
    "mauvaise_estimation",
    "fonction_colonne",
    "saine",
]

# Seuils (modifiables, à justifier dans le rapport).
SEQ_ROWS_MIN = 100_000  # balayage séquentiel « gros »
REMOVED_RATIO_MIN = 0.90  # part des lignes lues puis rejetées par le filtre
INNER_LOOPS_MIN = 1_000  # répétitions du côté interne d'une boucle imbriquée ou d'une sous-requête
EST_ERROR_MIN = 100.0  # facteur d'erreur entre lignes estimées et réelles


def _n(value: float | None) -> float:
    return 0.0 if value is None else float(value)


def _fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def r_tri_disque(f: dict) -> str | None:
    if _n(f.get("act_sort_disk_kb")) > 0:
        kb = _fmt(_n(f["act_sort_disk_kb"]))
        return f"tri sur disque : {kb} Ko écrits en fichiers temporaires"
    return None


def r_fonction_colonne(f: dict) -> str | None:
    if _n(f.get("est_func_in_filter")) and _n(f.get("est_n_seq_scan")):
        return "fonction appliquée à une colonne filtrée, lue par balayage séquentiel"
    return None


def r_jointure_inadaptee(f: dict) -> str | None:
    if (
        _n(f.get("est_n_nested_loop"))
        and not _n(f.get("est_has_subplan"))
        and _n(f.get("act_max_inner_loops")) >= INNER_LOOPS_MIN
    ):
        return f"boucle imbriquée : côté interne exécuté {_fmt(_n(f['act_max_inner_loops']))} fois"
    return None


def r_index_manquant(f: dict) -> str | None:
    rows = _n(f.get("act_max_seq_scan_rows_read"))
    ratio = _n(f.get("act_top_seq_scan_removed_ratio"))
    if rows >= SEQ_ROWS_MIN and ratio >= REMOVED_RATIO_MIN:
        return f"balayage séquentiel de {_fmt(rows)} lignes dont {ratio:.0%} rejetées par le filtre"
    if _n(f.get("est_has_subplan")) and _n(f.get("act_max_inner_loops")) >= INNER_LOOPS_MIN:
        return (
            "sous-requête corrélée exécutée "
            f"{_fmt(_n(f['act_max_inner_loops']))} fois sans index pour l'atteindre"
        )
    if f.get("act_exec_time_ms") is None and _n(f.get("est_max_seq_scan_cost_share")) >= 0.5:
        # Plan non exécuté : on ne dispose que de la part du coût estimé.
        share = _n(f["est_max_seq_scan_cost_share"])
        return f"balayage séquentiel représentant {share:.0%} du coût estimé (plan non exécuté)"
    return None


def r_mauvaise_estimation(f: dict) -> str | None:
    err = _n(f.get("act_max_est_error"))
    if err >= EST_ERROR_MIN:
        return f"nombre de lignes mal estimé par l'optimiseur (écart d'un facteur {_fmt(err)})"
    return None


RULES: list[tuple[str, Callable[[dict], str | None]]] = [
    ("tri_disque", r_tri_disque),
    ("fonction_colonne", r_fonction_colonne),
    ("jointure_inadaptee", r_jointure_inadaptee),
    ("index_manquant", r_index_manquant),
    ("mauvaise_estimation", r_mauvaise_estimation),
]


def diagnose(features: dict) -> tuple[str, str]:
    """Renvoie (classe, justification). « saine » si aucune règle ne s'applique."""
    for label, rule in RULES:
        reason = rule(features)
        if reason:
            return label, reason
    return "saine", "aucun des signaux surveillés ne dépasse son seuil"
