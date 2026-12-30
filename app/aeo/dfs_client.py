from __future__ import annotations

import asyncio
import base64
import logging
import random
from typing import Any, Literal

import httpx

from aeo.settings import get_settings

logger = logging.getLogger(__name__)

BASE_URL = "https://api.dataforseo.com"
MAX_CONCURRENCY = 25

# Top-level + common task-level codes (DataForSEO appendix/errors)
AUTH_ERROR_CODES = {40100}
FATAL_ERROR_CODES = {40100, 40200, 40400}
TASK_OK = 20000
TASK_CREATED = 20100
# Standard SERP queue states — keep polling until task completes or times out.
SERP_TASK_PENDING = frozenset({40601, 40602})  # Task Handed / Task in Queue
# Task completed with partial results — usable when result payload is present.
SERP_PARTIAL_OK = 40106
# Defaults; runtime values come from Settings (SERP_POLL_* env).
SERP_POLL_INTERVAL_S = 3.0
SERP_POLL_MAX_ATTEMPTS = 400  # up to ~20 min per keyword (plus one same-id extension)

# Task-level classification for retries / UI taxonomy.
PERMANENT_TASK_CODES = frozenset({40501, 40100, 40200, 40400, 40500})
RATE_LIMIT_TASK_CODES = frozenset({50301, 40202})
TRANSIENT_TASK_CODES = frozenset({40101})

ErrorClass = Literal[
    "permanent",
    "rate_limited",
    "transient",
    "partial_ok",
    "timeout",
    "unknown",
]

ErrorType = Literal[
    "invalid_model",
    "rate_limit",
    "se_error",
    "partial_results",
    "timeout",
    "api_error",
    "auth_error",
    "insufficient_funds",
]


class BudgetExceededError(Exception):
    pass


class InsufficientFundsError(Exception):
    pass


class DataForSEOAuthError(Exception):
    pass


class DataForSEOApiError(Exception):
    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        error_class: ErrorClass | None = None,
        error_type: ErrorType | None = None,
    ) -> None:
        super().__init__(f"DataForSEO {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.error_class = error_class or classify_dfs_status(status_code)
        self.error_type = error_type or error_type_for_status(status_code, self.error_class)

    @property
    def is_permanent(self) -> bool:
        return self.error_class == "permanent"

    @property
    def is_rate_limited(self) -> bool:
        return self.error_class == "rate_limited"

    @property
    def is_retryable(self) -> bool:
        return self.error_class in ("rate_limited", "transient")


def classify_dfs_status(status_code: int | None) -> ErrorClass:
    if status_code is None:
        return "unknown"
    code = int(status_code)
    if code == SERP_PARTIAL_OK:
        return "partial_ok"
    if code in PERMANENT_TASK_CODES or code in FATAL_ERROR_CODES:
        return "permanent"
    if code in RATE_LIMIT_TASK_CODES:
        return "rate_limited"
    if code in TRANSIENT_TASK_CODES:
        return "transient"
    return "unknown"


def error_type_for_status(status_code: int | None, error_class: ErrorClass | None = None) -> ErrorType:
    code = int(status_code or 0)
    klass = error_class or classify_dfs_status(code)
    if code == 40501:
        return "invalid_model"
    if code == 40200:
        return "insufficient_funds"
    if code in AUTH_ERROR_CODES:
        return "auth_error"
    if klass == "rate_limited" or code in RATE_LIMIT_TASK_CODES:
        return "rate_limit"
    if code == 40101:
        return "se_error"
    if code == SERP_PARTIAL_OK:
        return "partial_results"
    if klass == "timeout":
        return "timeout"
    return "api_error"


def _rate_limit_sleep_s(attempt: int) -> float:
    """Exponential backoff with jitter: ~5s, ~15s, ~45s."""
    base = 5.0 * (3**attempt)
    jitter = random.uniform(0.0, base * 0.2)
    return min(base + jitter, 90.0)


class DataForSEOClient:
    def __init__(self, login: str | None = None, password: str | None = None) -> None:
        settings = get_settings()
        if settings.aeo_demo_mode and login is None and password is None:
            raise RuntimeError("Demo mode blocks paid DataForSEO calls")
        self.login = (login if login is not None else settings.dataforseo_login).strip()
        self.password = (
            password if password is not None else settings.dataforseo_password
        ).strip()
        token = base64.b64encode(f"{self.login}:{self.password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self._sem = asyncio.Semaphore(MAX_CONCURRENCY)
        self._http: httpx.AsyncClient | None = None
        self._http_lock = asyncio.Lock()
        self._rate_limit_until = 0.0

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            async with self._http_lock:
                if self._http is None or self._http.is_closed:
                    self._http = httpx.AsyncClient(timeout=120.0, trust_env=False)
        return self._http

    async def _wait_rate_limit_window(self) -> None:
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._rate_limit_until > now:
            delay = self._rate_limit_until - now
            logger.warning("DataForSEO global rate-limit cool-down %.1fs", delay)
            await asyncio.sleep(delay)

    def _note_rate_limit(self, sleep_s: float) -> None:
        loop = asyncio.get_running_loop()
        self._rate_limit_until = max(self._rate_limit_until, loop.time() + sleep_s)

    async def _request(self, method: str, path: str, payload: Any = None) -> dict[str, Any]:
        if not self.login or not self.password:
            raise RuntimeError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are required")

        url = f"{BASE_URL}{path}"
        client = await self._get_http()
        async with self._sem:
            for attempt in range(3):
                await self._wait_rate_limit_window()
                try:
                    if method == "GET":
                        resp = await client.get(url, headers=self.headers)
                    else:
                        resp = await client.post(url, headers=self.headers, json=payload)
                except httpx.HTTPError as exc:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2**attempt)
                    continue

                if resp.status_code == 429:
                    sleep_s = _rate_limit_sleep_s(attempt)
                    self._note_rate_limit(sleep_s)
                    if attempt == 2:
                        resp.raise_for_status()
                    await asyncio.sleep(sleep_s)
                    continue

                if resp.status_code in (500, 502, 503, 504):
                    if attempt == 2:
                        resp.raise_for_status()
                    await asyncio.sleep(2**attempt)
                    continue

                data = resp.json()
                self._raise_on_status(data)
                return data

        raise RuntimeError("unreachable")

    @staticmethod
    def _raise_on_status(data: dict[str, Any]) -> None:
        status_code = data.get("status_code")
        message = data.get("status_message") or "Unknown error"
        if status_code == 40200:
            raise InsufficientFundsError(message)
        if status_code in AUTH_ERROR_CODES:
            raise DataForSEOAuthError(
                f"{message} — use API login + API password from "
                "https://app.dataforseo.com/api-access (not your account password)"
            )
        if status_code in FATAL_ERROR_CODES:
            raise DataForSEOApiError(status_code, message)

    @staticmethod
    def _task_has_usable_result(task: dict[str, Any]) -> bool:
        result = task.get("result")
        if not result:
            return False
        if isinstance(result, list):
            return len(result) > 0
        return True

    @staticmethod
    def ensure_task_ok(data: dict[str, Any], *, context: str = "") -> None:
        """Validate API response has successful task results.

        40106 (partial results) is accepted when the task still has a result payload.
        """
        DataForSEOClient._raise_on_status(data)
        tasks = data.get("tasks") or []
        if not tasks:
            raise DataForSEOApiError(0, f"No tasks in response{': ' + context if context else ''}")

        errors: list[str] = []
        first_code = 0
        for task in tasks:
            code = task.get("status_code")
            msg = task.get("status_message") or ""
            if code in (TASK_OK, TASK_CREATED):
                if code == TASK_OK and not task.get("result"):
                    errors.append(f"task {task.get('id', '?')}: empty result")
                    if not first_code:
                        first_code = code or 0
                continue
            if code == SERP_PARTIAL_OK and DataForSEOClient._task_has_usable_result(task):
                logger.info(
                    "DataForSEO 40106 partial results accepted (%s) task=%s",
                    context or "task",
                    task.get("id", "?"),
                )
                continue
            errors.append(f"task {task.get('id', '?')}: {code} {msg}")
            if isinstance(code, int) and code not in (TASK_OK, TASK_CREATED) and not first_code:
                first_code = code

        if errors:
            joined = "; ".join(errors)
            # Only 40100 is auth. 40101 = Internal SE Server Error (transient).
            if any(task.get("status_code") in AUTH_ERROR_CODES for task in tasks):
                raise DataForSEOAuthError(joined)
            if any(task.get("status_code") == 40200 for task in tasks):
                raise InsufficientFundsError(joined)
            raise DataForSEOApiError(first_code, joined)

    async def _request_with_task_retries(
        self,
        method: str,
        path: str,
        payload: Any = None,
        *,
        context: str = "",
        max_rate_limit_retries: int = 3,
        max_transient_retries: int = 1,
    ) -> dict[str, Any]:
        """POST/GET then ensure_task_ok, with backoff on rate-limit / transient task codes."""
        rate_attempts = 0
        transient_attempts = 0
        while True:
            data = await self._request(method, path, payload)
            try:
                self.ensure_task_ok(data, context=context)
                return data
            except DataForSEOApiError as exc:
                if exc.is_rate_limited and rate_attempts < max_rate_limit_retries:
                    sleep_s = _rate_limit_sleep_s(rate_attempts)
                    rate_attempts += 1
                    self._note_rate_limit(sleep_s)
                    logger.warning(
                        "DataForSEO rate limit (%s) retry %d/%d after %.1fs: %s",
                        context or path,
                        rate_attempts,
                        max_rate_limit_retries,
                        sleep_s,
                        exc,
                    )
                    await asyncio.sleep(sleep_s)
                    continue
                if exc.error_class == "transient" and transient_attempts < max_transient_retries:
                    transient_attempts += 1
                    logger.warning(
                        "DataForSEO transient (%s) retry %d/%d: %s",
                        context or path,
                        transient_attempts,
                        max_transient_retries,
                        exc,
                    )
                    await asyncio.sleep(2)
                    continue
                raise

    async def probe_google_ai_mode(self, keyword: str = "contratar desarrolladores freelance") -> dict[str, Any]:
        """One live call. Does not invent a motor when the account lacks the endpoint."""
        task = [{"keyword": keyword, "location_code": 2724, "language_code": "es"}]
        try:
            data = await self._request("POST", "/v3/serp/google/ai_mode/live/advanced", task)
        except DataForSEOApiError as exc:
            return {"supported": False, "status_code": exc.status_code, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"supported": False, "error": str(exc)}
        tasks = data.get("tasks") or []
        code = tasks[0].get("status_code") if tasks else None
        result = (tasks[0].get("result") or [None])[0] if tasks else None
        items = (result or {}).get("items") if isinstance(result, dict) else None
        supported = bool(items) and code in (20000, None)
        return {
            "supported": supported,
            "status_code": code,
            "items": len(items or []),
            "error": None if supported else "El endpoint no devolvió contenido de AI Mode",
        }

    async def google_ai_mode_live(
        self,
        keyword: str,
        *,
        location_code: int = 2724,
        language_code: str = "es",
    ) -> dict[str, Any] | None:
        data = await self._request(
            "POST",
            "/v3/serp/google/ai_mode/live/advanced",
            [{"keyword": keyword, "location_code": location_code, "language_code": language_code}],
        )
        tasks = data.get("tasks") or []
        if not tasks:
            return None
        result = (tasks[0].get("result") or [None])[0]
        return result if isinstance(result, dict) else None

    async def ping(self) -> dict[str, Any]:
        """Verify credentials against appendix/user_data."""
        data = await self.get_user_data()
        self.ensure_task_ok(data, context="ping")
        return data

    async def get_user_data(self) -> dict[str, Any]:
        return await self._request("GET", "/v3/appendix/user_data")

    async def get_balance_usd(self) -> float | None:
        try:
            data = await self.get_user_data()
            tasks = data.get("tasks") or []
            if not tasks:
                return None
            result = (tasks[0].get("result") or [{}])[0]
            money = result.get("money") or {}
            return float(money.get("balance", 0))
        except Exception as exc:
            logger.warning("Could not fetch balance: %s", exc)
            return None

    async def serp_organic_advanced(
        self,
        tasks: list[dict[str, Any]],
        *,
        on_heartbeat: Any | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        if settings.serp_method == "live":
            try:
                return await self._request_with_task_retries(
                    "POST",
                    "/v3/serp/google/organic/live/advanced",
                    tasks,
                    context="serp live",
                    max_rate_limit_retries=2,
                    max_transient_retries=1,
                )
            except DataForSEOApiError:
                raise
        return await self._serp_standard(tasks, on_heartbeat=on_heartbeat)

    @staticmethod
    def _serp_standard_poll_state(task: dict[str, Any]) -> str:
        """
        Classify a task_get response during standard SERP polling.

        Returns: ready | pending | empty | error
        """
        code = task.get("status_code")
        if code == TASK_OK:
            if task.get("result_count", 0) > 0:
                return "ready"
            return "empty"
        if code == SERP_PARTIAL_OK and DataForSEOClient._task_has_usable_result(task):
            return "ready"
        if code == 40102:  # No Search Results — terminal, not in-progress
            return "empty"
        if code in SERP_TASK_PENDING:
            return "pending"
        return "error"

    async def _serp_standard(
        self,
        tasks: list[dict[str, Any]],
        *,
        on_heartbeat: Any | None = None,
    ) -> dict[str, Any]:
        """Standard method: task_post → poll task_get (extend same id once; never re-post)."""
        settings = get_settings()
        interval_s = float(settings.serp_poll_interval_s or SERP_POLL_INTERVAL_S)
        max_attempts = int(settings.serp_poll_max_attempts or SERP_POLL_MAX_ATTEMPTS)
        max_wait_s = interval_s * max_attempts
        completed: list[dict[str, Any]] = []
        for task in tasks:
            completed.append(
                await self._serp_standard_post_and_poll(
                    task,
                    interval_s=interval_s,
                    max_attempts=max_attempts,
                    max_wait_s=max_wait_s,
                    on_heartbeat=on_heartbeat,
                )
            )
        return {"status_code": TASK_OK, "tasks": completed}

    async def _serp_standard_post_and_poll(
        self,
        task: dict[str, Any],
        *,
        interval_s: float,
        max_attempts: int,
        max_wait_s: float,
        on_heartbeat: Any | None = None,
    ) -> dict[str, Any]:
        posted = await self._request("POST", "/v3/serp/google/organic/task_post", [task])
        self.ensure_task_ok(posted, context="serp task_post")
        task_id = posted["tasks"][0]["id"]
        return await self._serp_standard_poll_task(
            task_id,
            interval_s=interval_s,
            max_attempts=max_attempts,
            max_wait_s=max_wait_s,
            on_heartbeat=on_heartbeat,
            extend_once=True,
        )

    async def _serp_standard_poll_task(
        self,
        task_id: str,
        *,
        interval_s: float,
        max_attempts: int,
        max_wait_s: float,
        on_heartbeat: Any | None = None,
        extend_once: bool = False,
        waited_s: float = 0.0,
    ) -> dict[str, Any]:
        last_code: int | None = None
        last_message: str | None = None
        for attempt in range(max_attempts):
            await asyncio.sleep(interval_s)
            # Refresh run lease periodically so long DFS queues don't look stale.
            if on_heartbeat is not None and attempt > 0 and attempt % 10 == 0:
                try:
                    result = on_heartbeat()
                    if asyncio.iscoroutine(result):
                        await result
                except Exception:
                    logger.exception("SERP poll heartbeat failed for task %s", task_id)
            got = await self._request("GET", f"/v3/serp/google/organic/task_get/advanced/{task_id}")
            gt = got["tasks"][0]
            last_code = gt.get("status_code")
            last_message = gt.get("status_message")
            state = self._serp_standard_poll_state(gt)
            if state in ("ready", "empty"):
                if waited_s > 0:
                    logger.info(
                        "SERP task %s ready after extended poll (total ~%.0fs, status_code=%s)",
                        task_id,
                        waited_s + interval_s * (attempt + 1),
                        last_code,
                    )
                return gt
            if state == "pending":
                continue
            raise DataForSEOApiError(last_code or 0, last_message or "SERP task failed")

        total_wait_s = waited_s + max_wait_s
        if extend_once:
            logger.warning(
                "SERP task %s still pending after %.0fs (last status_code=%s %s); "
                "extending poll on same id (no re-post)",
                task_id,
                total_wait_s,
                last_code,
                last_message or "",
            )
            return await self._serp_standard_poll_task(
                task_id,
                interval_s=interval_s,
                max_attempts=max_attempts,
                max_wait_s=max_wait_s,
                on_heartbeat=on_heartbeat,
                extend_once=False,
                waited_s=total_wait_s,
            )

        raise TimeoutError(
            f"SERP task {task_id} timed out after {total_wait_s:.0f}s "
            f"(last status_code={last_code})"
        )

    async def llm_response(self, engine: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = f"/v3/ai_optimization/{engine}/llm_responses/live"
        return await self._request_with_task_retries(
            "POST",
            path,
            tasks,
            context=f"llm {engine}",
            max_rate_limit_retries=3,
            max_transient_retries=1,
        )

    async def keyword_ideas(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = "/v3/dataforseo_labs/google/keyword_ideas/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="keyword_ideas")
        return data

    async def keyword_suggestions(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = "/v3/dataforseo_labs/google/keyword_suggestions/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="keyword_suggestions")
        return data

    async def related_keywords(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = "/v3/dataforseo_labs/google/related_keywords/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="related_keywords")
        return data

    async def search_intent(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = "/v3/dataforseo_labs/google/search_intent/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="search_intent")
        return data

    async def llm_mentions_search(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        """Legacy keyword discovery. Research keeps this path."""
        path = "/v3/ai_optimization/llm_mentions/search/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="llm_mentions_search")
        return data

    async def llm_mentions_target_metrics(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        """Aggregated citation count for a domain in the LLM Mentions index."""
        path = "/v3/ai_optimization/llm_mentions/target_metrics/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="llm_mentions_target_metrics")
        return data

    async def llm_mentions_search_mentions(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        """Individual AI answers that cite a domain, with their sources."""
        path = "/v3/ai_optimization/llm_mentions/search_mentions/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="llm_mentions_search_mentions")
        return data

    async def ai_keyword_search_volume(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        path = "/v3/ai_optimization/ai_keyword_data/keywords_search_volume/live"
        data = await self._request("POST", path, tasks)
        self.ensure_task_ok(data, context="ai_keyword_search_volume")
        return data

    async def get_llm_models(self, engine: str) -> list[str]:
        path = f"/v3/ai_optimization/{engine}/llm_responses/models"
        data = await self._request("GET", path)
        models: list[str] = []
        for task in data.get("tasks") or []:
            for result in task.get("result") or []:
                if isinstance(result, dict):
                    name = result.get("model_name") or result.get("name")
                    if name:
                        models.append(name)
                elif isinstance(result, str):
                    models.append(result)
        return models


def estimate_weekly_cost_usd(n_serp: int, n_llm: int) -> float:
    settings = get_settings()
    return n_serp * settings.serp_unit_cost + n_llm * settings.llm_response_unit


def estimate_serp_cost_usd(n_serp: int) -> float:
    settings = get_settings()
    return n_serp * settings.serp_unit_cost


def check_budget(n_serp: int, n_llm: int) -> float:
    cost = estimate_weekly_cost_usd(n_serp, n_llm)
    settings = get_settings()
    if cost > settings.weekly_budget_usd:
        raise BudgetExceededError(
            f"Estimated cost ${cost:.2f} exceeds weekly budget ${settings.weekly_budget_usd:.2f}"
        )
    return cost


def estimate_research_discover_cost_usd() -> float:
    """Rough upper bound for Focused discover (suggestions + related + mentions + AI vol)."""
    return 0.15


def _check_monthly_budget(cost: float, *, context: str) -> None:
    """Repeated research calls must draw from the shared monthly pot, not just per-call."""
    from aeo.db import db_session, monthly_spend_usd

    settings = get_settings()
    with db_session() as conn:
        spent = monthly_spend_usd(conn)
    if spent + cost > settings.monthly_budget_usd_effective:
        raise BudgetExceededError(
            f"{context}: estimated ${cost:.2f} plus ${spent:.2f} spent this month "
            f"exceeds monthly budget ${settings.monthly_budget_usd_effective:.2f}"
        )


def check_research_discover_budget() -> float:
    cost = estimate_research_discover_cost_usd()
    settings = get_settings()
    if cost > settings.weekly_budget_usd:
        raise BudgetExceededError(
            f"Estimated research cost ${cost:.2f} exceeds weekly budget ${settings.weekly_budget_usd:.2f}"
        )
    _check_monthly_budget(cost, context="Research discover")
    return cost


def check_research_generate_budget(n_keywords: int) -> float:
    cost = n_keywords * get_settings().llm_response_unit
    settings = get_settings()
    if cost > settings.weekly_budget_usd:
        raise BudgetExceededError(
            f"Estimated generation cost ${cost:.2f} exceeds weekly budget ${settings.weekly_budget_usd:.2f}"
        )
    _check_monthly_budget(cost, context="Research generate")
    return cost


def check_daily_budget(n_serp: int) -> float:
    cost = estimate_serp_cost_usd(n_serp)
    settings = get_settings()
    if cost > settings.daily_budget_usd:
        raise BudgetExceededError(
            f"Estimated SERP cost ${cost:.2f} exceeds daily budget ${settings.daily_budget_usd:.2f}"
        )
    return cost


async def _ping_main() -> None:
    from aeo.settings import get_settings

    settings = get_settings()
    login = settings.dataforseo_login
    masked = f"{login[:3]}...{login[-8:]}" if len(login) > 12 else login
    print(f"Trying login: {masked} (len={len(settings.dataforseo_password)} char password)")

    client = DataForSEOClient()
    try:
        data = await client.ping()
    except DataForSEOAuthError as exc:
        print("AUTH FAILED (401)")
        print(str(exc))
        print()
        print("Checklist:")
        print("  1. Open https://app.dataforseo.com/api-access")
        print("  2. Copy API login (email) and API password (generated string)")
        print("  3. Update the OpenGEO .env file — not your web login password")
        print("  4. Re-run: .venv/bin/python3 -m aeo.dfs_client --ping")
        raise SystemExit(1) from exc
    finally:
        await client.aclose()

    tasks = data.get("tasks") or []
    result = (tasks[0].get("result") or [{}])[0] if tasks else {}
    money = result.get("money") or {}
    login = result.get("login") or client.login
    balance = money.get("balance", "?")
    print(f"OK — authenticated as {login}, balance=${balance}")


def main() -> None:
    import argparse

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(prog="aeo.dfs_client")
    parser.add_argument("--ping", action="store_true", help="Verify API credentials")
    args = parser.parse_args()
    if args.ping:
        asyncio.run(_ping_main())
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
