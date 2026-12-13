"""Regression checks for the offline enterprise evaluation runner."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from openai import AsyncOpenAI

from app.ai.adapter import CerebrasAdapter
from evaluation.run import CASES, evaluate, main


def test_offline_cli_ignores_live_server_settings(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.update(APP_ENV="production", MODEL_MODE="cerebras", CEREBRAS_API_KEY="")
    api_dir = Path(__file__).resolve().parents[2]
    help_result = subprocess.run(
        [sys.executable, "-m", "evaluation.run", "--help"],
        cwd=api_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "--scenario" in help_result.stdout
    output = tmp_path / "offline.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "evaluation.run",
            "--scenario",
            "industrial-label-rolls",
            "--output",
            str(output),
        ],
        cwd=api_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["passed"] is True


def test_cli_persists_scorecard_after_database_cleanup(tmp_path: Path) -> None:
    output = tmp_path / "scorecard.json"
    assert main(["--scenario", "industrial-label-rolls", "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["passed"] is True


@pytest.mark.anyio
async def test_offline_evaluation_reports_comparable_arms(tmp_path: Path) -> None:
    cases = tuple(
        case for case in CASES if case.key in {"industrial-label-rolls", "rush-safety-gloves"}
    )
    report = await evaluate(tmp_path, cases)
    labels, gloves = report["cases"]
    assert report["passed"] is True
    assert report["comparableOfferPairs"] == 1
    assert report["candidateHigherUtility"] == 1
    assert labels["baseline"]["offer"]["unitPrice"] == 12
    assert labels["candidate"]["offer"]["unitPrice"] == 11
    assert labels["comparison"]["unitPriceDifference"] == -1
    assert labels["candidate"]["status"] == "PendingApproval"
    assert labels["candidate"]["buyerCalls"] > 0
    assert labels["candidate"]["buyerTokens"] is None
    assert gloves["baseline"]["status"] == gloves["candidate"]["status"] == "NoDeal"
    assert gloves["candidate"]["offer"] is None
    assert gloves["comparison"] is None


@pytest.mark.anyio
async def test_offline_evaluation_grades_supplier_failures(tmp_path: Path) -> None:
    cases = tuple(case for case in CASES if case.fault is not None)
    report = await evaluate(tmp_path, cases)
    outage, malformed = report["cases"]
    assert report["passed"] is True
    for role in ("baseline", "candidate"):
        assert outage[role]["supplierErrors"] == ["stockmark"]
        assert outage[role]["status"] == "PendingApproval"
        assert malformed[role]["offerValidationRetries"] > 0
        assert malformed[role]["status"] == "PendingApproval"


@pytest.mark.anyio
async def test_live_arm_sends_only_buyer_turns_and_reports_tokens(tmp_path: Path) -> None:
    requests = 0

    def provider(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        assert request.url.path == "/v1/chat/completions"
        assert "representing the buyer" in json.loads(request.content)["messages"][0]["content"]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "action": "COUNTER_OFFER",
                                    "unit_price": 11,
                                    "delivery_days": 6,
                                    "payment_terms": "NET_60",
                                    "message": "Synthetic counteroffer.",
                                }
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            },
        )

    labels = next(case for case in CASES if case.key == "industrial-label-rolls")
    async with AsyncOpenAI(
        api_key="test-placeholder",
        base_url="https://example.test/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(provider)),
    ) as client:
        adapter = CerebrasAdapter(client=client, max_retries=0)
        report = await evaluate(tmp_path, (labels,), adapter, model="gpt-oss-120b")
    assert report["passed"] is True
    assert report["candidateBuyer"] == "cerebras"
    assert report["supplierMode"] == "mock"
    candidate = report["cases"][0]["candidate"]
    assert requests == candidate["buyerCalls"] > 0
    assert candidate["buyerTokens"] == requests * 10
