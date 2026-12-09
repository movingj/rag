"""给运行中的服务灌入演示数据。

用法（先启动 uvicorn）：
    .venv/bin/python scripts/seed_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from scripts.demo_docs import DOCS

BASE = "http://127.0.0.1:8000"
DATASET_NAME = "示例知识库"


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as c:
        existing = (await c.get("/api/datasets")).json()
        ds = next((d for d in existing if d["name"] == DATASET_NAME), None)

        if ds:
            print(f"已存在「{DATASET_NAME}」，跳过创建")
        else:
            r = await c.post(
                "/api/datasets",
                json={"name": DATASET_NAME, "description": "内置演示数据，可随时删除"},
            )
            r.raise_for_status()
            ds = r.json()
            print(f"创建知识库：{ds['id']}")

        files = [
            ("files", (name, text.encode("utf-8"), "text/markdown"))
            for name, text in DOCS
        ]
        r = await c.post(f"/api/datasets/{ds['id']}/documents", files=files)
        r.raise_for_status()
        print(f"上传 {len(files)} 个文档")

        for _ in range(60):
            docs = (await c.get(f"/api/datasets/{ds['id']}/documents")).json()
            if all(d["status"] in ("ready", "error") for d in docs):
                break
            await asyncio.sleep(0.3)

        for d in docs:
            mark = "✓" if d["status"] == "ready" else "✗"
            print(f"  {mark} {d['name']:<18} {d['status']:<8} {d['chunk_count']} 段")
            if d["status"] == "error":
                print("    ", d["error"])

        r = await c.post(
            "/api/search",
            json={"query": "pgvector 用哪个算子做余弦检索", "dataset_ids": [ds["id"]], "top_k": 3},
        )
        hits = r.json()["hits"]
        print(f"\n检索自检：命中 {len(hits)} 条")
        for h in hits:
            print(f"  [{h['score']:.4f}] {h['document_name']} #{h['seq']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
