from __future__ import annotations

import pytest

from aeo.dfs_client import (
    DataForSEOApiError,
    DataForSEOClient,
    TASK_OK,
    classify_dfs_status,
    error_type_for_status,
)


def test_classify_dfs_status_buckets() -> None:
    assert classify_dfs_status(40501) == "permanent"
    assert classify_dfs_status(50301) == "rate_limited"
    assert classify_dfs_status(40202) == "rate_limited"
    assert classify_dfs_status(40101) == "transient"
    assert classify_dfs_status(40106) == "partial_ok"
    assert classify_dfs_status(20000) == "unknown"


def test_error_type_for_status() -> None:
    assert error_type_for_status(40501) == "invalid_model"
    assert error_type_for_status(50301) == "rate_limit"
    assert error_type_for_status(40101) == "se_error"
    assert error_type_for_status(40106) == "partial_results"


def test_api_error_flags() -> None:
    permanent = DataForSEOApiError(40501, "Invalid Field: 'model_name'.")
    assert permanent.is_permanent
    assert not permanent.is_retryable
    assert permanent.error_type == "invalid_model"

    rate = DataForSEOApiError(50301, "rate_limit_exceeded")
    assert rate.is_rate_limited
    assert rate.is_retryable
    assert rate.error_type == "rate_limit"


def test_ensure_task_ok_accepts_40106_with_result() -> None:
    DataForSEOClient.ensure_task_ok(
        {
            "status_code": TASK_OK,
            "tasks": [
                {
                    "id": "t-partial",
                    "status_code": 40106,
                    "status_message": "Task completed with partial results.",
                    "result": [{"keyword": "x", "items": []}],
                }
            ],
        },
        context="serp live",
    )


def test_ensure_task_ok_40200_is_insufficient_funds() -> None:
    from aeo.dfs_client import InsufficientFundsError

    with pytest.raises(InsufficientFundsError, match="40200"):
        DataForSEOClient.ensure_task_ok(
            {
                "status_code": TASK_OK,
                "tasks": [
                    {
                        "id": "t-pay",
                        "status_code": 40200,
                        "status_message": "Payment Required.",
                    }
                ],
            }
        )


def test_ensure_task_ok_rejects_40106_without_result() -> None:
    with pytest.raises(DataForSEOApiError) as exc_info:
        DataForSEOClient.ensure_task_ok(
            {
                "status_code": TASK_OK,
                "tasks": [
                    {
                        "id": "t-empty-partial",
                        "status_code": 40106,
                        "status_message": "partial",
                        "result": [],
                    }
                ],
            }
        )
    assert exc_info.value.status_code == 40106


def test_serp_poll_state_40106_with_result_is_ready() -> None:
    state = DataForSEOClient._serp_standard_poll_state(
        {
            "status_code": 40106,
            "result": [{"keyword": "x"}],
            "result_count": 1,
        }
    )
    assert state == "ready"
