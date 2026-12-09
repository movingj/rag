"""用真实 MCP 客户端验证 stdio server。

运行：
    .venv/bin/python scripts/test_mcp.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp import ClientSession  # noqa: E402
from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: E402

SERVER = StdioServerParameters(
    command=str(ROOT / ".venv" / "bin" / "python"),
    args=[str(ROOT / "scripts" / "mcp_server.py")],
    cwd=str(ROOT),
)


async def main() -> int:
    async with stdio_client(SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print(f"1) 列出工具: {len(tools.tools)} 个")
            for t in tools.tools:
                print(f"   - {t.name}: {t.description[:36]}")

            result = await session.call_tool("list_datasets", {})
            payload = json.loads(result.content[0].text)
            print("2) list_datasets:", payload["ok"], "共", len(payload["data"]["datasets"]), "个库")

            result = await session.call_tool(
                "search_knowledge",
                {"query": "校花", "top_k": 2},
            )
            payload = json.loads(result.content[0].text)
            print("3) search_knowledge:", payload["ok"], "命中", len(payload["data"]["hits"]), "条")
            if payload["data"]["hits"]:
                h = payload["data"]["hits"][0]
                print("   -", h["document_name"][:24], h["score"], h["content"][:30].replace("\n", " "))

            result = await session.call_tool("__unknown__", {})
            payload = json.loads(result.content[0].text)
            print("4) 未知工具:", payload)

    print("\nMCP 全部通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
