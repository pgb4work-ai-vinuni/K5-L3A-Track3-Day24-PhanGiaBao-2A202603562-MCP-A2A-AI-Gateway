"""L3A multi-agent workflow: coordinator -> specialist agents -> policy agent -> verifier.

Mọi dữ liệu đi qua MCP (``gateway``). Lời khách chỉ dùng để định tuyến (đoán loại khiếu nại),
không bao giờ dùng làm số liệu. Mỗi evidence được dùng đều ghi ``tool_result_consumed``.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from . import OUTPUT_SCHEMA_VERSION
from .resilience import ResilientGateway
from .trace import TraceWriter

COORDINATOR = "coordinator"
ORDER_AGENT = "order-agent"
PAYMENT_AGENT = "payment-agent"
SHIPMENT_AGENT = "shipment-agent"
REFUND_AGENT = "refund-agent"
POLICY_AGENT = "policy-agent"
VERIFIER = "verifier"

# Từ khoá để coordinator đoán loại khiếu nại (chỉ dùng để chọn agent, không để kết luận).
PAYMENT_CLAIM = re.compile(
    r"charged|charge|payment|amount taken|statement|does not match", re.IGNORECASE
)
LATE_CLAIM = re.compile(r"\blate\b|after the promised|delay", re.IGNORECASE)
NOT_RECEIVED_CLAIM = re.compile(r"never received|not received|did(?:n't| not) receive", re.I)

CONFIDENCE_RULE = 0.9  # kết luận theo luật xác định, đủ evidence
CONFIDENCE_CONTRADICTED = 0.85  # evidence nói ngược lời khách
CONFIDENCE_INSUFFICIENT = 0.4  # thiếu evidence (entity không tồn tại)
CONFIDENCE_DEGRADED = 0.25  # tool lỗi hoặc verifier không qua


def _money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def _day(value: str | None) -> date | None:
    """Ngày lịch của một timestamp 'YYYY-MM-DD HH:MM:SS' (trễ tính theo ngày lịch)."""
    return date.fromisoformat(value[:10]) if value else None


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00").replace("T", " ")[:19])


class CaseContext:
    """Trạng thái của một case: evidence đã nhận (theo nhãn) và các helper ghi trace."""

    def __init__(
        self, case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
    ) -> None:
        self.case = case
        self.cid: str = case["case_id"]
        self.gateway = gateway
        self.trace = trace
        self.refs: dict[str, str] = {}  # nhãn -> evidence_ref đã nhận trong case này
        self.errors: list[str] = []  # tool lỗi (sau khi gateway đã retry)

    # ---- trace helpers -------------------------------------------------------------
    def assign(self, agent: str, code: str) -> None:
        self.trace.emit(case_id=self.cid, event_type="task_assigned", actor=COORDINATOR,
                        target=agent, decision_code=code)

    def handoff(self, agent: str, code: str, labels: list[str] | None = None) -> None:
        refs = [self.refs[x] for x in labels or [] if x in self.refs]
        self.trace.emit(case_id=self.cid, event_type="handoff", actor=agent,
                        target=COORDINATOR, decision_code=code, evidence_refs=refs or None)

    def policy_decided(self, code: str, labels: list[str]) -> None:
        refs = [self.refs[x] for x in labels if x in self.refs]
        self.trace.emit(case_id=self.cid, event_type="policy_decided", actor=POLICY_AGENT,
                        decision_code=code, evidence_refs=refs or None)

    # ---- MCP -------------------------------------------------------------------------
    async def fetch(self, agent: str, tool: str, label: str, **args: str) -> dict[str, Any] | None:
        """Gọi tool qua ResilientGateway; lỗi thì trả None để agent tự hạ cấp kết luận."""
        outcome = await self.gateway.try_call(tool, case_id=self.cid, **args)
        if not outcome.ok or outcome.evidence is None:
            self.errors.append(f"{tool}:{outcome.error_kind}")
            return None
        evidence = outcome.evidence
        self.refs[label] = evidence["evidence_ref"]
        self.trace.emit(case_id=self.cid, event_type="tool_result_consumed", actor=agent,
                        tool_name=tool, evidence_refs=[evidence["evidence_ref"]])
        return evidence["data"]


# ======================================================================================
# Output builder
# ======================================================================================
def _output(
    ctx: CaseContext,
    *,
    issue: str,
    status: str,
    confidence: float,
    causes: list[str],
    parties: list[tuple[str, str | None]],
    cite: list[str],
    refund_lines: list[dict[str, Any]] | None = None,
    actions: list[str] | None = None,
    entities: dict[str, list[str]] | None = None,
    conflicts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    lines = [dict(line, amount_brl=_money(line["amount_brl"])) for line in refund_lines or []]
    base_entities = {"order_ids": [], "item_ids": [], "seller_ids": [],
                     "payment_references": [], "shipment_ids": []}
    for key, values in (entities or {}).items():
        base_entities[key] = list(dict.fromkeys(v for v in values if v))
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "case_id": ctx.cid,
        "assessment": {"primary_issue": issue, "case_status": status,
                       "confidence": round(confidence, 2)},
        "affected_entities": base_entities,
        "root_cause_analysis": {
            "ranked_causes": [{"cause_code": c, "rank": i + 1} for i, c in enumerate(causes)],
            "responsible_parties": [{"party_type": t, "party_id": p} for t, p in parties],
        },
        "evidence_refs": list(dict.fromkeys(ctx.refs[x] for x in cite if x in ctx.refs)),
        "data_conflicts": conflicts or [],
        "financial_resolution": {
            "currency": "BRL",
            "recommended_refund_brl": _money(sum(line["amount_brl"] for line in lines)),
            "refund_lines": lines,
        },
        "resolution_actions": actions or [],
    }


def _insufficient(ctx: CaseContext, cause: str, cite: list[str], *, degraded: bool,
                  order_id: str | None = None) -> dict[str, Any]:
    """Không đủ evidence: không hoàn tiền, không đoán, chỉ trích ref thật đã nhận."""
    return _output(
        ctx, issue="insufficient_evidence", status="needs_investigation",
        confidence=CONFIDENCE_DEGRADED if degraded else CONFIDENCE_INSUFFICIENT,
        causes=[cause], parties=[("unknown", None)], cite=cite,
        actions=["ESCALATE_TO_MANUAL_REVIEW"] if degraded else ["REQUEST_CUSTOMER_ORDER_DETAILS"],
        entities={"order_ids": [order_id]} if order_id else None,
    )


# ======================================================================================
# Specialist agents
# ======================================================================================
async def order_agent(ctx: CaseContext, order_id: str) -> tuple[dict | None, list[dict]]:
    ctx.assign(ORDER_AGENT, "LOOKUP_ORDER")
    order = await ctx.fetch(ORDER_AGENT, "get_order", "order", order_id=order_id)
    if order is None:
        ctx.handoff(ORDER_AGENT, "ORDER_SOURCE_UNAVAILABLE")
        return None, []
    if order.get("found") is False:
        ctx.handoff(ORDER_AGENT, "ORDER_NOT_FOUND", ["order"])
        return order, []
    items_data = await ctx.fetch(ORDER_AGENT, "get_order_items", "items", order_id=order_id)
    items = (items_data or {}).get("items", [])
    ctx.handoff(ORDER_AGENT, f"ORDER_{str(order.get('order_status', 'unknown')).upper()}",
                ["order", "items"])
    return order, items


async def payment_agent(ctx: CaseContext, order_id: str) -> list[dict] | None:
    ctx.assign(PAYMENT_AGENT, "CHECK_PAYMENTS")
    data = await ctx.fetch(PAYMENT_AGENT, "get_payments", "payments", order_id=order_id)
    if data is None:
        ctx.handoff(PAYMENT_AGENT, "PAYMENT_SOURCE_UNAVAILABLE")
        return None
    captured = [p for p in data.get("payments", []) if p.get("status") == "captured"]
    ctx.handoff(PAYMENT_AGENT, f"CAPTURES_{len(captured)}", ["payments"])
    return captured


async def refund_agent(ctx: CaseContext, order_id: str) -> list[dict] | None:
    ctx.assign(REFUND_AGENT, "CHECK_REFUNDS")
    data = await ctx.fetch(REFUND_AGENT, "get_refunds", "refunds", order_id=order_id)
    if data is None:
        ctx.handoff(REFUND_AGENT, "REFUND_SOURCE_UNAVAILABLE")
        return None
    refunds = data.get("refunds", [])
    code = "NO_REFUND" if not refunds else "REFUND_" + str(refunds[-1].get("status")).upper()
    ctx.handoff(REFUND_AGENT, code, ["refunds"])
    return refunds


async def shipment_agent(ctx: CaseContext, order_id: str) -> dict | None:
    ctx.assign(SHIPMENT_AGENT, "CHECK_SHIPMENT")
    data = await ctx.fetch(SHIPMENT_AGENT, "get_shipment", "shipment", order_id=order_id)
    if data is None:
        ctx.handoff(SHIPMENT_AGENT, "SHIPMENT_SOURCE_UNAVAILABLE")
        return None
    code = "SHIPMENT_NOT_FOUND" if data.get("found") is False else (
        "SHIPMENT_" + str(data.get("status", "unknown")).upper())
    ctx.handoff(SHIPMENT_AGENT, code, ["shipment"])
    return data


async def policy_agent(ctx: CaseContext, topic: str) -> dict | None:
    ctx.assign(POLICY_AGENT, f"POLICY_{topic.upper()}")
    data = await ctx.fetch(POLICY_AGENT, "get_policy", f"policy_{topic}", topic=topic)
    ctx.handoff(POLICY_AGENT, "POLICY_FOUND" if data else "POLICY_UNAVAILABLE",
                [f"policy_{topic}"])
    return data


# ======================================================================================
# Business rules per branch (coordinator ghép kết quả của các agent)
# ======================================================================================
async def resolve_canceled_or_unavailable(
    ctx: CaseContext, order: dict, items: list[dict], order_id: str
) -> dict[str, Any]:
    status = order["order_status"]
    refunds = await refund_agent(ctx, order_id)
    if refunds is None:
        return _insufficient(ctx, "REFUND_SOURCE_UNAVAILABLE", ["order"], degraded=True,
                             order_id=order_id)

    if refunds:  # đã có yêu cầu hoàn tiền: xét theo SLA hoàn tiền
        refund = refunds[-1]
        policy = await policy_agent(ctx, "refund_sla")
        if policy is None:
            return _insufficient(ctx, "POLICY_UNAVAILABLE", ["order", "refunds"],
                                 degraded=True, order_id=order_id)
        cite = ["order", "refunds", "policy_refund_sla"]
        entities = {"order_ids": [order_id],
                    "payment_references": [refund.get("payment_reference")]}
        if refund.get("status") == "failed":
            ctx.policy_decided("REISSUE_FAILED_REFUND", ["refunds", "policy_refund_sla"])
            return _output(
                ctx, issue="refund_failed", status="action_required",
                confidence=CONFIDENCE_RULE,
                causes=["REFUND_FAILED_" + str(refund.get("failure_reason", "unknown")).upper(),
                        "PAYMENT_PROVIDER_REFUND_FAILURE"],
                parties=[("payment_provider", None)], cite=cite,
                refund_lines=[{"reason_code": "REFUND_REISSUE",
                               "amount_brl": refund["amount"], "entity_id": refund["refund_id"]}],
                actions=["REISSUE_REFUND", "NOTIFY_CUSTOMER"], entities=entities,
            )
        if refund.get("status") == "pending":
            received = _day(ctx.case.get("received_at"))
            expected = _day(refund.get("expected_by"))
            if received and expected and received <= expected:
                ctx.policy_decided("PENDING_WITHIN_SLA", ["refunds", "policy_refund_sla"])
                return _output(
                    ctx, issue="refund_pending", status="no_action",
                    confidence=CONFIDENCE_RULE,
                    causes=["REFUND_PROCESSING_WITHIN_SLA"], parties=[], cite=cite,
                    actions=["INFORM_CUSTOMER_EXPECTED_REFUND_DATE"], entities=entities,
                )
            ctx.policy_decided("PENDING_PAST_SLA", ["refunds", "policy_refund_sla"])
            return _output(
                ctx, issue="refund_pending", status="needs_investigation",
                confidence=0.5, causes=["REFUND_PENDING_PAST_SLA"],
                parties=[("payment_provider", None)], cite=cite,
                actions=["ESCALATE_TO_MANUAL_REVIEW"], entities=entities,
            )
        # refund đã hoàn tất hoặc trạng thái lạ: không đoán
        return _insufficient(ctx, "REFUND_STATUS_UNRESOLVED", cite, degraded=True,
                             order_id=order_id)

    # chưa có refund: đơn huỷ / hết hàng mà tiền đã bị trừ
    captured = await payment_agent(ctx, order_id)
    if captured is None:
        return _insufficient(ctx, "PAYMENT_SOURCE_UNAVAILABLE", ["order"], degraded=True,
                             order_id=order_id)
    policy = await policy_agent(ctx, "refund")
    if policy is None:
        return _insufficient(ctx, "POLICY_UNAVAILABLE", ["order", "payments"], degraded=True,
                             order_id=order_id)
    total = _money(sum(p["payment_value"] for p in captured))
    canceled = status == "canceled"
    issue = "canceled_order_paid" if canceled else "unavailable_order_paid"
    cite = ["order", "payments", "policy_refund"] + ([] if canceled else ["items"])
    entities = {"order_ids": [order_id],
                "item_ids": [i["item_id"] for i in items],
                "seller_ids": [i["seller_id"] for i in items],
                "payment_references": [p["payment_reference"] for p in captured]}
    if total <= 0:  # không có tiền bị trừ: lời khách không đúng
        return _output(
            ctx, issue="unsupported_claim", status="no_action",
            confidence=CONFIDENCE_CONTRADICTED, causes=["NO_CAPTURED_PAYMENT"], parties=[],
            cite=cite, actions=["EXPLAIN_TO_CUSTOMER"], entities=entities,
        )
    ctx.policy_decided("REFUND_FULL_CAPTURED_AMOUNT", ["payments", "policy_refund"])
    sellers = list(dict.fromkeys(i["seller_id"] for i in items))
    return _output(
        ctx, issue=issue, status="action_required", confidence=CONFIDENCE_RULE,
        causes=["ORDER_CANCELED_AFTER_PAYMENT" if canceled else "ITEM_UNAVAILABLE_AFTER_PAYMENT"],
        parties=[("platform", None)] if canceled
        else [("seller", s) for s in sellers] or [("seller", None)],
        cite=cite,
        refund_lines=[{"reason_code": "CANCELED_ORDER_REFUND" if canceled
                       else "UNAVAILABLE_ORDER_REFUND",
                       "amount_brl": total, "entity_id": order_id}],
        actions=["REFUND_FULL_CAPTURED_AMOUNT", "NOTIFY_CUSTOMER"], entities=entities,
    )


async def resolve_payment_claim(
    ctx: CaseContext, order: dict, items: list[dict], order_id: str
) -> dict[str, Any]:
    captured = await payment_agent(ctx, order_id)
    if captured is None:
        return _insufficient(ctx, "PAYMENT_SOURCE_UNAVAILABLE", ["order"], degraded=True,
                             order_id=order_id)
    policy = await policy_agent(ctx, "payments")
    if policy is None or not items:
        return _insufficient(ctx, "PAYMENT_RULE_INPUTS_MISSING", ["order", "payments", "items"],
                             degraded=True, order_id=order_id)

    expected = _money(sum(i["price"] + i["freight_value"] for i in items))
    total = _money(sum(p["payment_value"] for p in captured))
    cite = ["order", "items", "payments", "policy_payments"]
    entities = {"order_ids": [order_id], "item_ids": [i["item_id"] for i in items],
                "seller_ids": [i["seller_id"] for i in items],
                "payment_references": [p["payment_reference"] for p in captured]}

    # 1) trùng: cùng authorization_id và cùng số tiền -> hoàn các lần capture thừa
    seen: dict[tuple[str, float], dict] = {}
    duplicates: list[dict] = []
    for p in sorted(captured, key=lambda x: (x.get("captured_at") or "", x["payment_sequential"])):
        key = (p.get("authorization_id"), _money(p["payment_value"]))
        if key in seen:
            duplicates.append(p)
        else:
            seen[key] = p
    if duplicates:
        ctx.policy_decided("REFUND_DUPLICATE_CAPTURE", ["payments", "policy_payments"])
        return _output(
            ctx, issue="duplicate_charge", status="action_required", confidence=CONFIDENCE_RULE,
            causes=["DUPLICATE_CAPTURE_SAME_AUTHORIZATION"], parties=[("payment_provider", None)],
            cite=cite,
            refund_lines=[{"reason_code": "DUPLICATE_CAPTURE", "amount_brl": p["payment_value"],
                           "entity_id": p["payment_reference"]} for p in duplicates],
            actions=["REFUND_DUPLICATE_CAPTURE", "NOTIFY_CUSTOMER"],
            entities=dict(entities, payment_references=[p["payment_reference"]
                                                        for p in duplicates]),
        )
    # 2) thu thừa: tổng capture > tiền hàng + phí ship -> hoàn phần chênh lệch
    if total > expected + 0.005:
        diff = _money(total - expected)
        entity = captured[0]["payment_reference"] if len(captured) == 1 else order_id
        ctx.policy_decided("REFUND_OVERCHARGE_DIFFERENCE", ["payments", "policy_payments"])
        return _output(
            ctx, issue="payment_mismatch", status="action_required", confidence=CONFIDENCE_RULE,
            causes=["CAPTURED_ABOVE_ORDER_TOTAL"], parties=[("platform", None)], cite=cite,
            refund_lines=[{"reason_code": "OVERCHARGE_DIFFERENCE", "amount_brl": diff,
                           "entity_id": entity}],
            actions=["REFUND_OVERCHARGE_DIFFERENCE", "NOTIFY_CUSTOMER"], entities=entities,
        )
    # 3) nhiều lần trừ nhưng tổng khớp -> trả nhiều phần hợp lệ
    if len(captured) > 1 and abs(total - expected) < 0.01:
        ctx.policy_decided("SPLIT_PAYMENT_VALID", ["payments", "policy_payments"])
        return _output(
            ctx, issue="valid_split_payment", status="no_action", confidence=CONFIDENCE_RULE,
            causes=["SPLIT_PAYMENT_SUM_MATCHES_ORDER"], parties=[], cite=cite,
            actions=["EXPLAIN_SPLIT_PAYMENT_TO_CUSTOMER"], entities=entities,
        )
    # 4) một lần trừ, đúng số tiền -> lời khách không có cơ sở
    if abs(total - expected) < 0.01:
        return _output(
            ctx, issue="unsupported_claim", status="no_action",
            confidence=CONFIDENCE_CONTRADICTED, causes=["PAYMENT_MATCHES_ORDER_TOTAL"],
            parties=[], cite=cite, actions=["EXPLAIN_TO_CUSTOMER"], entities=entities,
        )
    # tổng capture thấp hơn tiền hàng: không thuộc luật nào -> điều tra thêm
    return _insufficient(ctx, "CAPTURED_BELOW_ORDER_TOTAL", cite, degraded=True,
                         order_id=order_id)


async def resolve_delivery_claim(
    ctx: CaseContext, order: dict, items: list[dict], order_id: str, *, not_received: bool
) -> dict[str, Any]:
    shipment = await shipment_agent(ctx, order_id)
    if shipment is None:
        return _insufficient(ctx, "SHIPMENT_SOURCE_UNAVAILABLE", ["order"], degraded=True,
                             order_id=order_id)
    policy = await policy_agent(ctx, "late_delivery")
    if policy is None:
        return _insufficient(ctx, "POLICY_UNAVAILABLE", ["order", "shipment"], degraded=True,
                             order_id=order_id)
    has_shipment = shipment.get("found") is not False
    order_delivered = order.get("order_delivered_customer_date")
    ship_delivered = shipment.get("delivered_at") if has_shipment else None

    # Xung đột nguồn: hỏi policy data_sources xem nguồn nào được tin
    conflicts: list[dict[str, Any]] = []
    cite_extra: list[str] = []
    delivered = ship_delivered or order_delivered
    if order_delivered and ship_delivered and _day(order_delivered) != _day(ship_delivered):
        ds_policy = await policy_agent(ctx, "data_sources")
        selected = "shipment" if ds_policy is not None else None
        delivered = ship_delivered if selected else None
        conflicts.append({
            "field": "delivered_at",
            "sources": ["order.order_delivered_customer_date", "shipment.delivered_at"],
            "selected_source": "shipment.delivered_at" if selected else None,
            "resolution_code": "CARRIER_TRACKING_AUTHORITATIVE" if selected
            else "UNRESOLVED_SOURCE_CONFLICT",
        })
        cite_extra = ["policy_data_sources"]
        ctx.policy_decided("USE_CARRIER_TRACKING_DATE",
                           ["order", "shipment", "policy_data_sources"])
        if delivered is None:
            return _insufficient(ctx, "UNRESOLVED_DELIVERY_DATE_CONFLICT",
                                 ["order", "shipment"], degraded=True, order_id=order_id)

    cite = ["order", "shipment", "policy_late_delivery"] + cite_extra
    entities = {"order_ids": [order_id],
                "shipment_ids": [shipment.get("shipment_id")] if has_shipment else []}
    # Ngày hẹn: ưu tiên estimated_delivery_date của shipment, thiếu thì lấy của order
    estimated = _day(
        (shipment.get("estimated_delivery_date") if has_shipment else None)
        or order.get("order_estimated_delivery_date")
    )

    if delivered is None:  # chưa có ngày giao trong cả hai nguồn
        return _insufficient(ctx, "NO_DELIVERY_DATE", cite, degraded=False, order_id=order_id)

    late_days = (_day(delivered) - estimated).days if estimated else 0
    if not_received or late_days <= 0:  # đã giao (đúng hạn) -> evidence ngược lời khách
        ctx.policy_decided("CLAIM_CONTRADICTED_BY_DELIVERY", ["shipment", "policy_late_delivery"])
        return _output(
            ctx, issue="unsupported_claim", status="no_action",
            confidence=CONFIDENCE_CONTRADICTED,
            causes=["DELIVERED_PER_CARRIER_TRACKING" if not_received else "DELIVERED_ON_TIME"],
            parties=[], cite=cite, actions=["EXPLAIN_TO_CUSTOMER"], entities=entities,
            conflicts=conflicts,
        )

    # Trễ: seller nếu bàn giao cho hãng vận chuyển sau shipping_limit_date muộn nhất
    if not items or not shipment.get("handed_to_carrier_at"):
        return _insufficient(ctx, "LATE_DELIVERY_INPUTS_MISSING", cite, degraded=True,
                             order_id=order_id)
    handed = _ts(shipment["handed_to_carrier_at"])
    latest_limit = max(_ts(i["shipping_limit_date"]) for i in items)
    seller_late = handed > latest_limit
    freight = _money(sum(i["freight_value"] for i in items))
    entities.update(item_ids=[i["item_id"] for i in items],
                    seller_ids=[i["seller_id"] for i in items])
    cite = ["order", "items", "shipment", "policy_late_delivery"] + cite_extra
    if seller_late:
        late_sellers = [i["seller_id"] for i in items if handed > _ts(i["shipping_limit_date"])]
        parties = [("seller", s) for s in dict.fromkeys(late_sellers)]
        ctx.policy_decided("SELLER_LATE_HANDOVER", ["items", "shipment", "policy_late_delivery"])
    else:
        parties = [("logistics_provider", shipment.get("carrier_id"))]
        ctx.policy_decided("CARRIER_DELAY", ["items", "shipment", "policy_late_delivery"])
    return _output(
        ctx, issue="late_delivery_seller" if seller_late else "late_delivery_logistics",
        status="action_required", confidence=CONFIDENCE_RULE,
        causes=["SELLER_LATE_HANDOVER_TO_CARRIER" if seller_late else "CARRIER_TRANSIT_DELAY"],
        parties=parties, cite=cite,
        refund_lines=[{"reason_code": "LATE_DELIVERY_FREIGHT_REFUND", "amount_brl": freight,
                       "entity_id": order_id}],
        actions=["REFUND_FREIGHT", "NOTIFY_CUSTOMER"]
        + (["NOTIFY_SELLER"] if seller_late else ["NOTIFY_CARRIER"]),
        entities=entities, conflicts=conflicts,
    )


# ======================================================================================
# Verifier: không gọi tool, chỉ kiểm chéo output với evidence đã nhận
# ======================================================================================
def verify(ctx: CaseContext, output: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    fin = output["financial_resolution"]
    assessment = output["assessment"]
    lines_total = _money(sum(line["amount_brl"] for line in fin["refund_lines"]))
    received = set(ctx.refs.values())
    problems: list[str] = []
    if abs(lines_total - fin["recommended_refund_brl"]) > 0.005:
        problems.append("REFUND_LINES_SUM_MISMATCH")
    if assessment["case_status"] == "no_action" and fin["recommended_refund_brl"] > 0:
        problems.append("NO_ACTION_WITH_REFUND")
    if assessment["case_status"] == "action_required" and not output["resolution_actions"]:
        problems.append("ACTION_REQUIRED_WITHOUT_ACTION")
    if not output["evidence_refs"]:
        problems.append("NO_EVIDENCE_CITED")
    if any(ref not in received for ref in output["evidence_refs"]):
        problems.append("UNKNOWN_EVIDENCE_REF")
    if assessment["primary_issue"] == "insufficient_evidence" and (
        fin["recommended_refund_brl"] > 0 or assessment["confidence"] > 0.5
    ):
        problems.append("INSUFFICIENT_EVIDENCE_TOO_CONFIDENT")
    if not 0 <= assessment["confidence"] <= 1:
        problems.append("CONFIDENCE_OUT_OF_RANGE")
    sellers = set(output["affected_entities"]["seller_ids"])
    for party in output["root_cause_analysis"]["responsible_parties"]:
        party_id = party["party_id"]
        if party["party_type"] == "seller" and party_id and party_id not in sellers:
            problems.append("SELLER_NOT_IN_ENTITIES")
    order_ids = ctx.case.get("referenced_order_ids") or []
    if any(o not in order_ids for o in output["affected_entities"]["order_ids"]):
        problems.append("ORDER_OUT_OF_SCOPE")

    if not problems:
        decision = "PASS" if not ctx.errors else "PASS_WITH_TOOL_ERRORS"
        ctx.trace.emit(case_id=ctx.cid, event_type="verification_completed", actor=VERIFIER,
                       decision_code=decision, evidence_refs=output["evidence_refs"][:20] or None)
        return decision, output
    # Không qua: hạ cấp kết luận, không "sửa cho đẹp"
    code = "DOWNGRADED_" + problems[0]
    cite = [label for label, ref in ctx.refs.items() if ref in output["evidence_refs"]]
    degraded = _insufficient(ctx, problems[0], cite, degraded=True,
                             order_id=order_ids[0] if order_ids else None)
    ctx.trace.emit(case_id=ctx.cid, event_type="verification_completed", actor=VERIFIER,
                   decision_code=code[:80], evidence_refs=degraded["evidence_refs"][:20] or None,
                   attributes={"problems": ",".join(problems)[:200]})
    return code, degraded


# ======================================================================================
# Coordinator
# ======================================================================================
async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    ctx = CaseContext(case, gateway, trace)
    order_ids = case.get("referenced_order_ids") or []
    message = case.get("customer_message", "")

    if not order_ids:  # không có order để tra: không gọi tool đoán mò
        ctx.assign(ORDER_AGENT, "NO_ORDER_REFERENCED")
        ctx.handoff(ORDER_AGENT, "NO_ORDER_REFERENCED")
        output = _insufficient(ctx, "NO_ORDER_REFERENCED", [], degraded=False)
        trace.emit(case_id=ctx.cid, event_type="verification_completed", actor=VERIFIER,
                   decision_code="PASS_NO_EVIDENCE")
        return output
    order_id = order_ids[0]

    # 1. Order agent: đơn có tồn tại không, trạng thái, item
    order, items = await order_agent(ctx, order_id)
    if order is None:
        output = _insufficient(ctx, "ORDER_SOURCE_UNAVAILABLE", [], degraded=True,
                               order_id=order_id)
    elif order.get("found") is False:
        # bằng chứng của sự vắng mặt: trích dẫn chính ref get_order found=false
        output = _insufficient(ctx, "ORDER_NOT_FOUND", ["order"], degraded=False,
                               order_id=order_id)
    # 2. Định tuyến theo trạng thái đơn (evidence), rồi theo lời khách
    elif order.get("order_status") in ("canceled", "unavailable"):
        output = await resolve_canceled_or_unavailable(ctx, order, items, order_id)
    elif PAYMENT_CLAIM.search(message):
        output = await resolve_payment_claim(ctx, order, items, order_id)
    elif LATE_CLAIM.search(message) or NOT_RECEIVED_CLAIM.search(message):
        output = await resolve_delivery_claim(
            ctx, order, items, order_id, not_received=bool(NOT_RECEIVED_CLAIM.search(message))
        )
    else:
        output = _insufficient(ctx, "CLAIM_TYPE_UNRECOGNIZED", ["order"], degraded=True,
                               order_id=order_id)

    # 3. Verifier kiểm chéo trước khi chốt
    _, output = verify(ctx, output)
    return output
