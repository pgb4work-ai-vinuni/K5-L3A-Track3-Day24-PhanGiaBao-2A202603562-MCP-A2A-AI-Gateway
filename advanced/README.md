# Bonus 1 · MCP Apps: màn hình duyệt case có người kiểm tra

Đề: [docs/advanced/01-mcp-apps.md](../docs/advanced/01-mcp-apps.md). MCP server `case-review`
(khác với Evidence Gateway) cho người vận hành duyệt kết quả của agent trước khi nộp.

## Cấu trúc

| File | Nội dung |
|---|---|
| `case_review/server.py` | `build_server(root)`: MCPServer `case-review` với extension `Apps` (`io.modelcontextprotocol/ui`) và 4 tool |
| `case_review/review.html` | UI `ui://case-review/review.html` (`text/html;profile=mcp-app`): HTML thuần, tự chứa, nói chuyện với host bằng JSON-RPC qua `postMessage` |
| `case_review/__main__.py`, `run_case_review.py` | Chạy server qua Streamable HTTP (có CORS cho host ở `localhost`) |
| `case_review/demo_host.py`, `demo_host.html`, `run_demo_host.py` | Host MCP Apps tối giản để demo, không cần Node.js |
| `tests/test_case_review.py` | 14 test với client in-process `mcp.Client(server)` |
| `screenshots/` | Ảnh demo trên output thật của lần chạy `final` |

## Tool

| Tool | Ai gọi | Việc |
|---|---|---|
| `review_case(case_id)` | model; `_meta.ui.resourceUri = ui://case-review/review.html` | `structuredContent`: `assessment`, refund + `refund_lines`, `responsible_parties`, `data_conflicts`, `resolution_actions`, **timeline trace** (actor, event_type, target, tool, decision_code, thời gian), **`evidence`**: mỗi ref ghi agent và tool đã `tool_result_consumed` nó, hoặc `linked=false`; danh sách `unlinked_refs`; các cờ đã có. Kèm `content` text cho host không hỗ trợ Apps. |
| `flag_case(case_id, reason_code)` | **chỉ UI** (`_meta.ui.visibility = ["app"]`) | Ghi `review/flags.jsonl`, idempotent theo `(case_id, reason_code)`, không bao giờ sửa `outputs/` |
| `list_cases()` | model | Danh sách case: `primary_issue`, `case_status`, confidence, refund, đã bị đánh dấu chưa |
| `list_flagged()` | model | Các cờ trong `review/flags.jsonl` |

Ràng buộc đã thực hiện:
- Server chỉ **đọc** `outputs/` và `traces/trace.jsonl`; không gọi Evidence Gateway, không tạo hay sửa `ev_...`.
- `case_id` được kiểm bằng `CASE_ID_PATTERN` (`student_agent/cases.py`) **trước khi** đọc file, nên `../secrets` bị từ chối. `reason_code` phải khớp `^[A-Z][A-Z0-9_]{2,79}$`.
- UI tự chứa (không tải script từ CDN), chỉ nhận message có `event.source === window.parent`, render bằng `textContent`, không chèn HTML thô. UI không nhận `.env`, key, prompt hay chain-of-thought; timeline chỉ có các field quan sát được của trace.

Giao thức phía UI: `ui/initialize` (request) → `ui/notifications/initialized` → nhận `ui/notifications/tool-input` và `ui/notifications/tool-result` → `tools/call flag_case` khi bấm nút → `ui/notifications/size-changed` khi nội dung đổi kích thước (`ResizeObserver`).

## Cách chạy (từ thư mục gốc repo, Windows PowerShell)

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,advanced]"

# Test (client in-process, dữ liệu giả lập trong tmp, không cần server nào)
.\.venv\Scripts\python.exe -m pytest -q advanced/tests

# Demo: host tối giản + UI, đọc outputs/ và traces/ của lần chạy final
.\.venv\Scripts\python.exe advanced/run_demo_host.py --root . --port 8003
#   → mở http://127.0.0.1:8003, chọn case bên trái, bấm "Flag case"

# Hoặc chỉ chạy MCP server (cho một host MCP Apps khác, ví dụ ext-apps examples/basic-host)
.\.venv\Scripts\python.exe advanced/run_case_review.py --root . --port 8002
#   → endpoint http://127.0.0.1:8002/mcp
```

Cờ được ghi vào `review/flags.jsonl` ở thư mục gốc. Đây là dữ liệu chạy demo, **không commit**.

## Tiêu chí hoàn thành

| Tiêu chí | Bằng chứng |
|---|---|
| `list_tools` có `review_case` với `_meta.ui.resourceUri`, `flag_case` với `visibility=["app"]` | `test_tools_carry_ui_meta` |
| `read_resource("ui://case-review/review.html")` trả HTML với MIME đúng | `test_ui_resource_is_html_with_app_mime` |
| `review_case` phát hiện evidence ref không có `tool_result_consumed` | `test_review_case_links_evidence_and_detects_unlinked_ref` (`unlinked_refs`, text `NOT LINKED`); trên 100 output thật của lần `final`: 0 ref không liên kết |
| `case_id` như `../secrets` bị từ chối | `test_path_traversal_case_id_is_rejected` (5 biến thể), `test_flag_case_rejects_bad_input` |
| `flag_case` idempotent | `test_flag_case_is_idempotent_and_never_touches_outputs`: gọi 2 lần cùng `(case_id, reason_code)` → 1 dòng; `outputs/` không đổi byte nào |
| Test bằng client in-process | `async with Client(build_server(root)) as client: ...` trong mọi test |
| Demo: mở UI trong host, duyệt 3 case, đánh dấu 1 case | `screenshots/`: `L3A_MOCK_007`, `L3A_MOCK_005`, `L3A_MOCK_063`, rồi đánh dấu `L3A_MOCK_063` bằng `WRONG_RESPONSIBLE_PARTY`. Đã chạy trong Chromium headless: 0 lỗi JavaScript, bấm lần 2 báo "Already flagged" |

Host demo là host tối giản tự viết, không phải `basic-host` của ext-apps. Nó làm phần việc của host theo
đặc tả: đọc `_meta.ui.resourceUri`, `resources/read`, iframe `sandbox="allow-scripts"` (không
`allow-same-origin`), trả lời `ui/initialize`, gửi `tool-input` / `tool-result`, và từ chối `tools/call`
từ UI tới tool không có `"app"` trong `visibility`.

## Câu hỏi thảo luận

1. **Vì sao tách server duyệt khỏi Evidence Gateway?** Hai server có quyền khác nhau. Evidence Gateway là
   nguồn sự thật có audit: mỗi lời gọi sinh `evidence_ref` mới và tính vào provenance. Server duyệt chỉ đọc
   kết quả đã có, và chỉ ghi cờ của người vận hành. Gộp chung thì UI có thể vô tình tạo lời gọi evidence
   (làm bẩn audit), hoặc agent có thể gọi `flag_case`. Tách riêng giữ nguyên tắc quyền tối thiểu, và cho
   phép duyệt cả khi gateway đã tắt.
2. **Khi nào nên để con người duyệt trước khi hoàn tiền?** Khi một trong các điều kiện sau đúng:
   `confidence` < 0,8; `case_status = needs_investigation`; số tiền hoàn lớn (ví dụ > 500 BRL như
   `L3A_MOCK_047`, 517,64 BRL); có `data_conflicts` làm đổi kết luận; hoặc case có ref `linked=false`
   (kết luận không truy được về agent nào). Các case `refund_failed` cần hoàn lại cũng nên được người xác
   nhận, vì lần hoàn trước đã thất bại.
3. **Dữ liệu nào không được đi qua kênh `postMessage`?** `MCP_API_KEY` và mọi khoá trong `.env`, token
   Kaggle, prompt hay chain-of-thought của LLM, dữ liệu cá nhân của khách (`customer_message`,
   `customer_id`, địa chỉ), và toàn bộ `data` thô của evidence. UI chỉ cần kết luận, refund, ref và
   timeline quan sát được. Iframe chạy sandbox và `postMessage` dùng `"*"` nên phải coi kênh này là không
   tin cậy.
