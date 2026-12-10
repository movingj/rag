"""端到端自检：不启动 HTTP 服务，直接用 ASGI 走一遍完整链路。

运行：
    .venv/bin/python scripts/smoke_test.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from app.database import init_db
from app.main import app

from scripts.demo_docs import DOC_A, DOC_B, DOC_C  # noqa: E402


async def main() -> int:
    # 先校验部署配置：rewrite 指向不存在的 service 时 Vercel 只在请求时返回 404，
    # 构建阶段不报错，很容易漏到线上。
    print("0) 校验 vercel.json 路由配置")
    from scripts.check_vercel import main as check_vercel

    if check_vercel() != 0:
        print("vercel.json 配置有问题，部署后会 404")
        return 1

    init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        print("1) 健康检查")
        r = await c.get("/api/health")
        print("   ", r.json())

        print("2) 创建知识库")
        r = await c.post("/api/datasets", json={"name": "自检知识库", "description": "smoke test"})
        ds = r.json()
        print("   ", ds["id"], ds["name"])
        ds_id = ds["id"]

        print("3) 上传两个文档（后台解析入库）")
        files = [
            ("files", ("fastgpt.md", DOC_A.encode(), "text/markdown")),
            ("files", ("rag.md", DOC_B.encode(), "text/markdown")),
        ]
        r = await c.post(f"/api/datasets/{ds_id}/documents", files=files)
        print("   ", [(d["name"], d["status"]) for d in r.json()])

        print("4) 等待索引完成")
        for _ in range(40):
            r = await c.get(f"/api/datasets/{ds_id}/documents")
            docs = r.json()
            if all(d["status"] in ("ready", "error") for d in docs):
                break
            await asyncio.sleep(0.25)
        for d in docs:
            print(f"    {d['name']}: {d['status']} ({d['chunk_count']} 段)")
            if d["status"] == "error":
                print("    ERROR:", d["error"])
                return 1

        print("5) 纯检索（混合模式）")
        r = await c.post(
            "/api/search",
            json={"query": "FastGPT 的三层数据结构是什么", "dataset_ids": [ds_id], "top_k": 3},
        )
        data = r.json()
        print(f"    命中 {len(data['hits'])} 条，耗时 {data['latency_ms']}ms")
        for h in data["hits"]:
            print(f"    - [{h['score']:.4f}] {h['document_name']} #{h['seq']}: {h['content'][:48]}...")

        print("6) 三种模式对比")
        for mode in ("vector", "keyword", "hybrid"):
            r = await c.post(
                "/api/search",
                json={"query": "RRF 融合排序", "dataset_ids": [ds_id], "mode": mode, "top_k": 2},
            )
            hits = r.json()["hits"]
            print(f"    {mode:8s} -> " + " | ".join(f"{h['document_name']}#{h['seq']}" for h in hits))

        print("7) 本地 Rerank（开启后还原）")
        before_rerank = (await c.get("/api/settings")).json()
        try:
            r = await c.put(
                "/api/settings",
                json={"rerank_enabled": True, "rerank_provider": "local"},
            )
            assert r.status_code == 200, f"开启重排失败: {r.text}"
            r = await c.post(
                "/api/search",
                json={
                    "query": "FastGPT 三层数据结构",
                    "dataset_ids": [ds_id],
                    "top_k": 3,
                },
            )
            rerank_hits = r.json()["hits"]
            assert rerank_hits, "重排后没有命中"
            assert all(h["source"] == "rerank" for h in rerank_hits), "命中来源不是 rerank"
            print("    命中来源:", sorted({h["source"] for h in rerank_hits}))
        finally:
            r = await c.put(
                "/api/settings",
                json={
                    "rerank_enabled": before_rerank["rerank_enabled"],
                    "rerank_provider": before_rerank["rerank_provider"],
                },
            )
            assert r.status_code == 200, f"还原重排配置失败: {r.text}"

        print("8) RAG 问答（非流式）")
        r = await c.post(
            "/api/chat",
            json={
                "question": "FastGPT 支持哪几种检索模式？",
                "dataset_ids": [ds_id],
                "stream": False,
            },
        )
        ans = r.json()
        conv_id = ans["conversation_id"]
        print("    回答:", ans["answer"][:200].replace("\n", " "))
        print("    引用:", [(c["index"], c["document_name"]) for c in ans["citations"]])

        print("9) RAG 问答（流式 SSE）")
        stream_conv_id = None
        async with c.stream(
            "POST",
            "/api/chat",
            json={"question": "为什么要做文本切分？", "dataset_ids": [ds_id], "stream": True},
        ) as resp:
            events = []
            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    events.append(line[6:].strip())
                if line.startswith("data:"):
                    try:
                        payload = json.loads(line[5:].strip())
                        if "conversation_id" in payload:
                            stream_conv_id = payload["conversation_id"]
                    except json.JSONDecodeError:
                        pass
            print("    收到事件序列:", events[:6], "..." if len(events) > 6 else "")
            assert "citations" in events and "done" in events, "SSE 事件缺失"

        print("10) 会话历史落库与读取")
        # 只操作本次自检产生的会话，不碰用户已有的历史
        r = await c.get("/api/chat/conversations")
        convs = r.json()
        assert r.status_code == 200 and any(x["id"] == conv_id for x in convs), "会话未列入历史"
        r = await c.get(f"/api/chat/conversations/{conv_id}/messages")
        msgs = r.json()
        print(f"    {conv_id[:8]} -> {len(msgs)} 条消息")
        assert len(msgs) >= 2, "会话消息不完整"
        for cid in (conv_id, stream_conv_id):
            if cid:
                r = await c.delete(f"/api/chat/conversations/{cid}")
                assert r.status_code == 204, "删除会话失败"
        print("    两条自检会话已清理")

        print("11) 删除文档")
        victim = docs[0]
        r = await c.delete(f"/api/documents/{victim['id']}")
        print(f"    删除 {victim['name']} -> HTTP {r.status_code}（原有 {victim['chunk_count']} 段）")
        assert r.status_code == 204, f"删除文档应返回 204，实际 {r.status_code}: {r.text}"

        r = await c.get(f"/api/datasets/{ds_id}/documents")
        remaining = [d["name"] for d in r.json()]
        print("    剩余文档:", remaining)
        assert victim["name"] not in remaining, "删除后文档仍出现在列表中"

        r = await c.get(f"/api/datasets/{ds_id}")
        chunk_left = r.json()["chunk_count"]
        expected = sum(d["chunk_count"] for d in docs if d["name"] in remaining)
        print(f"    库内剩余片段: {chunk_left}（预期 {expected}）")
        assert chunk_left == expected, "文档删了但片段还在（级联删除失效）"

        r = await c.delete(f"/api/documents/{victim['id']}")
        print("    重复删除 ->", r.status_code)
        assert r.status_code == 404, "重复删除应返回 404"

        print("12) 清理")
        r = await c.delete(f"/api/datasets/{ds_id}")
        print("    删除状态:", r.status_code)

    print("\n全部通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
