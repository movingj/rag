"""Agent 工具接口：OpenAI Function Calling 兼容。

不装 MCP 也能接入——把 GET /api/tools 的返回值塞进 chat.completions 的
tools 参数，模型产出 tool_calls 后逐个 POST 到 /api/tools/call 即可。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import agent_tools

router = APIRouter(prefix="/api/tools", tags=["agent"])

# app/api/tools.py -> 项目根目录
BASE_DIR = Path(__file__).resolve().parents[2]


def _python_bin() -> str:
    """优先用项目 venv 里的 Python，找不到再退回当前解释器。"""
    candidates = (
        [BASE_DIR / ".venv" / "bin" / "python", BASE_DIR / ".venv" / "Scripts" / "python.exe"]
        if sys.platform.startswith("win")
        else [BASE_DIR / ".venv" / "bin" / "python"]
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return sys.executable


class ToolCallRequest(BaseModel):
    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def list_tools() -> dict[str, Any]:
    """返回 OpenAI 格式的 tools 数组，直接传给 chat.completions。"""
    return {"tools": agent_tools.openai_tools()}


@router.get("/setup")
def agent_setup(request: Request) -> dict[str, Any]:
    """给前端「接入 Agent」页生成可直接复制的配置，不含任何密钥。"""
    api_base = str(request.base_url).rstrip("/")
    mcp_config = {
        "mcpServers": {
            "minirag": {
                "command": _python_bin(),
                "args": [str(BASE_DIR / "scripts" / "mcp_server.py")],
            }
        }
    }
    tool_specs = agent_tools.mcp_tools()
    tool_lines = "\n".join(
        f"- `{tool['name']}`：{tool['description']}" for tool in tool_specs
    )
    prompt = f"""你是 MiniRAG 知识库助手。你可以通过 HTTP 请求调用下面的工具，禁止编造知识库里没有的内容。

服务地址：{api_base}

调用约定：
- 获取工具定义：GET {api_base}/api/tools
- 执行工具：POST {api_base}/api/tools/call
  body 格式：{{"name": "<工具名>", "arguments": {{...}}}}
- 成功返回 {{"ok": true, "data": ...}}；失败返回 {{"ok": false, "error": "..."}}。
  失败时按 error 修改参数重试，不要把错误原样当成答案。
- `dataset_ids` 留空表示检索全部知识库；也可以传 `dataset_names` 按名称模糊匹配。
- 回答知识库相关问题时，必须先调用 `search_knowledge` 或 `ask_knowledge`，
  再基于返回结果回答，并标明来源文档名。

可用工具：
{tool_lines}

示例请求：
POST {api_base}/api/tools/call
{{"name": "search_knowledge", "arguments": {{"query": "RRF 是什么", "top_k": 3}}}}
"""
    return {
        "mcp_config": mcp_config,
        "api_base": api_base,
        "tools_url": f"{api_base}/api/tools",
        "call_url": f"{api_base}/api/tools/call",
        "tools": [tool["name"] for tool in tool_specs],
        "prompt": prompt,
    }


@router.get("/mcp")
def list_mcp_tools() -> dict[str, Any]:
    """返回 MCP 格式的工具描述，便于调试 stdio server 暴露了什么。"""
    return {"tools": agent_tools.mcp_tools()}


@router.post("/call")
async def call_tool(payload: ToolCallRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """执行一个工具调用。失败时返回 {"ok": false, "error": "..."} 而不是 500。"""
    return await agent_tools.call_tool(payload.name, payload.arguments, db)
