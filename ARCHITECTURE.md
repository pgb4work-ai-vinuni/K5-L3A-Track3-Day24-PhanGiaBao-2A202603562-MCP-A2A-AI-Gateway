# Architecture Record · Day 24 · Track 3

Thiết kế của `src/student_agent/workflow.py`. Tài liệu chỉ mô tả quyết định kiểm chứng được qua code,
output và trace; không chứa prompt hay chain-of-thought. Hệ thống không dùng LLM: toàn bộ định tuyến
và kết luận đều theo luật xác định (rules-only).

## 1. System overview

```text
inputs/<case_id>.json
   │  (CLI ghi case_received)
   ▼
Coordinator (solve_case)
   │ 1. task_assigned → Order agent ── get_order, get_order_items
   │ 2. định tuyến theo evidence:
   │      order found=false            → insufficient_evidence
   │      order_status canceled/unavail → Refund agent → (Payment agent) → Policy agent
   │      đơn đã giao + khiếu nại tiền  → Payment agent → Policy agent(payments)
   │      đơn đã giao + khiếu nại giao  → Shipment agent → Policy agent(late_delivery,
   │                                      data_sources nếu hai nguồn lệch)
   │ 3. ghép output nháp
   ▼
Verifier (không gọi tool) ── PASS | DOWNGRADED_<lý do> → verification_completed
   │  (CLI ghi output + case_finalized)
   ▼
outputs/<case_id>.json · traces/trace.jsonl · results/runs.csv

Mọi lời gọi tool: agent → CaseContext.fetch → ResilientGateway.try_call
                  (idempotency + retry) → MCP Evidence Gateway (Bearer MCP_API_KEY)
```

Các case chạy tuần tự (CLI gọi `solve_case` lần lượt). Mỗi case có một `CaseContext` riêng.
Evidence của case nào chỉ dùng trong case đó.

## 2. Agent ownership

| Actor | Input | Trách nhiệm | Tool được gọi | Output/handoff |
| --- | --- | --- | --- | --- |
| Coordinator | `case` (case_id, referenced_order_ids, customer_message) | Giao việc, định tuyến theo `order_status` rồi mới theo từ khoá trong lời khách, ghép kết quả thành output | không gọi tool | `task_assigned` cho từng agent; output nháp gửi verifier |
| Order/item | `order_id` | Đơn có tồn tại không, trạng thái, item, seller, `shipping_limit_date`, giá + phí ship | `get_order`, `get_order_items` | `handoff` `ORDER_NOT_FOUND`, `ORDER_<STATUS>` hoặc `ORDER_SOURCE_UNAVAILABLE` |
| Payment | `order_id` | Các lần capture, `authorization_id`, tổng đã trả | `get_payments` | `handoff` `CAPTURES_<n>` |
| Shipment | `order_id` | Ngày bàn giao cho hãng vận chuyển, ngày giao, carrier | `get_shipment` | `handoff` `SHIPMENT_<STATUS>` / `SHIPMENT_NOT_FOUND` |
| Refund | `order_id` | Trạng thái refund, `expected_by`, `failure_reason` | `get_refunds` | `handoff` `NO_REFUND` / `REFUND_PENDING` / `REFUND_FAILED` |
| Policy | `topic` | Lấy luật nghiệp vụ; ghi luật được áp dụng | `get_policy(topic)` với topic `refund`, `refund_sla`, `payments`, `late_delivery`, `data_sources` | `handoff` `POLICY_FOUND`; `policy_decided` (ví dụ `REFUND_DUPLICATE_CAPTURE`, `SELLER_LATE_HANDOVER`) |
| Verifier | output nháp + tập ref đã nhận trong case | Kiểm invariant (mục 6); không qua thì hạ cấp | không gọi tool | `verification_completed` `PASS`, `PASS_WITH_TOOL_ERRORS` hoặc `DOWNGRADED_<lý do>` |

Quyền gọi tool bị giới hạn theo miền: mỗi hàm agent chỉ gọi tool của miền mình. Coordinator và verifier
không gọi tool nào. Agent chỉ được gọi khi nhánh định tuyến cần nó. Ví dụ, case refund không gọi
`get_shipment`, nên evidence trích dẫn chỉ gồm các miền liên quan.

Luật áp dụng (lấy theo nội dung `get_policy`):

| Điều kiện trên evidence | `primary_issue` | Tiền hoàn | Bên chịu trách nhiệm |
| --- | --- | --- | --- |
| `get_order.found=false` | `insufficient_evidence` | 0 | unknown |
| `canceled`, chưa có refund, có capture | `canceled_order_paid` | toàn bộ capture, entity = order_id | platform |
| `unavailable`, chưa có refund, có capture | `unavailable_order_paid` | toàn bộ capture, entity = order_id | seller |
| refund `failed` | `refund_failed` | `refund.amount`, entity = refund_id | payment_provider |
| refund `pending`, `received_at` ≤ `expected_by` | `refund_pending` (`no_action`) | 0 | — |
| ≥ 2 capture cùng `authorization_id` và cùng số tiền | `duplicate_charge` | các capture thừa, entity = payment_reference | payment_provider |
| tổng capture > Σ(price + freight) | `payment_mismatch` | chênh lệch | platform |
| > 1 capture, tổng = Σ(price + freight) | `valid_split_payment` (`no_action`) | 0 | — |
| 1 capture, tổng = Σ(price + freight) | `unsupported_claim` (`no_action`) | 0 | — |
| ngày giao (ngày lịch) > `order_estimated_delivery_date`, bàn giao sau `max(shipping_limit_date)` | `late_delivery_seller` | Σ freight, entity = order_id | seller của item bàn giao trễ |
| như trên, bàn giao đúng hạn | `late_delivery_logistics` | Σ freight | logistics_provider (`carrier_id`) |
| khách kêu trễ nhưng giao đúng hạn, hoặc kêu chưa nhận nhưng đã giao | `unsupported_claim` (`no_action`) | 0 | — |

## 3. Giao tiếp giữa các agent

- **Envelope**: các agent là hàm async trong cùng tiến trình. Coordinator truyền `CaseContext` (gồm
  `case_id`, gateway, trace, `refs`, `errors`) và `order_id`. Agent trả về dữ liệu đã trích, ví dụ
  danh sách capture hoặc dict shipment, hoặc `None` khi nguồn không truy cập được.
- **Correlation**: mọi trace event và mọi lời gọi tool đều mang `case_id` của case. Idempotency key
  của gateway có `case_id`, nên không thể dùng evidence chéo case.
- **Handoff**: mỗi agent ghi đúng một `handoff` về coordinator với `decision_code` mô tả kết quả
  quan sát được (không phải suy luận). Evidence đi kèm handoff nằm trong `evidence_refs`.
- **Điều kiện chuyển bước**: thứ tự là cố định, không có vòng lặp. Order agent luôn chạy trước.
  Mỗi nhánh gọi mỗi agent tối đa một lần; policy agent tối đa hai topic (`late_delivery`,
  `data_sources`). Workflow không quay lại agent trước, nên không thể lặp vô hạn.
- **Timeout**: do `ResilientGateway` đảm nhận (`call_timeout` 60 s mỗi lần gọi, tối đa 3 lần).
  Agent không tự viết retry.
- **Trace**: chỉ ghi event và decision code quan sát được. Không ghi lời khách, prompt hay dữ liệu
  cá nhân.

## 4. Evidence lifecycle

1. `CaseContext.fetch` gọi `gateway.try_call(tool, case_id=..., **args)`. `EvidenceGateway` đã
   validate response theo schema `day24-mcp-evidence-v1` trước khi trả về. Response sai contract trở
   thành `INVALID_RESPONSE` và không được dùng.
2. Khi gọi thành công, `evidence_ref` được lưu vào `ctx.refs[label]` (nhãn như `order`, `payments`,
   `policy_late_delivery`), và agent emit ngay `tool_result_consumed` với `tool_name` cùng ref đó.
3. Output trích dẫn ref theo nhãn (`cite=[...]`), chỉ lấy nhãn có trong `ctx.refs`. Không có cách nào
   đưa vào output một ref không do gateway trả về trong case này. Mỗi ref trong output vì vậy đều có
   một `tool_result_consumed` tương ứng.
4. Chỉ trích các evidence hỗ trợ kết luận. Ví dụ, `policy_data_sources` chỉ được trích khi có xung
   đột ngày giao; `items` không được trích cho case refund.
5. `found=false` là bằng chứng của sự vắng mặt: ref của `get_order` (found=false) được trích dẫn cho
   kết luận `insufficient_evidence`.
6. Sau mỗi case, CLI gọi `gateway.forget_case(case_id)` để xoá cache. Evidence không được tái sử dụng
   giữa các case.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout / 5xx / 429 | Có: tối đa 3 lần, exponential backoff + jitter, `call_timeout` 60s (`resilience.py`) | Agent dùng `try_call`: hết retry thì `fetch` trả `None`, nhánh trả `insufficient_evidence` / `needs_investigation`, confidence 0,25, hoàn 0 BRL, chỉ trích ref đã nhận | `handoff` `<DOMAIN>_SOURCE_UNAVAILABLE`; `verification_completed` `PASS_WITH_TOOL_ERRORS` |
| Not found | Không: cache âm theo idempotency key | Entity không tồn tại trả về evidence `found=false`, được trích dẫn khi kết luận `insufficient_evidence` (confidence 0,4) | `handoff` `ORDER_NOT_FOUND` / `SHIPMENT_NOT_FOUND` |
| Response sai evidence contract | Không | Coi như nguồn không truy cập được (như hàng trên), không dùng dữ liệu đó | `PASS_WITH_TOOL_ERRORS` |
| LLM lỗi / timeout / JSON hỏng | Không áp dụng: hệ thống không gọi LLM | Định tuyến bằng regex từ khoá | — |
| Source conflict (`order.order_delivered_customer_date` ≠ `shipment.delivered_at` theo ngày lịch) | Không | Gọi `get_policy("data_sources")`: carrier tracking (shipment) được tin. Ghi `data_conflicts` (`field=delivered_at`, `selected_source=shipment.delivered_at`, `resolution_code=CARRIER_TRACKING_AUTHORITATIVE`). Nếu không lấy được policy thì không chọn nguồn và hạ cấp case | `policy_decided` `USE_CARRIER_TRACKING_DATE` |
| Invalid specialist result (thiếu item, thiếu ngày bàn giao, tổng capture < tiền hàng, trạng thái refund lạ) | Không | Không đoán; nhánh trả `insufficient_evidence` / `needs_investigation` | `ranked_causes` ghi lý do, ví dụ `CAPTURED_BELOW_ORDER_TOTAL` |
| Output nháp vi phạm invariant | Không | Verifier hạ cấp thành `insufficient_evidence` / `needs_investigation`, hoàn 0 | `verification_completed` `DOWNGRADED_<lý do>` |
| `GatewayError` lọt ra ngoài (không xảy ra vì agent dùng `try_call`) | — | CLI ghi fallback `fallback.py` | `FALLBACK_...` |

Kiểm thử offline: `day24 simulate` và `pytest` (xem `docs/resilience.md`).

Chuỗi lỗi thật của server khi tiêm lỗi (`--fault-rate`): `503 service unavailable, try again`. Chuỗi này khớp các marker `unavailable`, `503` và `try again` trong `TRANSIENT_MARKERS`, nên được phân loại `transient` và retry; không cần sửa `resilience.py`. Entity không tồn tại không phải lỗi: server trả evidence `found=false`. Entity ngoài phạm vi case trả `... outside the scope of case ...`, được phân loại `invalid_request` và không retry.

Retry có giới hạn và idempotent. Missing evidence không bao giờ được thay bằng dữ liệu phỏng đoán.
Số tiền luôn lấy từ evidence, không lấy từ lời khách.

## 6. Verification invariants

Verifier (`verify()`) kiểm trước khi chốt:

1. **Money totals**: Σ `refund_lines[].amount_brl` = `recommended_refund_brl` (làm tròn 2 chữ số).
2. **Status / refund / action**: `no_action` thì không có tiền hoàn; `action_required` thì có ít nhất
   một `resolution_actions`.
3. **Evidence ownership**: `evidence_refs` không rỗng, và mọi ref đều thuộc tập ref gateway đã trả về
   trong case này.
4. **Confidence bounds**: confidence trong [0, 1]; `insufficient_evidence` thì confidence ≤ 0,5 và
   không hoàn tiền.
5. **Responsibility consistency**: seller nào bị quy trách nhiệm phải có trong
   `affected_entities.seller_ids`.
6. **Entity scope**: `affected_entities.order_ids` nằm trong `referenced_order_ids` của case.
7. **Schema**: CLI validate output theo `l3a-output-v2.schema.json` khi ghi; `day24 validate` kiểm
   lại toàn bộ output và trace.

Không qua bất kỳ invariant nào thì kết luận bị hạ cấp, không "sửa cho đẹp".

Thang confidence: 0,9 cho kết luận theo luật đủ evidence; 0,85 khi evidence nói ngược lời khách
(`unsupported_claim`); 0,4 cho `insufficient_evidence` do entity không tồn tại; 0,25 khi tool lỗi hoặc
bị hạ cấp; 0,5 cho refund pending quá hạn SLA.

## 7. Reproducibility

- **Model/config**: không dùng LLM (`LLM_PROVIDER` để trống), kết luận hoàn toàn xác định với cùng
  evidence. `MCP_ENDPOINT=http://127.0.0.1:8001/mcp`; key đọc từ `.env`, không ghi ở đây.
- **Dependency**: theo `pyproject.toml` (`mcp>=2,<3`, `httpx2>=2,<3`, `jsonschema>=4.25,<5`), Python
  3.11+.
- **Concurrency**: các case chạy tuần tự; mỗi case gọi tool tuần tự, không song song.
- **Retry**: `RetryPolicy` mặc định (3 lần, `base_delay` 0,5 s, `max_delay` 8 s, jitter ±25 %,
  `call_timeout` 60 s), không sửa.
- **Random**: workflow không dùng số ngẫu nhiên. Lỗi tiêm của server (`--fault-rate`) và jitter của
  retry là ngẫu nhiên không seed, nên `retries` dao động giữa các lần chạy.
- **Lệnh chạy**: `day24 mock-server [--fault-rate F]`, rồi `day24 run --note "..."`,
  `day24 validate`, `day24 package`, `day24 verify --mssv 2A202603562`.
- **Tài nguyên**: 100 case khoảng 4 lời gọi tool mỗi case (398 lời gọi ở fault=0), chạy trong vài chục
  giây với server local.
