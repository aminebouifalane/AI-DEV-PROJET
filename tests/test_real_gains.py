"""T16 : calculs de scripts/real_gains.py et scripts/m1_error_tables.py, sans base."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import m1_error_tables as mt
from scripts import real_gains as rg

ROOT = Path(__file__).resolve().parents[1]


def _case(i, groupe, gains):
    props = [{"table": "t", "colonnes": [f"c{k}"], "gain_pct": g} for k, g in enumerate(gains)]
    return {"id": i, "groupe": groupe, "base": "tpch", "proposes": props}


def _row(cas, groupe, principal, gain, statut="ok"):
    return {"cas": cas, "groupe": groupe, "principal": principal, "index": "t (c)",
            "gain_hypopg_pct": 50.0, "gain_reel_pct": gain, "statut": statut}  # fmt: skip


def test_gain_pct():
    assert rg.gain_pct(200.0, 50.0) == 75.0
    assert rg.gain_pct(100.0, 150.0) == -50.0


def test_measure_list_order_and_selection():
    t14 = [
        _case("q17", "lent", [25.8, 99.2]),
        _case("h02", "lent", []),
        _case("q05s1", "sain", [23.3]),
        _case("q01s1", "sain", [40.0]),  # cas sain hors des 3 retenus
    ]
    cases = rg.measure_list(t14)
    assert [c["id"] for c in cases] == ["q17", "q05s1"]
    assert [p["gain_pct"] for p in cases[0]["proposes"]] == [99.2, 25.8]  # ordre de l'agent


def test_summarize_principal_median_and_complements():
    rows = [
        _row("a", "lent", True, 90.0), _row("a", "lent", False, 10.0),
        _row("b", "lent", True, 40.0), _row("c", "lent", True, 70.0),
        _row("d", "lent", True, 20.0), _row("d", "lent", False, None, "QueryCanceled"),
        _row("s", "sain", True, 30.0), _row("s", "sain", False, 5.0),
    ]  # fmt: skip
    s = rg.summarize(rows)
    p = s["indicateur_principal"]
    assert p["cas"] == 4 and p["valeur_pct"] == 55.0 and p["atteint"] is True
    assert s["complement_index_lents"] == {"index": 5, "valeur_pct": 40.0}
    assert s["complement_cas_sains"]["vrais_gains"] == 1
    assert s["non_mesures"] == ["d t (c)"]


def test_summarize_objective_not_reached():
    s = rg.summarize([_row("a", "lent", True, 49.9)])
    assert s["indicateur_principal"]["atteint"] is False


def test_reltuples_diff():
    before = {"tpch": {"pg_class": [["lineitem", 6001215.0, 110000], ["orders", 1.5e6, 25000]]}}
    after = {"tpch": {"pg_class": [["lineitem", 6001200.0, 110000], ["orders", 1.5e6, 25000]]}}
    (d,) = rg.reltuples_diff(before, after)
    assert d["relation"] == "lineitem" and d["reltuples_avant"] == 6001215.0


def test_update_metrics():
    metrics = {"agent": {"gain_temps_reel_median": {"valeur": None, "a_mesurer_par": "T16"}}}
    s = rg.summarize([_row("a", "lent", True, 80.0), _row("a", "lent", False, 20.0)])
    g = rg.update_metrics(metrics, s, "abc")["agent"]["gain_temps_reel_median"]
    assert g["valeur"] == 80.0 and g["atteint"] is True and "a_mesurer_par" not in g
    assert g["complement_8_index_pct"] == 50.0 and g["sha256"] == "abc"


def test_definition_frozen_in_results():
    """La définition commitée avant la mesure est toujours présente et inchangée sur l'essentiel."""
    doc = json.loads((ROOT / "results" / "real_gains.json").read_text(encoding="utf-8"))
    d = doc["definition"]
    assert "4 cas lents" in d["indicateur_principal_L1"]
    assert "recommande en premier" in d["indicateur_principal_L1"]
    assert d["objectif_L1_pct"] == 50.0


@pytest.mark.parametrize("key", ["m1", "m1_est", "regles"])
def test_m1_tables_match_source(key):
    metrics = json.loads((ROOT / "results" / "m1_metrics.json").read_text(encoding="utf-8"))
    name = dict(mt.METHODS)[key]
    rows = [r for r in mt.confusion_rows(metrics) if r["methode"] == name]
    conf = metrics[key]["gabarits_mis_de_cote"]["confusion"]
    assert len(rows) == 36
    assert sum(r["n"] for r in rows) == sum(map(sum, conf["matrice"])) == 815


def test_m1_importances_sorted():
    metrics = json.loads((ROOT / "results" / "m1_metrics.json").read_text(encoding="utf-8"))
    rows = mt.importance_rows(metrics)
    assert len(rows) == 25 and rows[0]["variable"] == "est_func_in_filter"
    gains = [r["gain_normalise"] for r in rows]
    assert gains == sorted(gains, reverse=True)
