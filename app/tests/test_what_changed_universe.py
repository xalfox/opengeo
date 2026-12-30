"""R5: what-changed / compare marks incomparable when universes differ >±15%."""

from aeo.sov import compare_period_kpis


def test_universe_mismatch_incomparable(monkeypatch):
    """W42-like (52 llm) vs W41-like (156 llm) → incomparable."""

    def fake_kpis(conn, **kwargs):
        week = kwargs.get("week")
        if week == "2026-W42":
            totals = {"serp_prompts": 50, "llm_responses": 52, "share_of_voice": 0.1}
        else:
            totals = {"serp_prompts": 150, "llm_responses": 156, "share_of_voice": 0.03}
        return {"totals": totals, "week": week}

    monkeypatch.setattr("aeo.sov.get_global_kpis", fake_kpis)
    monkeypatch.setattr(
        "aeo.sov._prompt_ids_for_period",
        lambda *a, **k: (set("abcdefghijklmnopqrstuvwxyz"), set()),
    )
    monkeypatch.setattr(
        "aeo.sov._subset_period_totals",
        lambda *a, **k: {"share_of_voice": 0.03},
    )
    monkeypatch.setattr(
        "aeo.sov.citation_counts_for_period",
        lambda *a, **k: {"citations": 0, "urls": 0},
    )

    class _Conn:
        # Ronda 7.1: compare_period_kpis consulta el rival canónico (F2) —
        # execute/fetch_one mínimos para el fake (respuesta vacía → sin gap
        # canónico, el resto sigue monkeypatcheado).
        def execute(self, sql, params=()):
            class _Cur:
                rowcount = 0

                def fetchall(self):
                    return []

            return _Cur()

        def fetch_one(self, sql, params=()):
            return {}

        def fetch_all(self, sql, params=()):
            return []

    out = compare_period_kpis(
        _Conn(), grain="week", current="2026-W42", previous="2026-W41"
    )
    # Ronda 6/7 (R5): mismatch >±15% no longer blanks deltas — confidence is
    # "weak", LFL is computed on the shared intersection (n_shared visible).
    assert out["confidence"] == "weak"
    assert out["compatible"] is True
    assert out.get("n_shared") is not None
    assert all(v is not None for v in (out.get("deltas") or {}).values())


def test_similar_universe_comparable(monkeypatch):
    def fake_kpis(conn, **kwargs):
        week = kwargs.get("week")
        totals = {
            "serp_prompts": 150,
            "llm_responses": 156,
            "share_of_voice": 0.03,
            "gap_vs_rival_pp": 2.0,
        }
        if week == "2026-W40":
            totals = {
                "serp_prompts": 148,
                "llm_responses": 150,
                "share_of_voice": 0.025,
                "gap_vs_rival_pp": 1.5,
            }
        return {"totals": totals, "week": week}

    monkeypatch.setattr("aeo.sov.get_global_kpis", fake_kpis)
    ids = set(f"p{i}" for i in range(40))
    monkeypatch.setattr(
        "aeo.sov._prompt_ids_for_period",
        lambda *a, **k: (ids, set()),
    )
    monkeypatch.setattr(
        "aeo.sov._subset_period_totals",
        lambda *a, **k: {"share_of_voice": 0.03, "gap_vs_rival_pp": 2.0},
    )
    monkeypatch.setattr(
        "aeo.sov.citation_counts_for_period",
        lambda *a, **k: {"own": 10, "universe": 100},
    )

    class _Conn:
        def execute(self, sql, params=()):
            class _Cur:
                rowcount = 0

                def fetchall(self):
                    return []

            return _Cur()

        def fetch_one(self, sql, params=()):
            return {}

        def fetch_all(self, sql, params=()):
            return []

    out = compare_period_kpis(
        _Conn(), grain="week", current="2026-W41", previous="2026-W40"
    )
    assert out["confidence"] in ("comparable", "weak")
    assert out["compatible"] is True
    assert out.get("universe_mismatch") is not True


def test_rewrite_conclusion_head_real_delta():
    """R5 (Ronda 7): el texto persistido con el delta viejo (−3,8 pp /
    comparable) se reescribe con el delta/confianza/n compartido reales y
    conserva la cola de movers."""
    from aeo.reports import _rewrite_conclusion_head

    item = {
        "metric_key": "llm_mention_rate",
        "conclusion": (
            "LLM mentions bajó -3.8 pp LFL vs 2026-W40 (confianza comparable). "
            "Prompts con mayores caídas: Angular (-2 pp); React (-1 pp)."
        ),
    }
    out = _rewrite_conclusion_head(
        item, "llm_mention_rate", -0.025641025641025605, "2026-W40", "weak", 158
    )
    assert "-2.56 pp LFL vs 2026-W40" in out
    assert "confianza weak" in out
    assert "n compartido 158" in out
    assert "-3.8 pp" not in out
    # se conserva la cola de movers del texto original
    assert "Prompts con mayores caídas" in out
    assert "Angular" in out
