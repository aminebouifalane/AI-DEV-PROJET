"""T16 : matrices de confusion et importances de M1, extraites de results/m1_metrics.json.

Aucun recalcul ni réentraînement : recopie des valeurs de T7 (gabarits mis de côté) dans
deux tableaux lisibles, avec la sha256 de la source en commentaire de tête.

    .venv/Scripts/python scripts/m1_error_tables.py
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results" / "m1_metrics.json"
CONFUSION = ROOT / "results" / "m1_confusion.csv"
IMPORTANCES = ROOT / "results" / "m1_importances.csv"
METHODS = (("m1", "M1"), ("m1_est", "M1-est"), ("regles", "règles T4"))


def confusion_rows(metrics: dict) -> list[dict]:
    rows = []
    for key, name in METHODS:
        conf = metrics[key]["gabarits_mis_de_cote"]["confusion"]
        labels = conf["lignes_vraies_colonnes_predites"]
        for true, line in zip(labels, conf["matrice"], strict=True):
            for pred, n in zip(labels, line, strict=True):
                rows.append({"methode": name, "vraie": true, "predite": pred, "n": n})
    return rows


def importance_rows(metrics: dict) -> list[dict]:
    imp = metrics["m1"]["importances"]
    gain = imp["modele"]["valeurs"]
    perm = imp["permutation_mis_de_cote"]["valeurs"]
    return [
        {"variable": v, "gain_normalise": gain[v], "permutation_baisse_f1": perm.get(v)}
        for v in sorted(gain, key=lambda v: -gain[v])
    ]


def write(path: Path, rows: list[dict], sha: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(f"# extrait de results/m1_metrics.json (sha256 {sha}), gabarits mis de côté\n")
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from eval import sha256_lf

    metrics = json.loads(SOURCE.read_text(encoding="utf-8"))
    sha = sha256_lf(SOURCE)
    write(CONFUSION, confusion_rows(metrics), sha)
    write(IMPORTANCES, importance_rows(metrics), sha)
    print(f"{CONFUSION.name}, {IMPORTANCES.name} écrits (source sha256 {sha[:12]}…)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
