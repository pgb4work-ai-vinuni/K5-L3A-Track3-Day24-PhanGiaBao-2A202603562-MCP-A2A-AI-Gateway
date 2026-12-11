# Báo cáo Day 24 · Track 3 · Phan Gia Bao · 2A202603562

Fork: https://github.com/pgb4work-ai-vinuni/K5-L3A-Track3-Day24-PhanGiaBao-2A202603562-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: `9799df6` (2026-12-10 11:41:29 +07:00, tức 04:41:29Z), trước lần chạy thí nghiệm đầu tiên `fault=0` lúc 04:57:46Z trong `results/runs.csv`.

Giả định: `fault-rate` áp dụng độc lập cho từng lời gọi tool; seed của server ngẫu nhiên nên số đo dao động quanh kỳ vọng.

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Server không tiêm lỗi nên không có lỗi transient để retry. Lần chạy phát triển (`--note "dev"`) với cùng `workflow.py` đo được 398 `requests` = 398 `server_calls`, 0 retry. |
| `fault=0.05` | ≈ 21 (khoảng 12–30) | 0 | Mỗi lời gọi server lỗi với xác suất F = 0,05, độc lập. `RetryPolicy` thử tối đa 3 lần, nên số retry kỳ vọng trên mỗi request là F + F² = 0,0525; với khoảng 398 request ra ≈ 21 retry. Một request chỉ hỏng hẳn khi cả 3 lần đều lỗi (F³ = 0,000125), kỳ vọng 0,05 request trên cả lần chạy, nên không có case bị hạ cấp. |
| `fault=0.2` | ≈ 96 (khoảng 80–115) | 0 | Số retry kỳ vọng trên mỗi request là 0,2 + 0,04 = 0,24, tức ≈ 96 retry. Xác suất hỏng hẳn là 0,2³ = 0,008, kỳ vọng khoảng 3 request `transient` hỏng hẳn. Nhưng các agent gọi tool bằng `gateway.try_call`, nên khi một tool hỏng hẳn, agent tự hạ cấp case về `insufficient_evidence` / `needs_investigation` thay vì để CLI ghi fallback. Vì vậy dự đoán `fallback_cases` = 0, đồng thời khoảng 3 case (1–6) bị hạ cấp, thấy qua `failures` ≈ 3 và qua `PASS_WITH_TOOL_ERRORS` trong trace. `server_calls` ≈ `requests` + `retries` ≈ 490. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

| Điều kiện | `retries` dự đoán → đo được | `fallback_cases` dự đoán → đo được | Đánh giá |
|---|---|---|---|
| `fault=0` | 0 → **0** | 0 → **0** | Đúng. |
| `fault=0.05` | ≈ 21 (12–30) → **24** | 0 → **0** | Đúng, nằm trong khoảng. 24 retry trên 398 request là 6,0 % so với kỳ vọng 5,25 %; chênh lệch này nằm trong dao động ngẫu nhiên (độ lệch chuẩn khoảng 4,7 retry, nên 24 chỉ cách kỳ vọng 0,7 độ lệch chuẩn). |
| `fault=0.2` | ≈ 96 (80–115) → **89** | 0 → **0** | Đúng về cơ chế. `failures` đo được là 2 (dự đoán khoảng 3, khoảng 1–6), và đúng 2 case bị agent tự hạ cấp (`L3A_MOCK_005`, `L3A_MOCK_012`) thay vì thành fallback của CLI. |

Không có dự đoán nào sai hẳn. Có hai điểm lệch nhỏ, và mình giải thích được bằng cơ chế:

1. **`requests` không cố định ở 398.** Mình dự đoán dựa trên 398 request, nhưng ở `fault=0.2` chỉ đo được 395. Khi một tool hỏng hẳn, nhánh của case đó dừng sớm và không gọi các tool phía sau. Case 005 mất lời gọi `get_policy(refund)` vì `get_payments` hỏng (−1). Case 012 mất `get_payments` và `get_policy(refund)` vì `get_refunds` hỏng (−2). Tổng là −3 request. Kỳ vọng tính lại với 395 request là 395 × 0,24 ≈ 95 retry; đo được 89, thấp hơn khoảng 0,6 độ lệch chuẩn (độ lệch chuẩn khoảng 10 retry).
2. **Mình chưa dự đoán được hệ quả lên điểm.** Ở `fault=0.2`, `fallback_cases = 0` nhưng 2 case vẫn có kết luận sai về nghiệp vụ (chi tiết ở mục 1). Chỉ số `fallback_cases` vì vậy đánh giá thấp mức thiệt hại thực tế khi agent tự hạ cấp.

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | `1f078747177b` | 398 | 398 | 0 | 0 | 0 |
| `fault=0.05` | `1f078747177b` | 398 | 422 | 24 | 0 | 0 |
| `fault=0.2` | `1f078747177b` | 395 | 484 | 89 | 2 | 0 |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- **Retry che được lỗi tới mức `fault` nào?** Ở `fault=0.05`, retry che được toàn bộ: 24 lần retry, 0 `failures`, 100/100 case `PASS` với cùng kết luận như `fault=0`. Ở `fault=0.2`, 89 lần retry che được phần lớn lỗi: 393/395 request cuối cùng vẫn thành công, nhưng có 2 request lỗi cả 3 lần (`failures = 2`). Theo mô hình, tỉ lệ request hỏng hẳn là F³: 0,000125 ở `fault=0.05` (kỳ vọng 0,05 request trên một lần chạy) và 0,008 ở `fault=0.2` (kỳ vọng khoảng 3,2). Vì vậy giới hạn thực tế của 3 lần thử là khoảng `fault=0.05`; từ `fault=0.2` trở lên bắt đầu có case bị hạ cấp.
- **Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu?** `requests` đếm lời gọi logic của agent; `server_calls` đếm từng lần thử thật tới server. Mỗi retry cộng thêm 1 `server_call` cho cùng 1 request, nên `server_calls = requests + retries`: `fault=0`: 398 = 398 + 0; `fault=0.05`: 422 = 398 + 24 (lớn hơn 24, tức +6,0 %); `fault=0.2`: 484 = 395 + 89 (lớn hơn 89, tức +22,5 %). `cache_hits = 0` ở cả 3 lần chạy, vì workflow không gọi lại cùng `(case_id, tool, args)` trong một case, nên idempotency không làm giảm số lời gọi ở đây.
- **Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case?** Ở `fault=0.2` có 0 fallback của CLI, nhưng 2 case bị agent tự hạ cấp (verifier ghi `PASS_WITH_TOOL_ERRORS`):
  - `L3A_MOCK_005` (đơn `unavailable`): `get_payments` hỏng sau 3 lần thử, payment agent handoff `PAYMENT_SOURCE_UNAVAILABLE`. Kết luận bị hạ từ `unavailable_order_paid`, hoàn 245,66 BRL (ở `fault=0`), xuống `insufficient_evidence` / `needs_investigation`, confidence 0,25, hoàn 0 BRL.
  - `L3A_MOCK_012` (đơn `canceled`): `get_refunds` hỏng, refund agent handoff `REFUND_SOURCE_UNAVAILABLE`. Kết luận bị hạ từ `canceled_order_paid`, hoàn 79,52 BRL, xuống `insufficient_evidence`, hoàn 0 BRL.

  Hệ thống không đoán: không hoàn tiền khi không xác nhận được capture, chỉ trích các ref đã nhận, và trace vẫn đủ `task_assigned` / `handoff` / `verification_completed`. Nhưng về nghiệp vụ, 2 case này sai so với đáp án, nên bài được chấm theo lần chạy `final` ở `fault=0`.

## 2. Naive so với resilient (`day24 simulate`)

```text
scenario           naive   calls | resilient calls retry dedup llm           detail
-----------------------------------------------------------------------------------
happy_path         OK          4 | OK            4     0     0 -
transient_timeout  CRASH       2 | OK            3     1     0 -             naive: TimeoutError: MCP tool get_payments timed out
server_503_twice   CRASH       1 | OK            4     2     0 -             naive: RuntimeError: MCP tool get_order failed: 503 service unavailable
hung_call          OK          2 | OK            3     1     0 -
full_outage        CRASH       2 | FALLBACK      4     2     0 -             transient -> insufficient_evidence
not_found          CRASH       1 | FALLBACK      1     0     0 -             not_found -> insufficient_evidence
bad_response       CRASH       2 | FALLBACK      2     0     0 -             invalid_response -> insufficient_evidence
duplicate_calls    OK          5 | OK            2     0     3 -
llm_primary_down   CRASH       1 | OK            1     0     0 secondary     naive: LLMError: overloaded
llm_bad_json       CRASH       1 | OK            1     0     0 secondary     naive: ValueError: no JSON object in response
llm_all_down       CRASH       1 | FALLBACK      1     0     0 rule_fallback LLM down -> rule
```

Tóm tắt: trên 11 kịch bản, hệ naive crash ở 8 kịch bản; hệ resilient không crash kịch bản nào (7 OK, 4 FALLBACK về `insufficient_evidence` hoặc về luật).

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó:

- **`server_503_twice` (crash):** hệ naive gọi `get_order` 1 lần, nhận `503 service unavailable` và crash (`RuntimeError`), làm dừng cả lần chạy. Trong `resilience.py`, hàm `classify()` thấy marker `503` / `unavailable` trong `TRANSIENT_MARKERS` nên xếp lỗi vào `ErrorKind.TRANSIENT`. `ResilientGateway._call_with_retry` khi đó chờ theo `RetryPolicy.delay()` (exponential backoff 0,5 s rồi 1 s, jitter ±25 %) và thử lại. Kết quả: OK sau 2 retry, 4 lời gọi. Đây cũng chính là lỗi server tiêm trong thí nghiệm `fault=0.2` (89 retry).
- **`duplicate_calls` (gọi trùng):** hệ naive gọi server 5 lần cho các request trùng nhau; hệ resilient chỉ gọi 2 lần (dedup 3). `idempotency_key(case_id, tool, args)` là SHA-256 của request dạng chuẩn: kết quả đã có thì lấy từ cache `_results`, lời gọi đang chạy dở thì các lời gọi trùng chờ chung qua `_inflight`. Vì `case_id` nằm trong key, cache không bao giờ dùng chéo case.

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

**`L3A_MOCK_007`** (lần chạy `final`, `fault=0`)

- **Lời khách:** "I paid for order 17730abf... and never heard back. What happened?" Khách nói đã trả tiền nhưng không đưa số tiền nào.
- **Agent và tool:** coordinator giao `LOOKUP_ORDER` cho order-agent. Order-agent gọi `get_order(order_id=17730abf...)` và nhận evidence `ev_MOCK_nRRYRsZINB8h4C5UBQiMhgYrjZUlY51_` với `data.found=false` (warning `entity not found in source system`), rồi handoff `ORDER_NOT_FOUND`. Coordinator dừng ở đây: không gọi `get_payments` hay `get_order_items` cho một đơn không tồn tại, vì không có gì để đối chiếu.
- **Kết luận:** `insufficient_evidence`, `needs_investigation`, confidence **0,4**, hoàn **0 BRL**, bên chịu trách nhiệm `unknown`, hành động `REQUEST_CUSTOMER_ORDER_DETAILS`. Evidence trích dẫn duy nhất là ref `found=false`, tức bằng chứng của sự vắng mặt. Verifier ghi `PASS`: không hoàn tiền, confidence ≤ 0,5, ref thuộc case.
- **Vì sao không phải `unsupported_claim`:** `unsupported_claim` cần evidence nói ngược lời khách (ví dụ có đơn, đã giao đúng hạn). Ở đây không có đơn nào để kiểm, nên không thể kết luận lời khách đúng hay sai. Cần khách xác nhận lại mã đơn. Confidence để ở mức thấp, vì có thể khách gõ nhầm mã đơn của một đơn có thật.

### 3.2 Một case có `data_conflicts`

**`L3A_MOCK_063`** (lần chạy `final`, `fault=0`)

- **Lời khách:** "My package for order cb363396... came way after the promised date." Khách không nêu số ngày trễ.
- **Agent và tool:**
  - order-agent: `get_order` → `ev_MOCK_mRVluutqWINDdC4KGRijQhiCMdzKP7mx` (`order_estimated_delivery_date` 2018-07-24, `order_delivered_customer_date` **2018-08-01** 20:16:50); `get_order_items` → `ev_MOCK_I8kgLJvdot1SfygOq6hyhhKyPy8atFHy` (1 item, `shipping_limit_date` 2018-07-18 22:25:06, `freight_value` 7,79).
  - shipment-agent: `get_shipment` → `ev_MOCK_6s5aUesj7WOob-iAW41bw_tYu1jZtsrq` (`handed_to_carrier_at` 2018-07-31 14:36:00, `delivered_at` **2018-08-03** 00:16:50, carrier `carrier_total_express`).
  - policy-agent: `get_policy(late_delivery)` → `ev_MOCK_HxmKjfs9N_yZq9HKi66RyzowJiDkZY5b`; vì hai nguồn lệch ngày giao nên gọi thêm `get_policy(data_sources)` → `ev_MOCK_u1LsaWqQYRf6CK3z0_ShoROVDEcWOaiw` ("Carrier tracking (shipment) is authoritative over the order record").
- **Xung đột nguồn:** ngày giao theo order là 2018-08-01, theo shipment là 2018-08-03. Theo policy `data_sources`, hệ thống chọn shipment và ghi `data_conflicts`: `field=delivered_at`, `sources=[order.order_delivered_customer_date, shipment.delivered_at]`, `selected_source=shipment.delivered_at`, `resolution_code=CARRIER_TRACKING_AUTHORITATIVE`. Trace có `policy_decided USE_CARRIER_TRACKING_DATE`.
- **Kết luận:** ngày giao 2018-08-03 so với ngày hẹn 2018-07-24, trễ **10 ngày lịch**. Seller bàn giao cho hãng vận chuyển lúc 2018-07-31 14:36, sau `shipping_limit_date` 2018-07-18 22:25 (muộn khoảng 12,7 ngày), nên kết luận `late_delivery_seller`, seller `beadbee3...`. Hoàn **7,79 BRL** (tổng freight theo policy `late_delivery`), `entity_id` = order_id, confidence **0,9**, hành động `REFUND_FREIGHT`, `NOTIFY_CUSTOMER`, `NOTIFY_SELLER`.
- **Nhận xét:** ở case này, xung đột không đổi kết luận, vì theo cả hai nguồn đơn đều trễ (8 ngày theo order, 10 ngày theo shipment) và bên chịu trách nhiệm chỉ phụ thuộc mốc bàn giao. Tuy vậy, vẫn phải ghi `data_conflicts`, vì số ngày trễ báo cho khách phụ thuộc vào nguồn được chọn.

### 3.3 Một case bạn làm sai hoặc không chắc

**`L3A_MOCK_005`**: mình không chắc về **bên chịu trách nhiệm**. Trong thí nghiệm, case này cũng từng bị hạ cấp.

- **Lời khách:** "Order 68664ce4...: item out of stock and I was charged anyway."
- **Agent và tool (lần `final`):**
  - order-agent: `get_order` → `ev_MOCK_eOg6XmpXPgHeLLpgxdew9ruGELvegm7H` (`order_status = unavailable`); `get_order_items` → `ev_MOCK_LagJBUZeFDddOfBNp_jShnQE08I5_F5F` (`items: []`).
  - refund-agent: `get_refunds` → `ev_MOCK_dBQjX54-GibHpP_TxYTnaiMFlTtN2u3X` (chưa có refund). Ref này được ghi `tool_result_consumed` vì refund-agent đã dùng nó để chọn nhánh, nhưng không được trích trong output, vì không hỗ trợ kết luận cuối.
  - payment-agent: `get_payments` → `ev_MOCK_5nCoID05c2wSvQPiOrMOEZrgGJW26BLa` (1 capture 245,66 BRL, `pay_295ddeba14b33f22`).
  - policy-agent: `get_policy(refund)` → `ev_MOCK_y2w3eoK9ld5KAV0PRLj8ZAE3UHsrV2Bd` ("Refund the full amount captured for the order").
- **Kết luận:** `unavailable_order_paid`, `action_required`, hoàn **245,66 BRL** (`entity_id` = order_id), confidence **0,9**.
- **Chỗ không chắc:** `items: []` nên không có `seller_id`. Theo hướng dẫn, mình để `seller_ids` rỗng và không gọi `get_seller` với id đoán. Nhưng mình vẫn ghi bên chịu trách nhiệm là `seller` với `party_id = null`, vì hàng hết thường là lỗi tồn kho của seller. Đề không nói rõ bên chịu trách nhiệm cho loại này: có thể đáp án là `platform` (sàn nhận thanh toán cho hàng không còn), hoặc `unknown`. Số tiền hoàn và `primary_issue` thì chắc chắn, vì lấy thẳng từ `order_status` và capture; chỉ phần trách nhiệm là phán đoán của mình. Áp cho cả 9 case `unavailable_order_paid`.
- **Liên hệ với thí nghiệm:** ở `fault=0.2`, `get_payments` của case này hỏng sau 3 lần thử. Payment-agent handoff `PAYMENT_SOURCE_UNAVAILABLE`, và case bị hạ cấp thành `insufficient_evidence`, hoàn 0 BRL. Kết luận đó an toàn (không đoán số tiền) nhưng sai về nghiệp vụ.
- **Sẽ sửa thế nào:** (1) nếu có phản hồi từ scorer hay Coach, đổi `party_type` cho loại `unavailable_order_paid` (ví dụ `platform`) và hạ confidence xuống khoảng 0,7 khi `items` rỗng, để phản ánh phần không chắc; (2) với lỗi tạm thời, thêm một vòng thử lại ở mức agent sau khi các tool khác đã xong, trước khi hạ cấp. Phương án này vẫn có giới hạn và vẫn đi qua gateway, nhằm giảm số case sai ở `fault=0.2`.

## 4. Giới hạn

Bài là **mô phỏng**. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận của bạn:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Các tình huống refund, trừ trùng, thu thừa và xung đột nguồn là dữ liệu sinh, rất "sạch": tổng capture hoặc bằng đúng Σ(price + freight), hoặc lệch rõ ràng; trùng luôn có cùng `authorization_id` và cùng số tiền. Luật so sánh bằng nhau với sai số 0,01 BRL của mình đạt kết quả tốt trên bộ này, nhưng với dữ liệu thật (phí cổng thanh toán, làm tròn, hoàn một phần, capture bị void) sẽ cần ngưỡng và thêm trạng thái. Kết quả 100/100 case PASS verifier không chứng minh luật đúng trên dữ liệu vận hành thật. |
| Lời khiếu nại sinh từ mẫu câu | Lời khách chỉ có khoảng chục mẫu câu tiếng Anh, nên regex từ khoá (`charged`, `late`, `never received`...) đủ để định tuyến. Tin nhắn thật mơ hồ, nhiều ngôn ngữ, hoặc nhắc nhiều vấn đề một lúc sẽ làm regex định tuyến sai; khi đó sẽ cần LLM qua `llm_gateway.py` với rule fallback. Vì định tuyến trước hết theo `order_status` (evidence) nên rủi ro này chỉ ảnh hưởng tới các đơn đã giao. |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Lỗi tiêm là 503 độc lập, đều nhau cho mọi tool, không có độ trễ mạng thật, không có sự cố kéo dài hay lỗi tương quan (cả một dịch vụ sập vài phút). Vì vậy kết luận "3 lần retry che được phần lớn lỗi ở fault=0,2" chỉ đúng với lỗi độc lập; với sự cố kéo dài, retry có backoff tối đa khoảng 1,5 s sẽ hết lượt và nhiều case bị hạ cấp hơn mô hình F³ dự đoán. |
| Chấm bằng scorer so với đáp án có sẵn | Một số lựa chọn của mình không có trong đề: bên chịu trách nhiệm khi thu thừa (`platform`), `refund_pending` là `no_action`, mã `cause_code` / `resolution_actions`. Scorer có ràng buộc private nên các lựa chọn này có thể bị trừ điểm dù hợp lý về nghiệp vụ. Điểm scorer đo độ khớp với đáp án của người ra đề, không đo mức hài lòng của khách hay đánh giá của nhân viên chăm sóc khách hàng. |

## 5. Ghi nhận hỗ trợ

AI đã dùng (công cụ, cho phần nào), tài liệu đã đọc, người đã trao đổi:

- **AI**: Claude (Anthropic), dùng để: đọc và tóm tắt các file hướng dẫn của repo; viết script khám phá dữ liệu qua MCP; viết bản đầu của `src/student_agent/workflow.py` (coordinator, các agent chuyên trách, verifier) dựa trên dữ liệu `get_*` và nội dung `get_policy`; tính dự đoán thí nghiệm từ `RetryPolicy`; soạn nháp `ARCHITECTURE.md` và các mục báo cáo. Mình đã đọc lại, chạy và kiểm chứng toàn bộ code và số liệu, và giải thích được từng nhánh luật trong `workflow.py`.
- **Tài liệu**: `README.md`, `docs/GUIDE.md`, `docs/mock-server.md`, `docs/resilience.md`, `RUBRIC.md`, `RULES.md`, schema trong `contracts/`; bài của Stripe về idempotency và AWS Builders' Library về retry/backoff (trong `docs/READING.md`).
- **Người trao đổi**: không trao đổi bài với học viên khác.

## 6. Bonus (nếu làm)

**Bài 1 · MCP Apps: màn hình duyệt case có người kiểm tra** (thư mục [`advanced/`](../../advanced/README.md)). Không làm bài 2 (AG-UI).

- **Server `case-review`** (`advanced/case_review/server.py`): `MCPServer` với extension `Apps`, gồm 4 tool:
  - `review_case(case_id)`: gắn UI `ui://case-review/review.html`; trả `structuredContent` gồm kết luận, refund, bên chịu trách nhiệm, `data_conflicts`, timeline trace, và bảng evidence → agent đã `tool_result_consumed` ref đó.
  - `flag_case(case_id, reason_code)`: chỉ UI gọi được (`visibility=["app"]`), idempotent, ghi `review/flags.jsonl`.
  - `list_cases()` và `list_flagged()`: cho model.

  Server chỉ đọc `outputs/` và `traces/`, và kiểm `case_id` bằng `CASE_ID_PATTERN` trước khi đọc file.
- **UI** (`review.html`): HTML thuần, tự chứa; bắt tay `ui/initialize` → `initialized`, nhận `tool-input` / `tool-result`, gọi `tools/call flag_case`, gửi `size-changed`; chỉ nhận message từ `window.parent`, render bằng `textContent`.
- **Cách chạy:** `python -m pytest -q advanced/tests` (14 test); demo `python advanced/run_demo_host.py --root . --port 8003` rồi mở `http://127.0.0.1:8003`; server riêng cho host khác `python advanced/run_case_review.py --port 8002`.
- **Test:** 14/14 pass với client in-process `mcp.Client(build_server(root))`. Các test kiểm: `_meta.ui.resourceUri` và `visibility=["app"]`; MIME `text/html;profile=mcp-app`; phát hiện ref không có `tool_result_consumed`; từ chối 5 biến thể path traversal như `../secrets`; `flag_case` gọi 2 lần chỉ tạo 1 dòng và `outputs/` không đổi; `reason_code` sai bị từ chối.
- **Kết quả trên output thật của lần `final`:** 100 case, **0** ref được trích mà không liên kết trong trace.
- **Demo:** host MCP Apps tối giản tự viết (`demo_host.py`) chạy trong Chromium. Duyệt 3 case `L3A_MOCK_007`, `L3A_MOCK_005`, `L3A_MOCK_063`, rồi đánh dấu `L3A_MOCK_063` với `WRONG_RESPONSIBLE_PARTY`; bấm lần 2 báo "Already flagged". Không có lỗi JavaScript.

![Duyệt L3A_MOCK_063](../../advanced/screenshots/case_review_L3A_MOCK_063.png)

![Đánh dấu L3A_MOCK_063](../../advanced/screenshots/case_review_flag_L3A_MOCK_063.png)

Các ảnh khác: [`L3A_MOCK_007`](../../advanced/screenshots/case_review_L3A_MOCK_007.png), [`L3A_MOCK_005`](../../advanced/screenshots/case_review_L3A_MOCK_005.png).
