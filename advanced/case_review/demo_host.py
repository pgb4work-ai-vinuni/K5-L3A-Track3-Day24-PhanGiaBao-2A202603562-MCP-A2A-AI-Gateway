"""Host demo tối giản cho MCP Apps (thay cho ext-apps `basic-host`, không cần Node.js).

Host là phía hiển thị UI. Nó làm đúng phần việc của host trong đặc tả MCP Apps:
- gọi `review_case` qua MCP client, đọc `_meta.ui.resourceUri` của tool;
- `resources/read` lấy HTML (`text/html;profile=mcp-app`), nạp vào iframe sandbox;
- trả lời `ui/initialize`, gửi `ui/notifications/tool-input` và `tool-result`;
- chỉ chuyển `tools/call` từ UI tới tool có `_meta.ui.visibility` chứa "app".

    python advanced/run_demo_host.py --root . --port 8003   →  mở http://127.0.0.1:8003
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from mcp import Client
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from .server import build_server

HOST_HTML = Path(__file__).with_name("demo_host.html")


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


def build_host_app(root: Path) -> Starlette:
    server = build_server(root)

    async def page(_: Request) -> HTMLResponse:
        return HTMLResponse(HOST_HTML.read_text(encoding="utf-8"))

    async def tools(_: Request) -> JSONResponse:
        async with Client(server) as client:
            return JSONResponse([_dump(t) for t in (await client.list_tools()).tools])

    async def resource(request: Request) -> JSONResponse:
        uri = request.query_params.get("uri", "")
        if not uri.startswith("ui://"):
            return JSONResponse({"error": "only ui:// resources"}, status_code=400)
        async with Client(server) as client:
            return JSONResponse(_dump(await client.read_resource(uri)))

    async def call(request: Request) -> JSONResponse:
        body = await request.json()
        name, arguments = body.get("name"), body.get("arguments") or {}
        from_app = bool(body.get("from_app"))
        async with Client(server) as client:
            listed = {t.name: _dump(t) for t in (await client.list_tools()).tools}
            if name not in listed:
                return JSONResponse({"error": f"unknown tool {name!r}"}, status_code=404)
            visibility = listed[name].get("_meta", {}).get("ui", {}).get("visibility")
            if from_app and visibility is not None and "app" not in visibility:
                return JSONResponse({"error": f"{name} is not callable from the app"}, 403)
            if not from_app and visibility is not None and "model" not in visibility:
                return JSONResponse({"error": f"{name} is app-only"}, status_code=403)
            return JSONResponse(_dump(await client.call_tool(name, arguments)))

    return Starlette(routes=[
        Route("/", page),
        Route("/api/tools", tools),
        Route("/api/resource", resource),
        Route("/api/call", call, methods=["POST"]),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description="Minimal MCP Apps demo host for case-review")
    parser.add_argument("--root", default=".")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8003)
    args = parser.parse_args()
    import uvicorn

    print(f"Demo host: http://{args.host}:{args.port}  (root={Path(args.root).resolve()})")
    uvicorn.run(build_host_app(Path(args.root)), host=args.host, port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
