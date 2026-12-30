"""Canonical gap vs rival — tracked only; gap_pp in percentage points."""

from aeo.disambiguation import owned_domain
from aeo.rival_gap import rival_gap_from_counts


def test_rival_gap_ignores_youtube_picks_upwork():
    """YouTube 14.7% + Upwork 1.0% + Acme 3.0% → rival=upwork, gap=+2.0 pp."""
    by_domain = {
        owned_domain(): 30,
        "youtube.com": 147,
        "upwork.com": 10,
        "filler.example": 813,  # pad universe to 1000
    }
    assert sum(by_domain.values()) == 1000

    # YouTube is not eligible; only real competitors are.
    info = rival_gap_from_counts(
        by_domain,
        eligible_rivals={"upwork.com"},
    )
    assert info["rival_domain"] == "upwork.com"
    assert abs(info["rival_share"] - 0.01) < 1e-9
    assert abs(info["brand_share"] - 0.03) < 1e-9
    assert abs(info["gap_pp"] - 2.0) < 1e-9  # +2.0 pp (not fraction 0.02)
    assert -100 <= info["gap_pp"] <= 100


def test_rival_gap_youtube_eligible_still_excluded_by_caller():
    """Even if youtube appears in counts, empty/other eligible set must not pick it."""
    by_domain = {
        owned_domain(): 30,
        "youtube.com": 147,
        "upwork.com": 10,
    }
    # Misconfigured caller that includes youtube → still document that function
    # picks max among eligible only (caller must filter via load_eligible_rival_domains).
    info = rival_gap_from_counts(
        by_domain,
        eligible_rivals={"youtube.com", "upwork.com"},
    )
    # Pure counts helper trusts eligible_rivals; eligibility filtering is load_eligible_*.
    assert info["rival_domain"] == "youtube.com"

    info2 = rival_gap_from_counts(by_domain, eligible_rivals={"upwork.com"})
    assert info2["rival_domain"] == "upwork.com"
    assert info2["gap_pp"] is not None and info2["gap_pp"] > 0


def test_rival_gap_null_when_no_eligible_rival():
    """No tracked rival with citations → rival_domain and gap_pp null (hide in UI)."""
    by_domain = {
        owned_domain(): 30,
        "ibm.com": 22,  # discovered-only universe — not in eligible
        "other.com": 48,
    }
    info = rival_gap_from_counts(by_domain, eligible_rivals=set())
    assert info["rival_domain"] is None
    assert info["gap_pp"] is None
    assert abs(info["brand_share"] - 0.3) < 1e-9


def test_load_eligible_rival_domains_tracked_only(tmp_path, monkeypatch):
    from aeo.db import db_session, execute, init_db, migrate_db
    from aeo.rival_gap import load_eligible_rival_domains
    from aeo.settings import clear_settings_cache

    monkeypatch.setenv("DB_PATH", str(tmp_path / "rival.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_settings_cache()
    init_db()
    migrate_db()
    with db_session() as conn:
        for domain, status in (
            ("upwork.com", "tracked"),
            ("ibm.com", "discovered"),
            ("youtube.com", "tracked"),  # platform — filtered by source type
        ):
            execute(
                conn,
                """
                INSERT INTO competitors (market_id, domain, name, status, first_seen, last_seen)
                VALUES ('es', ?, ?, ?, '2026-01-01', '2026-01-01')
                ON CONFLICT(market_id, domain) DO UPDATE SET status = excluded.status
                """,
                (domain, domain, status),
            )
        eligible = load_eligible_rival_domains(conn)
    assert "upwork.com" in eligible
    assert "ibm.com" not in eligible
    assert "youtube.com" not in eligible
    clear_settings_cache()


def test_sov_wrapper_matches_rival_gap_module():
    from aeo.sov import rival_gap_detail_from_counts

    by_domain = {
        owned_domain(): 30,
        "youtube.com": 147,
        "upwork.com": 10,
        "other.com": 813,
    }
    a = rival_gap_from_counts(by_domain, eligible_rivals={"upwork.com"})
    b = rival_gap_detail_from_counts(by_domain, eligible_rivals={"upwork.com"})
    assert a == b
    assert b["rival_domain"] == "upwork.com"
    assert abs(b["gap_pp"] - 2.0) < 1e-9
