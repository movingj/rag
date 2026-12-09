"""MiniRAG MCP Server（stdio）。

给 Cursor / Claude Desktop / Cline 等外部 Agent 用的标准 MCP 服务，
暴露知识库检索、问答、文档管理等工具。

启动：
    .venv/bin/python scripts/mcp_server.py

注意：stdio 协议要求 stdout 只输出 JSON-RPC，所有日志必须走 stderr。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 必须最先设置：stdio 模式下 stdout 是协议通道
logging.basicConfig(
    level=logging.WARNING,
    stream=sys.stderr,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

from mcp.server.lowlevel import Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402
from mcp.types import TextContent, Tool  # noqa: E402

from app.database import SessionLocal, init_db  # noqa: E402
from app.services import agent_tools, runtime_config  # noqa: E402

server = Server("minirag")


@server.list_tools()
async def handle_list_tools() -> list[Tool]:
    return [Tool(**spec) for spec in agent_tools.mcp_tools()]


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict | None) -> list[TextContent]:
    result = await agent_tools.call_tool_standalone(name, arguments)
    return [
        TextContent(
            type="text",
            text=json.dumps(result, ensure_ascii=False, indent=2),
        )
    ]


async def main() -> None:
    init_db()
    db = SessionLocal()
    try:
        runtime_config.load_and_apply(db)
    finally:
        db.close()

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
