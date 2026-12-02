"""T5 : gabarits de D1 et contrôle des étiquettes (sans base de données)."""

import random
from collections import Counter

import pytest
import sqlglot

from scripts.d1_templates import BY_ID, CLASSES, FC, IM, JI, ME, TD, TEMPLATES, S
from scripts.generate_d1 import check_label, targets
from src.features import FUNC_IN_FILTER


def test_30_gabarits_identifiants_uniques():
    assert [t.id for t in TEMPLATES] == [f"t{i:02d}" for i in range(1, 31)]


def test_chaque_classe_a_au_moins_6_gabarits():
    counts = Counter(label for t in TEMPLATES for label in t.classes)
    assert set(counts) == set(CLASSES)
    assert all(t.classes <= set(CLASSES) for t in TEMPLATES)
    # t17 (proche de Q3) est mal estimée même sans défaut : pas de « saine » (pilote).
    assert [t.id for t in TEMPLATES if S not in t.classes] == ["t17"]
    assert IM not in BY_ID["t13"].classes  # la clé primaire de partsupp remplace le balayage
    assert min(counts.values()) >= 6, counts


def test_6_gabarits_de_test_couvrant_les_6_classes():
    test = [t for t in TEMPLATES if t.test]
    assert [t.id for t in test] == ["t05", "t11", "t14", "t19", "t21", "t23"]
    assert set().union(*(t.classes for t in test)) == set(CLASSES)


def test_variantes_coherentes():
    for t in TEMPLATES:
        assert set(t.im_drop) <= set(t.indexes) and set(t.ji_drop) <= set(t.indexes), t.id
        if IM in t.classes:
            assert t.im_drop and t.im_target, t.id
        if JI in t.classes:
            assert t.ji_drop, t.id
        if FC in t.classes:
            assert t.fc_sql and t.fc_target and FUNC_IN_FILTER.search(t.fc_sql), t.id
        if ME in t.classes:
            assert t.me_sql or t.me_columns or t.id in {"t08", "t14"}, t.id
        assert not set(t.im_drop) & set(t.indexes_for(IM)), t.id
        assert not set(t.ji_drop) & set(t.indexes_for(JI)), t.id
        assert t.indexes_for(S) == t.indexes_for(FC) == t.indexes_for(TD) == t.indexes, t.id


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_requetes_rendues_et_analysables(template):
    for label in template.classes:
        for scale in (0.1, 1):
            sql = template.render(label, random.Random(0), scale)
            assert "{" not in sql and "}" not in sql, sql
            assert "%%" not in sql
            sqlglot.parse_one(sql, dialect="postgres")
            assert template.render(label, random.Random(0), scale) == sql  # graine fixe


def test_objectifs_par_classe():
    goal = targets(pilot=False, per_class=550, scales=[0.1, 1])
    cells = Counter(label for t in TEMPLATES for label in t.classes)
    for label, (n, max_attempts) in goal.items():
        assert n * cells[label] * 2 >= 550 and max_attempts == 3 * n


def _plan(node: dict) -> list:
    return [{"Plan": node, "Execution Time": 1.0}]


SEQ = {"Node Type": "Seq Scan", "Relation Name": "lineitem", "Filter": "(l_partkey = 1)",
       "Plan Rows": 30, "Actual Rows": 30, "Actual Loops": 1}  # fmt: skip
T01 = TEMPLATES[0]


def test_controle_saine_et_index_manquant():
    assert check_label(S, _plan(SEQ), T01)[0]
    assert check_label(IM, _plan(SEQ), T01)[0]
    idx = {**SEQ, "Node Type": "Index Scan"}
    assert not check_label(IM, _plan(idx), T01)[0]


def test_controle_fonction_colonne():
    assert not check_label(FC, _plan(SEQ), T01)[0]
    fc = {**SEQ, "Filter": "(COALESCE(l_partkey, 0) = 1)"}
    assert check_label(FC, _plan(fc), T01)[0]


def test_controle_tri_disque():
    sort = {"Node Type": "Sort", "Sort Space Type": "Disk", "Sort Method": "external merge",
            "Plan Rows": 10, "Actual Rows": 10, "Actual Loops": 1, "Plans": [SEQ]}  # fmt: skip
    assert check_label(TD, _plan(sort), T01)[0]
    assert not check_label(S, _plan(sort), T01)[0]
    assert not check_label(TD, _plan({**sort, "Sort Space Type": "Memory",
                                      "Sort Method": "quicksort"}), T01)[0]  # fmt: skip


def test_controle_jointure_inadaptee():
    inner = {**SEQ, "Parent Relationship": "Inner", "Actual Rows": 1000, "Actual Loops": 500}
    nl = {"Node Type": "Nested Loop", "Join Filter": "(a = b)", "Plan Rows": 10,
          "Actual Rows": 10, "Actual Loops": 1,
          "Plans": [{**SEQ, "Parent Relationship": "Outer"}, inner]}  # fmt: skip
    assert check_label(JI, _plan(nl), T01)[0]
    assert not check_label(S, _plan(nl), T01)[0]
    param = {**nl, "Plans": [nl["Plans"][0], {**inner, "Node Type": "Index Scan"}]}
    param.pop("Join Filter")
    assert not check_label(JI, _plan(param), T01)[0]


def test_controle_mauvaise_estimation():
    assert not check_label(ME, _plan(SEQ), T01)[0]
    assert check_label(ME, _plan({**SEQ, "Plan Rows": 7500, "Actual Rows": 30}), T01)[0]
    assert not check_label(S, _plan({**SEQ, "Plan Rows": 7500, "Actual Rows": 30}), T01)[0]
    # petits nombres : un écart de 1 à 20 lignes n'est pas retenu
    assert not check_label(ME, _plan({**SEQ, "Plan Rows": 1, "Actual Rows": 20}), T01)[0]


def test_etat_des_plans_gardes():
    from scripts.generate_d1 import State

    rows = [
        {"plan_id": "t01_sf01_saine_000", "sql": "select 1", "scale": "0.1",
         "template_id": "t01", "label": S},
        {"plan_id": "t01_sf1_saine_000", "sql": "select 2", "scale": "1",
         "template_id": "t01", "label": S},
    ]  # fmt: skip
    state = State(rows)
    assert state.used_sql == {"select 1", "select 2"}
    assert state.cells[(0.1, "t01", S)] == 1 and state.per_label()[S] == 2


@pytest.mark.parametrize("tid", ["t08", "t21"])
def test_assez_de_requetes_distinctes(tid):
    """Unicité des requêtes dans D1 : les petits gabarits doivent offrir assez de tirages."""
    template = BY_ID[tid]
    rng = random.Random(0)
    distinct = {template.render(S, rng, 1) for _ in range(400)}
    assert len(distinct) >= 200
