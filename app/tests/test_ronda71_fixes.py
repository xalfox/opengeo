"""Ronda 7.1 — tests de las fixes F1/F2/F3/F4.

Corren sobre sqlite efímero (conftest F0: nunca la BD de prod).
"""

from __future__ import annotations


# ---------------------------------------------------------------- F4
def test_normalize_period_short_week():
    from aeo.canonical import _normalize_period_input

    assert _normalize_period_input("W41") == "2026-W41"
    assert _normalize_period_input("w41") == "2026-W41"
    assert _normalize_period_input("2026-w41") == "2026-W41"
    assert _normalize_period_input("2026W41") == "2026-W41"
    assert _normalize_period_input("  2026-W41 ") == "2026-W41"
    assert _normalize_period_input("2026-W04") == "2026-W04"


def test_normalize_period_passthrough_invalid():
    from aeo.canonical import _normalize_period_input

    assert _normalize_period_input("W99") == "W99"  # fuera de 1..53: sin tocar
    assert _normalize_period_input("2026-10") == "2026-10"  # mes tal cual
    assert _normalize_period_input("") == ""


# ---------------------------------------------------------------- F3
def test_by_type_counts_open_only(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "ops.db"))
    from aeo.db import init_db, db_session
    from aeo.opportunities import ensure_opportunities_table, opportunity_summary

    init_db()
    with db_session() as conn:
        ensure_opportunities_table(conn)
        conn.execute(
            "INSERT INTO opportunities (opportunity_id, prompt_id, engine, status,"
            " opportunity_type, source_run_id) VALUES (?,?,?,?,?,?)",
            ("o1", "p1", "chatgpt", "open", "cubrir_gap_rival", "2026-W41"),
        )
        for i in range(15):
            conn.execute(
                "INSERT INTO opportunities (opportunity_id, prompt_id, engine, status,"
                " opportunity_type, source_run_id) VALUES (?,?,?,?,?,?)",
                (f"o{i+2}", f"p{i+2}", "chatgpt", "dismissed", "cubrir_gap_rival", "2026-W41"),
            )
        summary = opportunity_summary(conn)
        # F3: chip = listado Abiertas → 1, no 16
        assert summary["by_type"].get("cubrir_gap_rival") == 1


def test_latest_run_resolves_canonical_week(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "runs.db"))
    from aeo.db import init_db, db_session
    from aeo.opportunities import resolve_opportunity_run_id

    init_db()
    with db_session() as conn:
        # run canónico cerrado + manual posterior SIN oportunidades
        conn.execute(
            "INSERT INTO runs (run_id, status, started_at, finished_at, mode)"
            " VALUES ('2026-W41','ok','2026-10-12T06:00:16+00:00','2026-10-16T11:12:16+00:00','all')"
        )
        conn.execute(
            "INSERT INTO runs (run_id, status, started_at, finished_at, mode)"
            " VALUES ('llm-manual-20261016-210418','ok','2026-10-16T21:04:18+00:00','2026-10-16T21:04:49+00:00','llm')"
        )
        # F3: el "último run" es la semana canónica, no el manual tardío
        assert resolve_opportunity_run_id(conn, latest_run=True) == "2026-W41"


# ---------------------------------------------------------------- F2
def test_canonical_gap_rival_default_upwork(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "gap.db"))
    from aeo.db import init_db, db_session
    from aeo.sov import canonical_gap_rival

    init_db()
    with db_session() as conn:
        conn.execute("DELETE FROM competitors")
        conn.execute(
            "INSERT INTO competitors (domain, status) VALUES ('upwork.com','tracked')"
        )
        # F2: default upwork.com cuando está tracked
        assert canonical_gap_rival(conn) == "upwork.com"


def test_canonical_gap_rival_none_when_not_eligible(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "gap2.db"))
    from aeo.db import init_db, db_session
    from aeo.sov import canonical_gap_rival

    init_db()
    with db_session() as conn:
        conn.execute("DELETE FROM competitors")
        conn.execute(
            "INSERT INTO competitors (domain, status) VALUES ('rival.example','tracked')"
        )
        # upwork no está tracked → None (el compare conserva el comportamiento previo)
        assert canonical_gap_rival(conn) is None
