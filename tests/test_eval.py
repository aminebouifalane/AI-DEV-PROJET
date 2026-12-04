"""T14 : jeu de test (tests/eval/cases.yaml) et fonctions de eval.py, sans base."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

import eval as ev

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cases() -> list[dict]:
    return ev.load_cases()


def test_24_cas_12_lents_12_sains(cases):
    assert len(cases) == 24
    assert len({c["id"] for c in cases}) == 24
    assert Counter(c["groupe"] for c in cases) == {"lent": 12, "sain": 12}


def test_causes_attendues(cases):
    lents = [c for c in cases if c["groupe"] == "lent"]
    # au moins un cas lent par classe de défaut (décision du binôme)
    assert {c["cause_attendue"] for c in lents} == set(ev.CLASSES) - {"saine"}
    assert all(c["cause_attendue"] == "saine" for c in cases if c["groupe"] == "sain")


def test_cas_de_reference(cases):
    by_id = {c["id"]: c for c in cases}
    for q in ("q17", "q20"):
        assert by_id[q]["base"] == "tpch_sf01"
        assert by_id[q]["cause_attendue"] == "index_manquant"
        assert by_id[q]["index_attendu"] == {"table": "lineitem", "colonnes": ["l_partkey"]}
    assert by_id["q18"]["cause_attendue"] == "index_manquant"
    assert ev.CAS_CONTAMINE == "q18"
    # écartés par décision du binôme
    assert not {"q03", "q09", "q21"} & {c.get("requete") for c in cases if c["groupe"] == "lent"}


def test_chaque_cas_a_sql_base_et_controle(cases):
    for c in cases:
        assert c["sql"].strip().lower().startswith(("select", "with"))
        assert c["base"] in {"tpch", "tpch_sf01"}
        assert c["controle"]
        assert c["cause_attendue"] in ev.CLASSES


def test_index_matches():
    att = {"table": "lineitem", "colonnes": ["l_partkey"]}
    assert ev.index_matches({"table": "lineitem", "colonnes": ["l_partkey"]}, att)
    assert ev.index_matches({"table": "lineitem", "colonnes": ["l_partkey", "l_suppkey"]}, att)
    assert not ev.index_matches({"table": "lineitem", "colonnes": ["l_suppkey", "l_partkey"]}, att)
    assert not ev.index_matches({"table": "partsupp", "colonnes": ["l_partkey"]}, att)
    assert not ev.index_matches({"table": "lineitem", "colonnes": ["l_partkey"]}, None)


def _row(i, attendue, obtenue, groupe="lent", regles="saine", proposes=(), attendu=None):
    return {
        "id": i,
        "groupe": groupe,
        "cause_attendue": attendue,
        "cause": obtenue,
        "modele": "M1",
        "cause_regles": regles,
        "proposes": list(proposes),
        "index_attendu": attendu,
        "index_attendu_propose": False,
    }


def test_score_lents_seuil_et_sans_q18():
    rows = [_row(f"h{i:02}", "tri_disque", "tri_disque") for i in range(8)]
    rows += [_row("q18", "index_manquant", "index_manquant")]
    rows += [_row(f"x{i}", "tri_disque", "saine") for i in range(3)]
    s = ev.score_lents(rows)
    assert (s["cas"], s["corrects"], s["atteint"]) == (12, 9, True)
    assert (s["sans_q18"]["cas"], s["sans_q18"]["corrects"]) == (11, 8)
    rows[0]["cause"] = "saine"
    assert ev.score_lents(rows)["atteint"] is False


def test_score_sains_compte_les_propositions():
    rows = [
        _row("a", "saine", "saine", "sain"),
        _row("b", "saine", "index_manquant", "sain", proposes=[{"ddl": "X"}]),
    ]
    s = ev.score_sains(rows)
    assert (s["cas"], s["cause_saine"], s["cas_avec_index_propose"]) == (2, 1, 1)


def test_f3_metrics():
    f3 = [
        {"temps_ms_predit": 50.0, "bas_ms": 20.0, "haut_ms": 150.0, "temps_ms": 100.0},
        {"temps_ms_predit": 300.0, "bas_ms": 150.0, "haut_ms": 800.0, "temps_ms": 100.0},
        {"temps_ms_predit": 1.0, "bas_ms": 0.5, "haut_ms": 2.0, "temps_ms": None},
    ]
    m = ev.f3_metrics(f3)
    assert m["cas_mesures"] == 2
    assert m["erreur_relative_mediane"] == pytest.approx(1.25)
    assert m["part_a_un_facteur_2"] == 0.5
    assert m["couverture_fourchette"] == 0.5
    assert m["sous_estimations"] == 1


def test_model_indicators_recopies_sans_recalcul():
    m = ev.model_indicators()
    for name in ("m1", "m2", "m3"):
        src = json.loads((ROOT / "results" / f"{name}_metrics.json").read_text(encoding="utf-8"))
        assert m[name.upper()]["objectif_L1"] == src["objectif_L1"]
    assert m["M1"]["atteint"] is True
    assert m["M2"]["atteint"] is False  # T9 : objectifs non atteints, rapportés tels quels
    assert m["M3"]["atteint"] is True


def test_structure_changes():
    b = {
        "tpch": {
            "index": [["public", "a", "x"]],
            "pg_class": [["t", 1.0, 1]],
            "pg_stat_statements": {"n": 1},
        }
    }
    a = {"tpch": dict(b["tpch"], index=[["public", "a", "x"], ["public", "b", "y"]])}
    ch = ev.structure_changes(b, a)["tpch"]
    assert ch["index_ajoutes"] == [("public", "b", "y")]
    assert ch["pg_class_identique"] and ch["pg_stat_statements_identique"]


def test_metrics_versionne_si_present():
    """Après le passage : gain réel rempli par T16 depuis real_gains.json, jeu de test inchangé."""
    path = ROOT / "results" / "metrics.json"
    if not path.exists():
        pytest.skip("results/metrics.json pas encore produit")
    m = json.loads(path.read_text(encoding="utf-8"))
    assert m["jeu_de_test"]["sha256_lf"] == ev.sha256_lf(ev.CASES)
    g = m["agent"]["gain_temps_reel_median"]
    src = ROOT / g["source"]
    assert g["source"] == "results/real_gains.json" and g["sha256"] == ev.sha256_lf(src)
    principal = json.loads(src.read_text(encoding="utf-8"))["resultats"]["indicateur_principal"]
    assert g["valeur"] == principal["valeur_pct"] and g["atteint"] == (g["valeur"] >= 50.0)
    assert m["agent"]["modifications_de_structure"]["valeur"] == 0
    assert m["agent"]["modifications_de_structure"]["role_de_l_agent"] == ["readonly_user"]
