"""Buyer-only commercial projections, final decisions, and linked recovery."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from test_api_capabilities import _buyer, _client, _container

from app.db.repository import AuditRepository, ImmutableRfqError
from app.domain.guardrails import BuyerRules
from app.domain.scoring import ScoringPreset, ScoringWeights

NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture
def buyer_app(tmp_path: Path) -> Iterator[tuple[TestClient, dict[str, str]]]:
    with _client(tmp_path, [NOW]) as client:
        yield client, _buyer()


def _seed(
    client: TestClient,
    buyer: dict[str, str],
    *keys: str,
    live: str | None = None,
) -> tuple[AuditRepository, str, dict[str, str]]:
    repo = _container(client).repo
    identifier, _ = repo.create_rfq(
        item_name="Fixtures",
        quantity=5,
        buyer_rules=BuyerRules(
            target_unit_price=80,
            max_unit_price=100,
            max_delivery_days=11,
            allowed_payment_terms=("NET_45", "NET_30"),
        ),
        preferred_payment_term="NET_45",
        scoring_preset=ScoringPreset.CUSTOM,
        weights=ScoringWeights(price=50, delivery=50, payment=0),
        vendors=[(key, key.title(), "LIVE_HUMAN" if key == live else "AI") for key in keys],
        now=NOW,
        owner_digest=sha256(buyer["Authorization"].split()[1].encode()).hexdigest(),
    )
    repo.transition_rfq_status(identifier, expected_version=1, new_status="Negotiating", now=NOW)
    return repo, identifier, {t.vendor_key: t.id for t in repo.get_rfq_bundle(identifier).threads}


def _quote(
    repo: AuditRepository,
    rfq: str,
    thread: str,
    round_number: int,
    price: float | None,
    days: int | None = 6,
    term: str | None = "NET_45",
    *,
    actor: str = "VENDOR_AI",
    action: str = "COUNTER_OFFER",
    status: str = "PASSED",
    violations: list[str] | None = None,
) -> str:
    return repo.record_round(
        rfq_id=rfq,
        thread_id=thread,
        round_number=round_number,
        actor=actor,
        action=action,
        unit_price=price,
        delivery_days=days,
        payment_terms=term,
        guardrail_status=status,
        guardrail_violations=violations,
        now=NOW,
    ).id


def _final_offer(
    repo: AuditRepository,
    rfq: str,
    thread: str,
    price: float = 90,
    *,
    round_number: int = 2,
) -> str:
    round_id = _quote(repo, rfq, thread, round_number, price)
    repo.update_thread(
        thread,
        expected_version=1,
        status="Converged",
        current_round=round_number,
        latest_unit_price=price,
        latest_delivery_days=6,
        latest_payment_terms="NET_45",
        now=NOW,
    )
    return round_id


def _finish(repo: AuditRepository, rfq: str, status: str = "PendingApproval") -> None:
    repo.transition_rfq_status(rfq, expected_version=2, new_status=status, now=NOW)


def _decide(
    client: TestClient, buyer: dict[str, str], base: str, key: str, body: dict[str, Any]
) -> Response:
    return client.post(base + "/decision", headers=buyer | {"Idempotency-Key": key}, json=body)


def test_comparison_uses_same_supplier_round_one_and_existing_score_tie_break(
    buyer_app: tuple[TestClient, dict[str, str]],
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "zeta", "alpha")
    _quote(repo, rfq, threads["alpha"], 1, 81, actor="BUYER_AI")
    original_id = _quote(
        repo,
        rfq,
        threads["alpha"],
        1,
        110,
        8,
        "UPFRONT",
        status="BLOCKED",
        violations=["EXCEEDS_MAX_BUDGET", "DISALLOWED_PAYMENT_TERMS"],
    )
    final_id = _final_offer(repo, rfq, threads["alpha"])
    _quote(repo, rfq, threads["zeta"], 1, 91)
    _final_offer(repo, rfq, threads["zeta"])
    _finish(repo, rfq)
    response = client.get(f"/api/v1/rfqs/{rfq}", headers=buyer)
    assert response.status_code == 200, response.text
    snapshot = response.json()
    first, second = snapshot["rankedOffers"]
    assert [first["vendorKey"], second["vendorKey"]] == ["alpha", "zeta"]
    assert first["compositeScore"] == second["compositeScore"] == 50
    assert snapshot["closestRejectedOffers"] == []
    assert first["comparison"] == {
        "roundOne": {
            "roundId": original_id,
            "roundNumber": 1,
            "unitPrice": 110,
            "deliveryDays": 8,
            "paymentTerms": "UPFRONT",
            "utilityScore": 15,
            "guardrailStatus": "BLOCKED",
        },
        "finalOffer": {
            "roundId": final_id,
            "roundNumber": 2,
            "unitPrice": 90,
            "deliveryDays": 6,
            "paymentTerms": "NET_45",
            "utilityScore": 50,
            "guardrailStatus": "PASSED",
        },
        "unitPriceSavings": 20,
        "utilityImprovementPoints": 35,
    }
    assert second["comparison"]["unitPriceSavings"] == 1
    assert second["comparison"]["utilityImprovementPoints"] == 2.5


def test_historical_human_acceptance_uses_the_prior_vendor_record(
    buyer_app: tuple[TestClient, dict[str, str]],
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "seat", live="seat")
    thread = threads["seat"]
    quoted = _quote(repo, rfq, thread, 1, 88, actor="HUMAN_VENDOR", action="OFFER")
    _quote(repo, rfq, thread, 2, 88, actor="BUYER_AI", action="ACCEPT")
    repo.update_thread(
        thread,
        expected_version=1,
        status="Converged",
        current_round=2,
        latest_unit_price=88,
        latest_delivery_days=6,
        latest_payment_terms="NET_45",
        now=NOW,
    )
    _finish(repo, rfq)
    result = client.get(f"/api/v1/rfqs/{rfq}", headers=buyer).json()["rankedOffers"][0][
        "comparison"
    ]
    assert result["finalOffer"]["roundId"] == result["roundOne"]["roundId"] == quoted
    assert result["utilityImprovementPoints"] == result["unitPriceSavings"] == 0


@pytest.mark.parametrize("evidence", ["missing", "blocked", "mismatched"])
def test_unverified_final_round_cannot_rank_or_be_approved(
    buyer_app: tuple[TestClient, dict[str, str]],
    evidence: str,
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "alpha", "unverified")
    _final_offer(repo, rfq, threads["alpha"])
    thread = threads["unverified"]
    if evidence == "blocked":
        _quote(repo, rfq, thread, 2, 105, status="BLOCKED", violations=["EXCEEDS_MAX_BUDGET"])
    if evidence == "mismatched":
        _quote(repo, rfq, thread, 2, 95)
    repo.update_thread(
        thread,
        expected_version=1,
        status="Converged",
        current_round=2,
        latest_unit_price=80,
        latest_delivery_days=6,
        latest_payment_terms="NET_45",
        now=NOW,
    )
    _finish(repo, rfq)
    base = f"/api/v1/rfqs/{rfq}"
    snapshot = client.get(base, headers=buyer).json()
    assert [item["vendorKey"] for item in snapshot["rankedOffers"]] == ["alpha"]
    response = _decide(
        client,
        buyer,
        base,
        "unsafe",
        {
            "decision": "SWITCH_AND_APPROVE",
            "selectedThreadId": thread,
            "expectedVersion": snapshot["version"],
        },
    )
    assert response.status_code == 422
    assert client.get(base, headers=buyer).json() == snapshot


@pytest.mark.parametrize(
    "opening", ["missing", "malformed", "incomplete", "unknown-payment", "injection", "walk"]
)
def test_unusable_round_one_stays_null(
    buyer_app: tuple[TestClient, dict[str, str]],
    opening: str,
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "alpha")
    thread = threads["alpha"]
    _quote(repo, rfq, thread, 1, 80, actor="BUYER_AI")
    if opening == "malformed":
        _quote(repo, rfq, thread, 1, 88, status="MALFORMED", action="BLOCKED")
    if opening == "incomplete":
        _quote(repo, rfq, thread, 1, 88, days=None)
    if opening == "unknown-payment":
        _quote(repo, rfq, thread, 1, 88, term="NET_120")
    if opening == "injection":
        _quote(repo, rfq, thread, 1, 88, status="BLOCKED", violations=["PROMPT_INJECTION_DETECTED"])
    if opening == "walk":
        _quote(repo, rfq, thread, 1, 88, status="WALK_AWAY", action="WALK_AWAY")
    _final_offer(repo, rfq, thread)
    _finish(repo, rfq)
    comparison = client.get(f"/api/v1/rfqs/{rfq}", headers=buyer).json()["rankedOffers"][0][
        "comparison"
    ]
    assert comparison["roundOne"] is None
    assert comparison["unitPriceSavings"] is None
    assert comparison["utilityImprovementPoints"] is None
    assert comparison["finalOffer"]["roundNumber"] == 2


def test_no_deal_orders_only_genuine_rejected_commercial_quotes(
    buyer_app: tuple[TestClient, dict[str, str]],
) -> None:
    client, buyer = buyer_app
    keys = ("over", "near", "many", "terms", "tie", "inject", "bad", "walk", "timeout", "error")
    repo, rfq, threads = _seed(client, buyer, *keys)
    price = "EXCEEDS_MAX_BUDGET"
    delivery = "EXCEEDS_MAX_DELIVERY"
    term = "DISALLOWED_PAYMENT_TERMS"
    inputs = {
        "over": (115, 7, "NET_45", [price]),
        "near": (99, 12, "NET_45", [delivery]),
        "many": (101, 12, "UPFRONT", [price, delivery, term]),
        "terms": (99, 10, "NET_60", [term]),
        "tie": (99, 12, "NET_45", [delivery]),
        "inject": (101, 7, "NET_45", [price, "PROMPT_INJECTION_DETECTED"]),
        "walk": (101, 7, "NET_45", [price]),
        "timeout": (101, 7, "NET_45", [price]),
        "error": (101, 7, "NET_45", [price]),
    }
    for key, (unit_price, days, payment, codes) in inputs.items():
        _quote(
            repo,
            rfq,
            threads[key],
            1,
            unit_price,
            days,
            payment,
            status="BLOCKED",
            violations=codes,
        )
    _quote(repo, rfq, threads["bad"], 1, None, status="MALFORMED", action="BLOCKED")
    better = _quote(repo, rfq, threads["over"], 2, 108, status="BLOCKED", violations=[price])
    for key in keys:
        status = {"walk": "WalkedAway", "timeout": "TimedOut", "error": "Error"}.get(
            key, "InvalidOrBlocked"
        )
        repo.update_thread(threads[key], expected_version=1, status=status, now=NOW)
    _finish(repo, rfq, "NoDeal")
    body = client.get(f"/api/v1/rfqs/{rfq}", headers=buyer).json()
    rejected = body["closestRejectedOffers"]
    assert body["rankedOffers"] == []
    assert [item["vendorKey"] for item in rejected] == ["over", "near", "tie", "terms", "many"]
    assert rejected[0]["roundId"] == better
    assert rejected[0]["violations"] == [
        {"code": price, "actual": 108, "maximum": 100, "excess": 8}
    ]
    assert rejected[1]["violations"] == [
        {"code": delivery, "actual": 12, "maximum": 11, "excess": 1}
    ]
    assert rejected[3]["violations"] == [
        {"code": term, "actual": "NET_60", "allowed": ["NET_45", "NET_30"]}
    ]
    assert [v["code"] for v in rejected[4]["violations"]] == [price, delivery, term]
    assert len(body["rounds"]) == len(keys) + 1


@pytest.mark.parametrize(
    ("action", "selection", "status", "winner"),
    [
        ("APPROVE_RECOMMENDED", None, "Approved", "alpha"),
        ("SWITCH_AND_APPROVE", "beta", "Approved", "beta"),
        ("REJECT_ALL", None, "Rejected", None),
    ],
)
def test_decisions_validate_version_and_select_only_authorized_choices(
    buyer_app: tuple[TestClient, dict[str, str]],
    action: str,
    selection: str | None,
    status: str,
    winner: str | None,
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "alpha", "beta", "blocked")
    _final_offer(repo, rfq, threads["alpha"], 88)
    _final_offer(repo, rfq, threads["beta"], 90)
    _finish(repo, rfq)
    base = f"/api/v1/rfqs/{rfq}"
    version = client.get(base, headers=buyer).json()["version"]
    recommended = {"decision": "APPROVE_RECOMMENDED", "expectedVersion": version}
    switch = recommended | {"decision": "SWITCH_AND_APPROVE"}
    cases = [
        ({"decision": "REJECT_ALL"}, 422),
        (recommended | {"selectedThreadId": threads["beta"]}, 422),
        (switch, 422),
        (switch | {"selectedThreadId": threads["alpha"]}, 422),
        (switch | {"selectedThreadId": threads["blocked"]}, 422),
        (switch | {"selectedThreadId": "foreign"}, 422),
        (recommended | {"expectedVersion": version - 1}, 409),
    ]
    for index, (invalid, error_status) in enumerate(cases):
        response = _decide(client, buyer, base, f"invalid-{index}", invalid)
        assert response.status_code == error_status
        assert response.json()["error"]["code"] == (
            "STATE_CONFLICT" if error_status == 409 else "VALIDATION_ERROR"
        )
    body: dict[str, Any] = {"decision": action, "expectedVersion": version, "reason": "Confirmed"}
    if selection is not None:
        body["selectedThreadId"] = threads[selection]
    assert _decide(client, _buyer(), base, "final", body).status_code == 403
    result = _decide(client, buyer, base, "final", body)
    assert result.status_code == 200
    final = result.json()
    assert final["status"] == status
    assert final["version"] == version + 1
    assert final["winningThreadId"] == (threads[winner] if winner else None)
    assert final["events"][-1]["payload"]["decisionAction"] == action
    assert _decide(client, buyer, base, "final", body).content == result.content
    assert _decide(client, buyer, base, "final", body | {"reason": "changed"}).status_code == 422
    locked = _decide(client, buyer, base, "new", body | {"expectedVersion": version + 1})
    assert locked.status_code == 409 and locked.json()["error"]["code"] == "RFQ_IMMUTABLE"
    with pytest.raises(ImmutableRfqError):
        repo.update_thread(threads["alpha"], expected_version=2, status="Error")
    assert client.get(base, headers=buyer).json() == final
    assert client.post(base + "/owner/revoke", headers=buyer).status_code == 204
    assert _decide(client, buyer, base, "final", body).status_code == 403


@pytest.mark.parametrize("same_intent", [False, True])
def test_concurrent_decisions_commit_one_outcome_and_one_audit(
    buyer_app: tuple[TestClient, dict[str, str]],
    same_intent: bool,
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "alpha")
    _final_offer(repo, rfq, threads["alpha"])
    _finish(repo, rfq)
    base = f"/api/v1/rfqs/{rfq}"
    start = Barrier(2)

    def decide(action: str) -> Response:
        start.wait(timeout=10)
        return _decide(client, buyer, base, action, {"decision": action, "expectedVersion": 3})

    actions = ["REJECT_ALL", "REJECT_ALL" if same_intent else "APPROVE_RECOMMENDED"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(decide, actions))
    assert sorted(response.status_code for response in responses) == [
        200,
        200 if same_intent else 409,
    ]
    if same_intent:
        assert responses[0].content == responses[1].content
    winner = next(response.json() for response in responses if response.status_code == 200)
    assert client.get(base, headers=buyer).json() == winner
    events = [
        event
        for event in winner["events"]
        if event["eventType"] in {"RFQ_STATUS_APPROVED", "RFQ_STATUS_REJECTED"}
    ]
    assert len(events) == 1
    assert events[0]["cursor"] == winner["lastEventCursor"]


@pytest.mark.parametrize("interrupted_write", ["_add_event", "complete_idempotency"])
def test_interrupted_write_rolls_back_decision_audit_and_claim(
    buyer_app: tuple[TestClient, dict[str, str]],
    interrupted_write: str,
) -> None:
    client, buyer = buyer_app
    repo, rfq, threads = _seed(client, buyer, "alpha")
    _final_offer(repo, rfq, threads["alpha"])
    _finish(repo, rfq)
    base = f"/api/v1/rfqs/{rfq}"
    before = client.get(base, headers=buyer).json()
    body = {"decision": "REJECT_ALL", "expectedVersion": before["version"]}
    with (
        patch.object(repo, interrupted_write, side_effect=RuntimeError("Fixture write failed")),
        pytest.raises(RuntimeError, match="Fixture write failed"),
    ):
        _decide(client, buyer, base, "retry", body)
    assert client.get(base, headers=buyer).json() == before
    assert _decide(client, buyer, base, "retry", body).json()["status"] == "Rejected"


@pytest.mark.parametrize("status", ["NoDeal", "Failed", "Rejected"])
def test_linked_recovery_preserves_history_payment_and_custom_weights(
    buyer_app: tuple[TestClient, dict[str, str]],
    status: str,
) -> None:
    client, buyer = buyer_app
    repo, rfq, _ = _seed(client, buyer, "alpha")
    _finish(repo, rfq, status)
    base = f"/api/v1/rfqs/{rfq}"
    before = client.get(base, headers=buyer).json()
    operation = base + "/rerun"
    assert (
        client.post(
            operation, headers=_buyer() | {"Idempotency-Key": "foreign"}, json={}
        ).status_code
        == 403
    )
    first = client.post(
        operation, headers=buyer | {"Idempotency-Key": "child"}, json={"maxUnitPrice": 105}
    )
    if status == "Rejected":
        assert first.status_code == 409
    else:
        assert first.status_code == 201
        assert first.json()["parentRfqId"] == rfq
        child = client.get(f"/api/v1/rfqs/{first.json()['id']}", headers=buyer).json()
        for field in (
            "allowedPaymentTerms",
            "preferredPaymentTerm",
            "scoringPreset",
            "weightPrice",
            "weightDelivery",
            "weightPayment",
        ):
            assert child[field] == before[field]
        assert child["maxUnitPrice"] == 105
        invalid = client.post(
            operation,
            headers=buyer | {"Idempotency-Key": "payment-edit"},
            json={"allowedPaymentTerms": ["UPFRONT"]},
        )
        assert invalid.status_code == 422
        for body, expected in [
            ({"scoringPreset": "CUSTOM"}, [50, 50, 0]),
            (
                {
                    "scoringPreset": "CUSTOM",
                    "customWeights": {"price": 0, "delivery": 100, "payment": 0},
                },
                [0, 100, 0],
            ),
            ({"scoringPreset": "LOWEST_COST"}, [75, 15, 10]),
        ]:
            made = client.post(
                operation, headers=buyer | {"Idempotency-Key": str(expected)}, json=body
            )
            assert made.status_code == 201
            view = client.get(f"/api/v1/rfqs/{made.json()['id']}", headers=buyer).json()
            assert [
                view[field] for field in ("weightPrice", "weightDelivery", "weightPayment")
            ] == expected
    assert client.get(base, headers=buyer).json() == before
