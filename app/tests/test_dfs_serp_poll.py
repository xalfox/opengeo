from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from aeo.dfs_client import (
    DataForSEOApiError,
    DataForSEOAuthError,
    DataForSEOClient,
    TASK_CREATED,
    TASK_OK,
)
from aeo.settings import clear_settings_cache


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        ({"status_code": TASK_OK, "result_count": 3}, "ready"),
        ({"status_code": TASK_OK, "result_count": 0}, "empty"),
        ({"status_code": 40102, "result_count": 0}, "empty"),
        ({"status_code": 40601, "status_message": "Task Handed."}, "pending"),
        ({"status_code": 40602, "status_message": "Task In Queue."}, "pending"),
        ({"status_code": 40501, "status_message": "Invalid Field."}, "error"),
    ],
)
def test_serp_standard_poll_state(task: dict, expected: str) -> None:
    assert DataForSEOClient._serp_standard_poll_state(task) == expected


def test_ensure_task_ok_40101_is_api_error_not_auth() -> None:
    with pytest.raises(DataForSEOApiError) as exc_info:
        DataForSEOClient.ensure_task_ok(
            {
                "status_code": TASK_OK,
                "tasks": [
                    {
                        "id": "t-40101",
                        "status_code": 40101,
                        "status_message": "Internal SE Server Error.",
                    }
                ],
            }
        )
    assert exc_info.value.status_code == 40101
    assert "40101" in str(exc_info.value)


def test_ensure_task_ok_40100_is_auth_error() -> None:
    with pytest.raises(DataForSEOAuthError, match="40100"):
        DataForSEOClient.ensure_task_ok(
            {
                "status_code": TASK_OK,
                "tasks": [
                    {
                        "id": "t-40100",
                        "status_code": 40100,
                        "status_message": "You are not authorized.",
                    }
                ],
            }
        )


@pytest.mark.asyncio
async def test_serp_standard_extends_same_id_after_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERP_POLL_INTERVAL_S", "0")
    monkeypatch.setenv("SERP_POLL_MAX_ATTEMPTS", "2")
    clear_settings_cache()

    client = DataForSEOClient()
    pending = {"status_code": 40602, "status_message": "Task In Queue.", "result_count": 0}
    ready = {
        "status_code": TASK_OK,
        "result_count": 1,
        "id": "task-1",
        "result": [{"keyword": "x"}],
    }

    posts = 0
    gets = 0

    async def fake_request(method: str, path: str, payload=None):
        nonlocal posts, gets
        if method == "POST" and path.endswith("/task_post"):
            posts += 1
            return {
                "status_code": TASK_OK,
                "tasks": [{"id": "task-1", "status_code": TASK_CREATED}],
            }
        if method == "GET":
            gets += 1
            # First budget: pending; extension: ready on first get of second budget
            if gets <= 2:
                return {"status_code": TASK_OK, "tasks": [{**pending, "id": "task-1"}]}
            return {"status_code": TASK_OK, "tasks": [ready]}
        raise AssertionError(f"unexpected {method} {path}")

    with patch.object(client, "_request", side_effect=fake_request):
        with patch("aeo.dfs_client.asyncio.sleep", new_callable=AsyncMock):
            result = await client._serp_standard([{"keyword": "test"}])

    assert posts == 1  # never re-post on timeout
    assert gets == 3  # 2 pending + 1 ready after extension
    assert result["tasks"][0]["id"] == "task-1"
    clear_settings_cache()


@pytest.mark.asyncio
async def test_serp_standard_timeout_after_extension_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERP_POLL_INTERVAL_S", "0")
    monkeypatch.setenv("SERP_POLL_MAX_ATTEMPTS", "1")
    clear_settings_cache()

    client = DataForSEOClient()
    pending = {"status_code": 40601, "status_message": "Task Handed.", "result_count": 0}
    posts = 0

    async def fake_request(method: str, path: str, payload=None):
        nonlocal posts
        if method == "POST":
            posts += 1
            return {
                "status_code": TASK_OK,
                "tasks": [{"id": "task-1", "status_code": TASK_CREATED}],
            }
        return {"status_code": TASK_OK, "tasks": [{**pending, "id": "task-1"}]}

    with patch.object(client, "_request", side_effect=fake_request):
        with patch("aeo.dfs_client.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(TimeoutError, match=r"timed out after .*last status_code=40601"):
                await client._serp_standard([{"keyword": "test"}])

    assert posts == 1  # original only; extension reuses same id
    clear_settings_cache()
