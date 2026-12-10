# Báo cáo Day 24 · Track 3 · Phan Gia Bao · 2A202603562

Fork: https://github.com/pgb4work-ai-vinuni/K5-L3A-Track3-Day24-PhanGiaBao-2A202603562-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: <điền mã commit>

Giả định: `fault-rate` áp dụng độc lập cho từng lời gọi tool; seed của server ngẫu nhiên nên số đo dao động quanh kỳ vọng.

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---|---|---|
| `fault=0` | 0 | 0 | Server không tiêm lỗi nên không có lỗi transient để retry. Lần chạy phát triển (`--note "dev"`) với cùng `workflow.py` đo được 398 `requests` = 398 `server_calls`, 0 retry. |
| `fault=0.05` | ≈ 21 (khoảng 12–30) | 0 | Mỗi lời gọi server lỗi với xác suất F = 0,05, độc lập. `RetryPolicy` thử tối đa 3 lần, nên số retry kỳ vọng trên mỗi request là F + F² = 0,0525; với khoảng 398 request ra ≈ 21 retry. Một request chỉ hỏng hẳn khi cả 3 lần đều lỗi (F³ = 0,000125), kỳ vọng 0,05 request trên cả lần chạy, nên không có case bị hạ cấp. |
| `fault=0.2` | ≈ 96 (khoảng 80–115) | 0 | Số retry kỳ vọng trên mỗi request là 0,2 + 0,04 = 0,24, tức ≈ 96 retry. Xác suất hỏng hẳn là 0,2³ = 0,008, kỳ vọng khoảng 3 request `transient` hỏng hẳn. Nhưng các agent gọi tool bằng `gateway.try_call`, nên khi một tool hỏng hẳn, agent tự hạ cấp case về `insufficient_evidence` / `needs_investigation` thay vì để CLI ghi fallback. Vì vậy dự đoán `fallback_cases` = 0, đồng thời khoảng 3 case (1–6) bị hạ cấp, thấy qua `failures` ≈ 3 và qua `PASS_WITH_TOOL_ERRORS` trong trace. `server_calls` ≈ `requests` + `retries` ≈ 490. |

Sau khi chạy: dự đoán nào sai, sai vì cơ chế gì?

<điền đối chiếu>

## 1. Thí nghiệm độ bền

Số lấy từ `results/runs.csv` (cột `note`, `requests`, `server_calls`, `retries`, `failures`,
`fallback_cases`).

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---|---|---|---|---|
| `fault=0` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.05` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |
| `fault=0.2` | <điền> | <điền> | <điền> | <điền> | <điền> | <điền> |

Giải thích bằng số (nêu metric và điều kiện cho mọi so sánh):

- Retry che được lỗi tới mức `fault` nào? <điền>
- Vì sao `server_calls` lớn hơn `requests` khi có lỗi, và lớn hơn bao nhiêu? <điền>
- Case nào bị fallback ở `fault=0.2`, và điều đó ảnh hưởng gì tới kết luận của case? <điền>

## 2. Naive so với resilient (`day24 simulate`)

<điền bảng kết quả `day24 simulate`>

Một kịch bản naive crash hoặc gọi trùng, và cơ chế nào trong `resilience.py` sửa nó: <điền>

## 3. Phân tích 3 case

Mỗi case: lời khách nói gì, agent nào gọi tool nào, `evidence_ref` nào, kết luận và confidence.

### 3.1 Một case `insufficient_evidence`

<điền case_id và phân tích>

### 3.2 Một case có `data_conflicts`

<điền case_id và phân tích>

### 3.3 Một case bạn làm sai hoặc không chắc

<điền case_id, vì sao sai hoặc không chắc, sẽ sửa thế nào>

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
- **Người trao đổi**: <điền tên nếu có, hoặc ghi "không">

## 6. Bonus (nếu làm)

Không làm bài nâng cao.
