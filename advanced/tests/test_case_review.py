"""Bonus 1 · MCP Apps: test `case-review` bằng client in-process (`mcp.Client(server)`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from case_review import REVIEW_URI, build_server
from mcp import Client

APP_MIME = "text/html;profile=mcp-app"
REF_ORDER = "ev_MOCK_order_ref_000000000001"
REF_PAY = "ev_MOCK_payment_ref_00000000001"
REF_ORPHAN = "ev_MOCK_orphan_ref_000000000001"


def _output(case_id: str, refs: list[str]) -> dict[str, Any]:
    return {
        "schema_version": "day24-l3a-output-v2",
        "case_id": case_id,
        "assessment": {"primary_issue": "canceled_order_paid", "case_status": "action_required",
                       "confidence": 0.9},
        "affected_entities": {"order_ids": ["o1"], "item_ids": [], "seller_ids": [],
                              "payment_references": ["pay1"], "shipment_ids": []},
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": "ORDER_CANCELED_AFTER_PAYMENT", "rank": 1}],
            "responsible_parties": [{"party_type": "platform", "party_id": None}]},
        "evidence_refs": refs,
        "data_conflicts": [],
        "financial_resolution": {"currency": "BRL", "recommended_refund_brl": 12.0,
                                 "refund_lines": [{"reason_code": "CANCELED_ORDER_REFUND",
                                                   "amount_brl": 12.0, "entity_id": "o1"}]},
        "resolution_actions": ["REFUND_FULL_CAPTURED_AMOUNT"],
    }


def _event(case_id: str, event_type: str, actor: str, at: str, **extra: Any) -> dict[str, Any]:
    return {"schema_version": "day24-trace-event-v1", "event_id": f"evt_{at[-6:]}xxxxxxxx",
            "case_id": case_id, "event_type": event_type, "occurred_at": at, "actor": actor,
            **extra}


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / "outputs").mkdir()
    (tmp_path / "traces").mkdir()
    # CASE_A: REF_ORPHAN được trích trong output nhưng không có tool_result_consumed
    (tmp_path / "outputs" / "CASE_A.json").write_text(
        json.dumps(_output("CASE_A", [REF_ORDER, REF_PAY, REF_ORPHAN])), encoding="utf-8")
    (tmp_path / "outputs" / "CASE_B.json").write_text(
        json.dumps(_output("CASE_B", [])), encoding="utf-8")
    events = [
        _event("CASE_A", "case_received", "coordinator", "2026-12-10T00:00:01Z"),
        _event("CASE_A", "task_assigned", "coordinator", "2026-12-10T00:00:02Z",
               target="order-agent", decision_code="LOOKUP_ORDER"),
        _event("CASE_A", "tool_result_consumed", "order-agent", "2026-12-10T00:00:03Z",
               tool_name="get_order", evidence_refs=[REF_ORDER]),
        _event("CASE_A", "tool_result_consumed", "payment-agent", "2026-12-10T00:00:04Z",
               tool_name="get_payments", evidence_refs=[REF_PAY]),
        _event("CASE_A", "handoff", "payment-agent", "2026-12-10T00:00:05Z",
               target="coordinator", decision_code="CAPTURES_1"),
        _event("CASE_A", "verification_completed", "verifier", "2026-12-10T00:00:06Z",
               decision_code="PASS"),
        _event("CASE_B", "case_received", "coordinator", "2026-12-10T00:00:07Z"),
    ]
    (tmp_path / "traces" / "trace.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return tmp_path


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def _meta(obj: Any) -> dict[str, Any]:
    return obj.model_dump(by_alias=True, exclude_none=True).get("_meta") or {}


def test_tools_carry_ui_meta(root: Path) -> None:
    async def go() -> dict[str, Any]:
        async with Client(build_server(root)) as client:
            return {t.name: t for t in (await client.list_tools()).tools}

    tools = run(go())
    assert {"review_case", "flag_case", "list_cases", "list_flagged"} <= set(tools)
    assert _meta(tools["review_case"])["ui"]["resourceUri"] == REVIEW_URI
    assert _meta(tools["flag_case"])["ui"]["visibility"] == ["app"]
    assert "ui" not in _meta(tools["list_cases"])


def test_ui_resource_is_html_with_app_mime(root: Path) -> None:
    async def go() -> Any:
        async with Client(build_server(root)) as client:
            return await client.read_resource(REVIEW_URI)

    content = run(go()).contents[0]
    assert content.mime_type == APP_MIME
    assert content.text.lstrip().startswith("<!DOCTYPE html>")
    # UI tự chứa và an toàn: không tải script ngoài, không innerHTML, kiểm nguồn message
    assert "<script src" not in content.text
    assert "innerHTML" not in content.text
    assert "event.source !== window.parent" in content.text


def test_review_case_links_evidence_and_detects_unlinked_ref(root: Path) -> None:
    async def go() -> Any:
        async with Client(build_server(root)) as client:
            return await client.call_tool("review_case", {"case_id": "CASE_A"})

    result = run(go())
    assert not result.is_error
    review = result.structured_content
    by_ref = {e["evidence_ref"]: e for e in review["evidence"]}
    assert by_ref[REF_ORDER]["consumed_by"] == ["order-agent"]
    assert by_ref[REF_PAY]["tools"] == ["get_payments"]
    assert review["unlinked_refs"] == [REF_ORPHAN]
    assert [t["event_type"] for t in review["timeline"]][0] == "case_received"
    assert all(t for t in review["timeline"])  # chỉ field quan sát được
    assert review["recommended_refund_brl"] == 12.0
    text = result.content[0].text  # bản text cho host không hỗ trợ Apps
    assert "NOT LINKED" in text and "CASE_A" in text


@pytest.mark.parametrize("bad", ["../secrets", "..\\secrets", "CASE_A/../../x", "a", ""])
def test_path_traversal_case_id_is_rejected(root: Path, bad: str) -> None:
    async def go() -> Any:
        async with Client(build_server(root)) as client:
            return await client.call_tool("review_case", {"case_id": bad})

    result = run(go())
    assert result.is_error
    assert "invalid case_id" in result.content[0].text


def test_flag_case_is_idempotent_and_never_touches_outputs(root: Path) -> None:
    before = {p.name: p.read_bytes() for p in (root / "outputs").iterdir()}

    async def go() -> list[Any]:
        async with Client(build_server(root)) as client:
            first = await client.call_tool(
                "flag_case", {"case_id": "CASE_A", "reason_code": "WRONG_REFUND_AMOUNT"})
            second = await client.call_tool(
                "flag_case", {"case_id": "CASE_A", "reason_code": "WRONG_REFUND_AMOUNT"})
            other = await client.call_tool(
                "flag_case", {"case_id": "CASE_A", "reason_code": "NEEDS_HUMAN_REVIEW"})
            listed = await client.call_tool("list_flagged", {})
            return [first, second, other, listed]

    first, second, other, listed = run(go())
    assert first.structured_content["created"] is True
    assert second.structured_content["created"] is False
    assert other.structured_content["created"] is True
    lines = (root / "review" / "flags.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert listed.structured_content["count"] == 2
    after = {p.name: p.read_bytes() for p in (root / "outputs").iterdir()}
    assert after == before


@pytest.mark.parametrize("args", [
    {"case_id": "CASE_A", "reason_code": "bad code"},
    {"case_id": "CASE_A", "reason_code": "X"},
    {"case_id": "../secrets", "reason_code": "NEEDS_HUMAN_REVIEW"},
    {"case_id": "CASE_ZZZ", "reason_code": "NEEDS_HUMAN_REVIEW"},
])
def test_flag_case_rejects_bad_input(root: Path, args: dict[str, str]) -> None:
    async def go() -> Any:
        async with Client(build_server(root)) as client:
            return await client.call_tool("flag_case", args)

    assert run(go()).is_error
    assert not (root / "review" / "flags.jsonl").exists()


def test_list_cases_reports_flag_state(root: Path) -> None:
    async def go() -> Any:
        async with Client(build_server(root)) as client:
            await client.call_tool("flag_case",
                                   {"case_id": "CASE_B", "reason_code": "NEEDS_HUMAN_REVIEW"})
            return await client.call_tool("list_cases", {})

    listed = run(go()).structured_content
    assert listed["count"] == 2
    flags = {c["case_id"]: c["flagged"] for c in listed["cases"]}
    assert flags == {"CASE_A": False, "CASE_B": True}
