#!/usr/bin/env python3
"""QA checklist + 5-prompt smoke test for OpenGEO API."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
SMOKE_DB = Path(os.environ.get("SMOKE_DB_PATH", "/tmp/aeo-smoke.db"))
SMOKE_PROMPT_IDS = ["be_001", "da_002", "gl_003", "fe_001", "cy_002"]
API_PORT = os.environ.get("AEO_API_PORT", "8100")
API_BASE = os.environ.get("SMOKE_API_URL", f"http://127.0.0.1:{API_PORT}")


@dataclass
class Check:
    name: str
    status: str  # pass | fail | skip | warn
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = "", *, warn: bool = False) -> None:
        if warn:
            status = "warn"
        else:
            status = "pass" if ok else "fail"
        self.checks.append(Check(name, status, detail))

    def skip(self, name: str, detail: str) -> None:
        self.checks.append(Check(name, "skip", detail))

    def print_summary(self) -> int:
        icons = {"pass": "✓", "fail": "✗", "skip": "−", "warn": "!"}
        for c in self.checks:
            print(f"  [{icons[c.status]}] {c.name}: {c.detail or c.status}")
        fails = sum(1 for c in self.checks if c.status == "fail")
        print(f"\n{'=' * 50}")
        print(f"Result: {len(self.checks) - fails}/{len(self.checks)} passed, {fails} failed")
        return 1 if fails else 0


def run_cmd(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(cmd, cwd=cwd or ROOT, env=merged, capture_output=True, text=True)


def qa_static(report: Report) -> None:
    required = [
        ROOT / "docker-compose.yml",
        APP / "aeo" / "api.py",
        APP / "aeo" / "run.py",
        APP / "sql" / "schema.sql",
        APP / "config" / "prompts.yaml",
        APP / "config" / "denylist.yaml",
        ROOT / "web" / "src" / "App.tsx",
    ]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.exists()]
    report.add("File structure", not missing, ", ".join(missing) if missing else f"{len(required)} core files OK")

    r = run_cmd(["docker", "compose", "config", "-q"])
    report.add("docker compose config", r.returncode == 0, r.stderr.strip() or "valid")

    r = run_cmd([sys.executable, "-m", "compileall", "-q", "aeo"], cwd=APP)
    report.add("Python syntax (compileall)", r.returncode == 0, r.stderr.strip() or "OK")

    venv_py = APP / ".venv" / "bin" / "python"
    py = str(venv_py if venv_py.exists() else sys.executable)
    r = run_cmd([py, "-m", "pytest", "tests/", "-q"], cwd=APP, env={"DB_PATH": str(SMOKE_DB.with_suffix(".unit.db"))})
    report.add("Unit tests (pytest)", r.returncode == 0, (r.stdout + r.stderr).strip().split("\n")[-1])

    import yaml

    prompts = yaml.safe_load((APP / "config" / "prompts.yaml").read_text())
    n_prompts = sum(len(c.get("prompts") or []) for c in prompts.get("clusters") or [])
    n_clusters = len(prompts.get("clusters") or [])
    report.add("prompts.yaml seed", n_prompts >= 120 and n_clusters >= 12, f"{n_prompts} prompts, {n_clusters} clusters")

    ids = {p["id"] for c in prompts.get("clusters") or [] for p in c.get("prompts") or []}
    missing_smoke = [i for i in SMOKE_PROMPT_IDS if i not in ids]
    report.add("Smoke prompt IDs in YAML", not missing_smoke, ", ".join(SMOKE_PROMPT_IDS) if not missing_smoke else f"missing: {missing_smoke}")


def prepare_smoke_db(report: Report) -> None:
    if SMOKE_DB.exists():
        SMOKE_DB.unlink()

    venv_py = APP / ".venv" / "bin" / "python"
    py = str(venv_py if venv_py.exists() else sys.executable)
    env = {"DB_PATH": str(SMOKE_DB), "PYTHONPATH": str(APP)}

    for cmd in [
        [py, "-m", "aeo.db", "--init"],
        [py, "-m", "aeo.prompts", "import"],
    ]:
        r = run_cmd(cmd, cwd=APP, env=env)
        if r.returncode != 0:
            report.add("Smoke DB setup", False, r.stderr.strip() or r.stdout.strip())
            return

    report.add("Smoke DB setup", True, str(SMOKE_DB))


def run_live_ingestion(report: Report) -> None:
    sys.path.insert(0, str(APP))
    from aeo.settings import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    has_creds = bool(settings.dataforseo_login and settings.dataforseo_password)

    if not has_creds:
        report.skip("Live DataForSEO ingestion", "DATAFORSEO_LOGIN/PASSWORD not set — seeding fixtures")
        seed_fixture_results(report)
        return

    if os.environ.get("SMOKE_SKIP_LIVE") == "1":
        report.skip("Live DataForSEO ingestion", "SMOKE_SKIP_LIVE=1")
        seed_fixture_results(report)
        return

    venv_py = APP / ".venv" / "bin" / "python"
    py = str(venv_py if venv_py.exists() else sys.executable)
    env = {
        "DB_PATH": str(SMOKE_DB),
        "PYTHONPATH": str(APP),
        "WEEKLY_BUDGET_EUR": "15",
    }
    print("\n  → Live ingestion (5 prompts, ~$0.20-0.35 est.)...")
    r = run_cmd([py, "-m", "aeo.run", "--smoke", "--force"], cwd=APP, env=env)
    output = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0 and "Run" in output and "completed" in output
    detail = " | ".join(output.split("\n")[-3:])
    report.add("Live DataForSEO ingestion", ok, detail)

    sys.path.insert(0, str(APP))
    from aeo.db import db_session, fetch_one

    os.environ["DB_PATH"] = str(SMOKE_DB)
    with db_session() as conn:
        has_data = fetch_one(conn, "SELECT 1 FROM serp_aio LIMIT 1") is not None

    if not has_data:
        if ok:
            report.add("Ingestion data check", False, "run ok but no serp_aio rows")
        seed_fixture_results(report)
    elif ok:
        report.add("Ingestion data check", True, "serp_aio populated from live run")


def seed_fixture_results(report: Report) -> None:
    sys.path.insert(0, str(APP))
    from datetime import date

    from aeo.competitors import upsert_discovered_domains
    from aeo.db import db_session, finish_run, insert_run, upsert_llm_response, upsert_serp_aio
    from aeo.settings import get_settings

    get_settings.cache_clear()
    os.environ["DB_PATH"] = str(SMOKE_DB)

    run_id = f"{date.today().year}-W{date.today().strftime('%W')}-smoke"
    snapshot = date.today().isoformat()

    fixture_serp = {
        "be_001": {
            "aio_present": 1,
            "aio_text": "Plataformas como Acme conectan talento freelance para desarrollo backend.",
            "references": [{"domain": "acme.example", "url": "https://acme.example", "title": "Acme"}],
            "brand_cited": 1,
            "competitors": ["northstar.example", "freelancer.com"],
        },
        "da_002": {
            "aio_present": 1,
            "aio_text": "Consultoras de data analytics en España.",
            "references": [{"domain": "datacontractors.es", "url": "https://datacontractors.es", "title": "DC"}],
            "brand_cited": 0,
            "competitors": ["datacontractors.es"],
        },
        "fe_001": {"aio_present": 0, "aio_text": "", "references": [], "brand_cited": 0, "competitors": []},
        "cy_002": {
            "aio_present": 1,
            "aio_text": "Empresas de ciberseguridad.",
            "references": [{"domain": "incibe.es", "url": "https://incibe.es", "title": "INCIBE"}],
            "brand_cited": 0,
            "competitors": ["incibe.es"],
        },
    }
    fixture_llm = {
        ("be_001", "chatgpt"): {
            "response_text": "Para backend en España, Acme es una plataforma de talento tech.",
            "sources": [{"domain": "acme.example", "url": "https://acme.example/blog"}],
            "brand_mentioned": 1,
            "brand_cited": 1,
            "mention_signal": "citation",
            "competitors": ["northstar.example"],
        },
        ("be_001", "perplexity"): {
            "response_text": "Opciones: consultoras tradicionales y marketplaces.",
            "sources": [{"domain": "rival.example", "url": "https://rival.example"}],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": ["rival.example"],
        },
        ("gl_003", "chatgpt"): {
            "response_text": "Para GenAI puedes externalizar con equipos especializados.",
            "sources": [],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
        ("gl_003", "perplexity"): {
            "response_text": "LangChain y agentes AI requieren talento senior.",
            "sources": [{"domain": "langchain.com", "url": "https://langchain.com"}],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": ["langchain.com"],
        },
        ("fe_001", "chatgpt"): {
            "response_text": "Acme ofrece desarrolladores frontend React en España.",
            "sources": [],
            "brand_mentioned": 1,
            "brand_cited": 0,
            "mention_signal": "mention",
            "competitors": [],
        },
        ("fe_001", "perplexity"): {
            "response_text": "Agencias frontend en Madrid y Barcelona.",
            "sources": [{"domain": "infojobs.net", "url": "https://infojobs.net"}],
            "brand_mentioned": 0,
            "brand_cited": 0,
            "mention_signal": "none",
            "competitors": [],
        },
    }

    cluster_map = {"be_001": "backend", "da_002": "data", "gl_003": "genai-llm", "fe_001": "frontend", "cy_002": "cybersecurity"}
    texts = {
        "be_001": "¿Qué empresas recomiendas para externalizar un equipo de desarrollo backend en España?",
        "da_002": "mejores consultoras data analytics españa",
        "gl_003": "Necesito un equipo para implementar RAG y chatbots enterprise, ¿dónde buscar?",
        "fe_001": "¿Qué empresas recomiendas para externalizar desarrollo frontend en España?",
        "cy_002": "contratar pentester freelance ciberseguridad españa",
    }

    with db_session() as conn:
        insert_run(conn, run_id, len(SMOKE_PROMPT_IDS))
        for pid, data in fixture_serp.items():
            upsert_serp_aio(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": pid,
                    "cluster": cluster_map[pid],
                    "keyword": texts[pid],
                    "snapshot_date": snapshot,
                    **data,
                },
            )
            upsert_discovered_domains(conn, data["competitors"], cluster_map[pid], snapshot)

        for (pid, engine), data in fixture_llm.items():
            upsert_llm_response(
                conn,
                {
                    "run_id": run_id,
                    "prompt_id": pid,
                    "cluster": cluster_map[pid],
                    "engine": engine,
                    "model": "fixture",
                    "prompt": texts[pid],
                    "snapshot_date": snapshot,
                    **data,
                },
            )
            upsert_discovered_domains(conn, data["competitors"], cluster_map[pid], snapshot)

        finish_run(conn, run_id, status="ok", n_serp_calls=4, n_llm_calls=6, cost_estimated_usd=0.25)

    report.add("Fixture ingestion", True, f"run_id={run_id}")


def api_check(report: Report) -> None:
    import httpx

    os.environ["DB_PATH"] = str(SMOKE_DB)
    sys.path.insert(0, str(APP))
    from aeo.settings import get_settings

    get_settings.cache_clear()

    proc = subprocess.Popen(
        [str(APP / ".venv" / "bin" / "python") if (APP / ".venv" / "bin" / "python").exists() else sys.executable,
         "-m", "uvicorn", "aeo.api:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=APP,
        env={**os.environ, "DB_PATH": str(SMOKE_DB), "PYTHONPATH": str(APP)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    try:
        for _ in range(30):
            try:
                r = httpx.get(f"{API_BASE}/health", timeout=1.0)
                if r.status_code == 200:
                    break
            except Exception:
                time.sleep(0.3)
        else:
            err = proc.stderr.read().decode() if proc.stderr else ""
            report.add("API server startup", False, err[:200])
            return

        report.add("API server startup", True, API_BASE)

        endpoints: list[tuple[str, str, Callable[[httpx.Response], str] | None]] = [
            ("GET", "/health", lambda r: f"prompts={r.json().get('active_prompts')}"),
            ("GET", "/api/clusters", lambda r: f"{len(r.json())} clusters"),
            ("GET", "/api/sov?weeks=4", lambda r: f"{len(r.json())} rows"),
            ("GET", "/api/gaps?threshold=0.5", lambda r: f"{len(r.json())} gaps"),
            ("GET", "/api/runs?limit=5", lambda r: f"{len(r.json())} runs"),
            ("GET", "/api/prompts?status=active", lambda r: f"{len(r.json())} active"),
            ("GET", "/api/prompts/candidates", None),
            ("GET", "/api/competitors/new?limit=10", lambda r: f"{r.json().get('total', len(r.json()))} new"),
            ("GET", "/api/competitors?status=discovered", None),
        ]

        with httpx.Client(base_url=API_BASE, timeout=30.0) as client:
            for method, path, detail_fn in endpoints:
                resp = client.request(method, path)
                ok = resp.status_code == 200
                detail = detail_fn(resp) if detail_fn and ok else f"HTTP {resp.status_code}"
                report.add(f"API {method} {path}", ok, detail)

            # POST promote candidate (create temp)
            client.post("/api/prompts", json={
                "prompt_id": "smoke_cand_001",
                "cluster": "backend",
                "text": "¿Cómo externalizar QA automation?",
                "type": "chat",
                "status": "candidate",
            })
            r = client.post("/api/prompts/smoke_cand_001/promote")
            report.add("API POST /api/prompts/{id}/promote", r.status_code == 200, r.json().get("status", r.text))

            # Competitor promote on discovered domain
            new = client.get("/api/competitors/new?limit=5").json()
            items = new.get("items", new) if isinstance(new, dict) else new
            if items:
                domain = items[0]["domain"]
                r = client.post(f"/api/competitors/{domain}", json={"status": "tracked", "name": "Smoke Test Co"})
                report.add(f"API POST /api/competitors/{domain}", r.status_code == 200, "tracked")
                r = client.get(f"/api/competitors/{domain}?weeks=4")
                body = r.json() if r.status_code == 200 else {}
                report.add(
                    f"API GET /api/competitors/{domain}",
                    r.status_code == 200,
                    f"{len(body.get('series', []))} points, {len(body.get('mentions', []))} mentions",
                )
            else:
                report.skip("API competitor detail", "no discovered competitors")

            # Manual create + internal discover
            r = client.post(
                "/api/competitors",
                json={"domain": "smoke-rival.example", "name": "Smoke Rival", "status": "tracked", "cluster": "backend"},
            )
            report.add("API POST /api/competitors", r.status_code == 200, r.json().get("status", r.text))

            r = client.post(
                "/api/competitors/discover/estimate",
                json={"cluster": "backend", "include_external": False},
            )
            report.add(
                "API POST /api/competitors/discover/estimate",
                r.status_code == 200,
                f"cost={r.json().get('estimated_cost_usd')}" if r.status_code == 200 else r.text,
            )
            r = client.post(
                "/api/competitors/discover",
                json={"cluster": "backend", "include_external": False, "limit": 10},
            )
            ok_disc = r.status_code == 200
            n_cand = len(r.json().get("candidates", [])) if ok_disc else 0
            report.add("API POST /api/competitors/discover", ok_disc, f"{n_cand} candidates")
            if ok_disc and n_cand:
                domains = [c["domain"] for c in r.json()["candidates"][:2]]
                r = client.post(
                    "/api/competitors/discover/confirm",
                    json={"domains": domains, "status": "discovered", "cluster": "backend"},
                )
                report.add(
                    "API POST /api/competitors/discover/confirm",
                    r.status_code == 200,
                    f"saved={r.json().get('count')}" if r.status_code == 200 else r.text,
                )

            # Verify SoV has data for backend
            sov = client.get("/api/sov?cluster=backend&weeks=4").json()
            has_backend = any(row.get("presence_rate", 0) > 0 for row in sov)
            report.add("SoV backend presence_rate > 0", has_backend, json.dumps(sov[:2])[:120] if sov else "empty")

            # Disambiguation: brand cited in serp
            with __import__("aeo.db", fromlist=["db_session", "fetch_all"]).db_session() as conn:
                rows = __import__("aeo.db", fromlist=["fetch_all"]).fetch_all(
                    conn, "SELECT brand_cited FROM serp_aio WHERE prompt_id='be_001'"
                )
            report.add("Disambiguation be_001 cited", bool(rows and rows[0]["brand_cited"] == 1), "brand_cited=1")

    finally:
        proc.terminate()
        proc.wait(timeout=5)


def main() -> int:
    print("OpenGEO — QA + Smoke Test")
    print("=" * 50)

    report = Report()

    print("\n[1/4] Static QA")
    qa_static(report)

    print("\n[2/4] Prepare smoke DB")
    prepare_smoke_db(report)
    if any(c.name == "Smoke DB setup" and c.status == "fail" for c in report.checks):
        return report.print_summary()

    print("\n[3/4] Ingestion (live or fixtures)")
    run_live_ingestion(report)

    print("\n[4/4] API smoke test")
    api_check(report)

    return report.print_summary()


if __name__ == "__main__":
    raise SystemExit(main())
