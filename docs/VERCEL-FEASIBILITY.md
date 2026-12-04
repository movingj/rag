# RAG 系统部署到 Vercel 的可行性检验

> 依据 Vercel 现行文档（2026-12 核对）。结论：**可行，但不能按「纯 Python Serverless 函数 + 本地状态」的原始方案部署**。需要把系统拆成 Functions + Daemons + 外部存储三部分。

---

## 1. 结论

| 问题 | 结论 |
| --- | --- |
| 能否把重构后的 RAG 部署到 Vercel | **能**，但要用 Services / Daemons / Blob / Marketplace 存储组合 |
| 原 demo 那套（milvus-lite + 内存任务 + 本地文件）能直接部署吗 | **不能**，这是之前 810MB 超限的根因 |
| 是否需要换平台 | 不必须；**Hobby 仅适合演示，生产建议 Pro** |
| 是否有功能必须砍掉 | 没有；但 OCR / 重排模型必须放进容器 Worker，不能塞进 Python 函数包 |
| 风险点 | Services、Daemons、Container Runtime、Queues、Large Functions 目前都是 **Beta** |

---

## 2. 硬限制核对

### 2.1 Vercel Functions（Python）

| 项目 | Hobby | Pro / Enterprise |
| --- | --- | --- |
| Python 函数包上限 | 500 MB（未压缩） | 500 MB；Large Functions Beta 可到 5 GB |
| 默认 / 最大执行时长 | 300 s / 300 s | 300 s / 800 s（1800 s 为 Beta） |
| 请求体 | 4.5 MB | 4.5 MB；20 MiB 为 Beta（需 4GB Performance + `VERCEL_SUPPORT_LARGE_REQUEST_BODY=1`） |
| 响应体 | 4.5 MB（流式除外） | 同左 |
| 内存 | 2 GB / 1 vCPU | 最高 4 GB / 2 vCPU |
| 文件描述符 | 1024（所有并发共享） | 同左 |
| 文件系统 | 部署目录只读，仅 `/tmp` 可写且实例间不共享 | 同左 |

> 之前报的 `LAMBDA_SIZE_EXCEEDED 810.66MB` 就是超过 500MB 函数包上限。
> 精简依赖（无 milvus-lite / OCR）实测 271MB，在限额内。

### 2.2 后台任务

| 能力 | 状态 | 套餐 | 说明 |
| --- | --- | --- | --- |
| Daemons | Beta | 全部 | 常驻容器，官方明确支持 **Celery / BullMQ / Sidekiq** |
| Queues | Beta | 全部 | 持久化消息、自动重试、至少一次投递；有 Python SDK |
| Workflows | Beta | 全部 | 多步骤、可暂停恢复的长任务 |
| Cron Jobs | GA | 全部 | 定时触发函数 |
| `waitUntil` | GA | 全部 | 仅适合响应后的短任务 |

**Daemons 关键限制**

- Hobby：每团队每月 **5 Active CPU-hours + 420 GB-hours 预置内存**。一个 2 GiB 实例空跑约 9 天就用完 420 GB-hours。
- Pro：同时最多 **16 vCPU / 32 GiB**，按 Active CPU + 预置内存计费。
- 仅生产环境；无 Preview、无自动扩缩容、无持久本地存储；必须提供 Dockerfile。
- 优雅停机默认 30 s，可配到 3600 s。

### 2.3 存储

| 需求 | Vercel 方案 | 状态 / 限制 |
| --- | --- | --- |
| 原始文件 | **Vercel Blob** | 全套餐，单文件最大 **5 TB**，支持浏览器直传，Python SDK 可用 |
| 元数据 / 任务 / 配置 | Marketplace **Neon Postgres** | 全套餐，外部服务，凭据注入环境变量 |
| 缓存 / 限流 / Broker | Marketplace **Upstash Redis** | 全套餐 |
| 向量 | Marketplace 向量服务 / Neon pgvector / Zilliz / Pinecone | 外部服务 |
| 运行时配置 | Global Config | 全套餐，读 < 1ms，适合 feature flag |
| 区域级缓存 | Runtime Cache | 全套餐，临时缓存 |

### 2.4 多服务与容器

- **Services（Beta，全套餐）**：一个项目内同时部署前端与 FastAPI 后端，共享路由/环境变量/域名，通过 `rewrites` 指向不同 service。
- **Container Runtime（Beta，全套餐）**：自定义 OCI 镜像跑函数，镜像受 Registry 限制（压缩层 2 GB、总镜像 15 GB、200 万 entries）——OCR / 重排模型放这里完全够。
- **Large Functions（Beta）**：Python 包上限可到 5 GB，但需要 Fluid + Active CPU；不优先依赖。

---

## 3. 设计模块 → Vercel 落点

| 模块 | Vercel 落点 | 可行性 |
| --- | --- | --- |
| Web UI | Services 中的 frontend（`frontend/`） | ✅ |
| REST API | Services 中的 Python service（`backend/app:app`） | ✅ |
| 鉴权 / 租户 | 应用代码 + Neon Postgres | ✅ |
| 知识库 / 文档元数据 | Neon Postgres | ✅ |
| 文件存储 | Blob client upload（绕开 4.5MB 请求体） | ✅ |
| 解析（PDF/DOCX/HTML） | Worker 容器内处理 | ✅ |
| OCR | Worker 容器（onnxruntime + opencv 约 220MB，容器装得下） | ✅ |
| 切分与富化 | Worker 容器 | ✅ |
| 向量化 | 外部 Embedding API + Upstash 缓存 | ✅ |
| 向量存储 | Marketplace 向量库 / Neon pgvector / Zilliz | ✅ |
| 混合检索 / RRF / 重排 | API 函数内编排；重排模型放容器或外部 API | ✅ |
| LLM 生成 / 流式 | API 函数 + SSE（流式不受 4.5MB 响应限制） | ✅ |
| 异步任务 | **Daemons + Celery + Upstash Redis**，或 Queues | ✅（Beta） |
| 缓存 / 限流 | Upstash Redis / Runtime Cache | ✅ |
| 可观测 / 评测 | Vercel Observability + 外部 Langfuse；评测放 Cron/Daemon | ✅ |
| 配置中心 | Global Config + Postgres | ✅ |

**没有模块被砍掉**，但有三处必须改造：

1. 文件不能落本地盘 → 全部走 Blob。
2. 任务不能靠 `asyncio.create_task` → 必须 Daemons / Queues。
3. OCR、重排模型不能进 Python 函数包 → 放容器 Worker。

---

## 4. 推荐部署形态

```mermaid
flowchart LR
    B[浏览器] -->|静态| FE[Services: frontend]
    B -->|/api/*| API[Services: Python API]
    B -->|直传文件| BL[(Vercel Blob)]
    API --> PG[(Neon Postgres)]
    API --> RD[(Upstash Redis)]
    API --> VS[(向量库)]
    API -->|发任务| RD
    BL --> WM[Daemon: Celery Worker]
    RD --> WM
    WM --> PG
    WM --> VS
```

### 4.1 vercel.json 骨架（Services 模式）

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "services": {
    "frontend": { "root": "frontend/" },
    "backend": { "root": "backend/", "entrypoint": "app:app" }
  },
  "daemons": {
    "worker": {
      "root": "worker/",
      "entrypoint": "Dockerfile",
      "instances": { "iad1": 1 }
    }
  },
  "rewrites": [
    { "source": "/api/(.*)", "destination": { "service": "backend" } },
    { "source": "/(.*)", "destination": { "service": "frontend" } }
  ]
}
```

注意：

- Services 模式下，`functions` / `buildCommand` / `installCommand` / `framework` 等键**不能放在顶层**，要移进对应 service 配置。
- rewrite 到 service 后，后端看到的路径可能仍带 `/api` 前缀，需保留 `backend/app/api_prefix.py` 做归一化。
- Daemon 用 Dockerfile 打包，Celery 连接 Upstash Redis；状态存 Postgres/Blob。

---

## 5. 套餐建议

### Hobby（仅演示）

- API 函数 + Blob + Neon 免费层 + Upstash 免费层。
- **不开 Daemon**：2 GiB 实例约 9 天耗尽月度内存配额。
- 入库改为在函数内同步完成（300 s 内），或只用 Queues 处理小文档。
- 不跑 OCR、不跑本地重排模型。

### Pro（推荐生产）

- Services：前端 + API 同项目。
- Daemons：1~N 个 Worker（Pro 同时 16 vCPU / 32 GiB）。
- Container Runtime：Worker 镜像装 OCR / 重排模型。
- Blob + Neon + Upstash + 独立向量库。
- 需要 800 s 时长或 20 MiB 请求体时再开对应配置。

---

## 6. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| Services / Daemons / Container / Queues 均为 Beta | API 与运维方式可能变动 | 保持 `services` / `daemons` 配置独立；业务代码通过 Protocol 与端口解耦 |
| Hobby Daemon 配额极低 | 常驻 Worker 不可用 | 演示走同步入库；生产上 Pro |
| 请求体 4.5 MB | 大文件上传失败 | 一律 Blob 直传，API 只收 key |
| 无持久本地磁盘 | 重启丢状态 | 所有状态进 Postgres / Blob / 向量库 |
| 函数调用时长上限 | 大文档入库超时 | 拆成队列任务，Daemon 内分段执行并落进度 |
| 多区域延迟 | 检索变慢 | 数据库与函数同 region；Redis 缓存查询向量与结果 |
| 成本 | Blob 下载流量、Daemon 预置内存、向量库 | 缓存命中优化；Worker 按队列长度配实例数；配额告警 |

---

## 7. 最终判断

**可以部署到 Vercel，但要按「Serverless API + 容器 Worker + 外部托管存储」的形态落地**：

- 原来的 810MB 超限问题已定位并可通过精简依赖 + 忽略规则解决；
- 重构方案里所有模块在 Vercel 上都有对应承载方式；
- 真正的约束不是「能不能」，而是 **Beta 特性依赖** 和 **Hobby 配额**。

**建议路径**：

1. 先在 Hobby 上部署前端 + API + Blob + Neon + Upstash，跑通同步入库与问答（验证功能）。
2. 再上 Pro，加 Daemon Worker 与容器镜像，接入 OCR / 重排 / 大文档异步入库。
3. 用独立向量库（Zilliz / Pinecone / Marketplace 向量服务）而非 milvus-lite。
4. 保留容器化 Dockerfile 作为退路：任何 Beta 能力不稳定时，可整体迁到容器平台而不改业务代码。
