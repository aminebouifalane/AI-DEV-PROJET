"""T17 : contrôles de scripts/check_demo.py, sans base ni Docker."""

from __future__ import annotations

import socket

from scripts import check_demo as cd


def test_health():
    assert cd.check_health("healthy\n").ok
    assert not cd.check_health("starting").ok
    assert "absent" in cd.check_health("").detail


def test_autres_conteneurs_signales_avec_commande_sans_arret():
    c = cd.check_containers(["agent_db_postgres", "tp_cdc-mysql-1", "agent_db_api", ""])
    assert not c.ok
    assert "docker stop agent_db_api tp_cdc-mysql-1" in c.detail
    assert cd.check_containers(["agent_db_postgres"]).ok
    assert cd.check_containers([]).ok


def test_db_url():
    assert cd.check_db_url("postgresql://readonly_user:x@127.0.0.1:5432/tpch").ok
    loc = cd.check_db_url("postgresql://readonly_user:x@localhost:5432/tpch")
    assert not loc.ok and "127.0.0.1" in loc.detail
    assert not cd.check_db_url("postgresql://postgres:x@127.0.0.1:5432/tpch").ok
    assert not cd.check_db_url(None).ok


def test_ports():
    assert cd.check_ports({8000: True, 8501: True}).ok
    c = cd.check_ports({8000: False, 8501: True})
    assert not c.ok and "8000" in c.detail and "8501" not in c.detail


def test_port_free_detecte_un_port_occupe():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not cd.port_free(s.getsockname()[1])


def test_pk_only():
    assert cd.check_pk_only({"tpch": [], "tpch_sf01": []}).ok
    assert not cd.check_pk_only({"tpch": ["lineitem_l_partkey_idx"], "tpch_sf01": []}).ok


def test_q18_rank():
    top = [(11, 0.189), (22, 0.091)]
    assert cd.q18_rank(top, 22) == (2, 0.091)
    assert cd.q18_rank(top, 33) is None
    assert cd.q18_rank(top, None) is None


def test_pgss():
    c = cd.check_pgss(160, (1, 0.189))
    assert c.ok and "rang 1" in c.detail and "18,9 %" in c.detail
    assert "run_workload" in cd.check_pgss(0, None).detail
    assert not cd.check_pgss(160, None).ok


def test_q18_queryid_lu_dans_queries_jsonl():
    assert isinstance(cd.q18_queryid(), int)
    assert cd.q18_queryid(db="inconnue") is None


def test_options_admin_hors_pg_stat_statements():
    assert "pg_stat_statements.track=none" in cd.ADMIN_OPTIONS
    assert "track_utility=off" in cd.ADMIN_OPTIONS
