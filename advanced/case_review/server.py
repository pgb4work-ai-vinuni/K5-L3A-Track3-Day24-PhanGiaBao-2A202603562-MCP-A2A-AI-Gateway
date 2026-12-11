"""MCP server `case-review`: người vận hành duyệt kết quả của agent trước khi nộp.

- Chỉ ĐỌC `outputs/` và `traces/trace.jsonl`; không gọi Evidence Gateway, không tạo `ev_...`.
- Ghi duy nhất vào `review/flags.jsonl` (qua `flag_case`, chỉ UI được gọi).
- `review_case` gắn UI `ui://case-review/review.html` (MCP Apps, `io.modelcontextprotocol/ui`).
"""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent

from student_agent.cases import CASE_ID_PATTERN

REVIEW_URI = "ui://case-review/review.html"
REASON_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,79}$")
HTML_PATH = Path(__file__).with_name("review.html")

# Chỉ các field quan sát được của trace được đưa lên UI (không có prompt/suy luận).
TIMELINE_FIELDS = ("occurred_at", "actor", "event_type", "target", "decision_code", "tool_name")


class CaseStore:
    """Đọc output/trace của một lần chạy và ghi cờ duyệt. Không có I/O nào khác."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.outputs = self.root / "outputs"
        self.trace_path = self.root / "traces" / "trace.jsonl"
        self.flags_path = self.root / "review" / "flags.jsonl"
        self._lock = threading.Lock()

    # ---- validation (chặn path traversal trước khi chạm vào file) --------------------------
    @staticmethod
    def check_case_id(case_id: str) -> str:
        if not isinstance(case_id, str) or not CASE_ID_PATTERN.fullmatch(case_id):
            raise ToolError(f"invalid case_id {case_id!r}: must match {CASE_ID_PATTERN.pattern}")
        return case_id

    @staticmethod
    def check_reason_code(reason_code: str) -> str:
        if not isinstance(reason_code, str) or not REASON_CODE_PATTERN.fullmatch(reason_code):
            raise ToolError(
                f"invalid reason_code {reason_code!r}: must match {REASON_CODE_PATTERN.pattern}"
            )
        return reason_code

    # ---- reads -----------------------------------------------------------------------------
    def output(self, case_id: str) -> dict[str, Any]:
        path = self.outputs / f"{self.check_case_id(case_id)}.json"
        if path.resolve().parent != self.outputs.resolve() or not path.is_file():
            raise ToolError(f"no output for {case_id}: run `day24 run` first")
        return json.loads(path.read_text(encoding="utf-8"))

    def case_ids(self) -> list[str]:
        if not self.outputs.is_dir():
            return []
        stems = (p.stem for p in self.outputs.glob("*.json"))
        return sorted(s for s in stems if CASE_ID_PATTERN.fullmatch(s))

    def trace_events(self, case_id: str) -> list[dict[str, Any]]:
        if not self.trace_path.is_file():
            return []
        events = []
        with self.trace_path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                event = json.loads(line)
                if event.get("case_id") == case_id:
                    events.append(event)
        return sorted(events, key=lambda e: e.get("occurred_at", ""))

    def flags(self) -> list[dict[str, Any]]:
        if not self.flags_path.is_file():
            return []
        with self.flags_path.open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    # ---- write (idempotent) ----------------------------------------------------------------
    def add_flag(self, case_id: str, reason_code: str) -> tuple[dict[str, Any], bool]:
        self.check_case_id(case_id)
        self.check_reason_code(reason_code)
        self.output(case_id)  # chỉ đánh dấu case có output thật
        with self._lock:
            for flag in self.flags():
                if flag["case_id"] == case_id and flag["reason_code"] == reason_code:
                    return flag, False
            flag = {
                "case_id": case_id,
                "reason_code": reason_code,
                "flagged_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            }
            self.flags_path.parent.mkdir(parents=True, exist_ok=True)
            with self.flags_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(flag, ensure_ascii=False) + "\n")
            return flag, True


def build_review(store: CaseStore, case_id: str) -> dict[str, Any]:
    """structuredContent của `review_case`: kết luận, refund, timeline, liên kết evidence."""
    output = store.output(case_id)
    events = store.trace_events(case_id)
    timeline = [{k: e.get(k) for k in TIMELINE_FIELDS} for e in events]

    consumed: dict[str, list[dict[str, str]]] = {}
    for e in events:
        if e.get("event_type") == "tool_result_consumed":
            for ref in e.get("evidence_refs") or []:
                consumed.setdefault(ref, []).append(
                    {"actor": e.get("actor", ""), "tool_name": e.get("tool_name") or ""}
                )
    evidence = []
    for ref in output.get("evidence_refs", []):
        users = consumed.get(ref, [])
        evidence.append({
            "evidence_ref": ref,
            "linked": bool(users),
            "consumed_by": sorted({u["actor"] for u in users}),
            "tools": sorted({u["tool_name"] for u in users if u["tool_name"]}),
        })
    finance = output.get("financial_resolution", {})
    return {
        "case_id": case_id,
        "assessment": output.get("assessment", {}),
        "recommended_refund_brl": finance.get("recommended_refund_brl", 0),
        "refund_lines": finance.get("refund_lines", []),
        "responsible_parties": output.get("root_cause_analysis", {}).get("responsible_parties", []),
        "data_conflicts": output.get("data_conflicts", []),
        "resolution_actions": output.get("resolution_actions", []),
        "timeline": timeline,
        "evidence": evidence,
        "unlinked_refs": [e["evidence_ref"] for e in evidence if not e["linked"]],
        "flags": [f for f in store.flags() if f["case_id"] == case_id],
    }


def review_text(review: dict[str, Any]) -> str:
    """Bản text cho host không hỗ trợ MCP Apps (SEP-2133: degrade gracefully)."""
    a = review["assessment"]
    lines = [
        f"{review['case_id']}: {a.get('primary_issue')} / {a.get('case_status')} "
        f"(confidence {a.get('confidence')})",
        f"Refund: {review['recommended_refund_brl']} BRL in {len(review['refund_lines'])} line(s)",
        "Responsible: " + (", ".join(
            f"{p['party_type']}:{p['party_id'] or '-'}" for p in review["responsible_parties"]
        ) or "none"),
        f"Data conflicts: {len(review['data_conflicts'])}",
        f"Trace events: {len(review['timeline'])}",
    ]
    for ev in review["evidence"]:
        who = ", ".join(ev["consumed_by"]) or "NOT LINKED (no tool_result_consumed)"
        lines.append(f"  {ev['evidence_ref']} <- {who}")
    if review["unlinked_refs"]:
        lines.append(f"WARNING: {len(review['unlinked_refs'])} cited ref(s) not linked in trace")
    return "\n".join(lines)


def build_server(root: Path | str = ".") -> MCPServer:
    store = CaseStore(Path(root))
    apps = Apps()

    @apps.tool(
        resource_uri=REVIEW_URI,
        name="review_case",
        description="Review one case: assessment, refund lines, responsible parties, data "
        "conflicts, trace timeline and which agent consumed each cited evidence_ref.",
    )
    def review_case(case_id: str) -> CallToolResult:
        review = build_review(store, case_id)
        return CallToolResult(
            content=[TextContent(type="text", text=review_text(review))],
            structured_content=review,
        )

    @apps.tool(
        resource_uri=REVIEW_URI,
        visibility=["app"],
        name="flag_case",
        description="Flag a case for human re-review (UI only). Idempotent per "
        "(case_id, reason_code); writes review/flags.jsonl, never outputs/.",
    )
    def flag_case(case_id: str, reason_code: str) -> CallToolResult:
        flag, created = store.add_flag(case_id, reason_code)
        state = "flagged" if created else "already flagged"
        return CallToolResult(
            content=[TextContent(type="text", text=f"{case_id} {state}: {reason_code}")],
            structured_content={"flag": flag, "created": created},
        )

    apps.add_html_resource(
        REVIEW_URI,
        HTML_PATH.read_text(encoding="utf-8"),
        name="case-review",
        title="Case review",
        description="Operator review screen for one investigated case.",
        prefers_border=True,
    )

    server = MCPServer(
        "case-review",
        instructions="Read-only review of agent outputs and traces. Use list_cases, then "
        "review_case(case_id). Flagging is done by the operator in the UI.",
        extensions=[apps],
    )

    @server.tool(description="List investigated cases with their primary issue and refund.")
    def list_cases() -> dict[str, Any]:
        flagged = {f["case_id"] for f in store.flags()}
        cases = []
        for case_id in store.case_ids():
            out = store.output(case_id)
            a = out.get("assessment", {})
            cases.append({
                "case_id": case_id,
                "primary_issue": a.get("primary_issue"),
                "case_status": a.get("case_status"),
                "confidence": a.get("confidence"),
                "recommended_refund_brl": out.get("financial_resolution", {}).get(
                    "recommended_refund_brl", 0),
                "flagged": case_id in flagged,
            })
        return {"count": len(cases), "cases": cases}

    @server.tool(description="List cases flagged by the operator for re-review.")
    def list_flagged() -> dict[str, Any]:
        flags = store.flags()
        return {"count": len(flags), "flags": flags}

    return server
