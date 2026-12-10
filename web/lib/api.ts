import type {
  AgentSetup,
  ChunkItem,
  Citation,
  Conversation,
  Dataset,
  DocumentItem,
  Health,
  ModelList,
  StoredMessage,
  RetrievalMode,
  SearchResult,
  Settings,
  SettingsTest,
  SettingsTestPayload,
} from "./types";

/**
 * 后端地址。
 *
 * 部署到 Vercel（单项目 Services）时前后端同源，应该请求 `/api/...` 相对路径，
 * 也就是 BASE 必须为空字符串。这里不能写成 `env ?? "http://127.0.0.1:8000"`：
 * Next.js 在构建时会把「值为空字符串的 NEXT_PUBLIC_*」直接优化掉，
 * 于是 process.env.NEXT_PUBLIC_API_BASE 变成 undefined，?? 就回退到本地地址，
 * 部署后浏览器就会去请求 http://127.0.0.1:8000（用户自己的电脑），必然失败。
 *
 * 所以判断逻辑是：显式配了非空地址才用它，否则一律走同源相对路径。
 * 本地开发时前端在 :3000、后端在 :8000，不同源，需要在 web/.env.local 里
 * 显式写 NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000。
 */
const RAW_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "").trim();
const BASE = RAW_BASE.replace(/\/+$/, "");

/**
 * 当前实际请求的后端前缀，用于排查「接口打到哪去了」。
 * 空字符串表示同源相对路径（部署在 Vercel 时的正常状态）。
 * 在浏览器控制台执行 `window.__MINIRAG_API_BASE__` 即可看到。
 */
export const API_BASE = BASE;

if (typeof window !== "undefined") {
  (window as unknown as Record<string, unknown>).__MINIRAG_API_BASE__ = BASE;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      /* 非 JSON 响应，保留 statusText */
    }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<Health>("/api/health"),

  listDatasets: () => request<Dataset[]>("/api/datasets"),

  createDataset: (name: string, description = "") =>
    request<Dataset>("/api/datasets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    }),

  updateDataset: (id: string, payload: { name?: string; description?: string }) =>
    request<Dataset>(`/api/datasets/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteDataset: (id: string) =>
    request<void>(`/api/datasets/${id}`, { method: "DELETE" }),

  listDocuments: (datasetId: string) =>
    request<DocumentItem[]>(`/api/datasets/${datasetId}/documents`),

  uploadDocuments: (datasetId: string, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<DocumentItem[]>(`/api/datasets/${datasetId}/documents`, {
      method: "POST",
      body: form,
    });
  },

  deleteDocument: (id: string) =>
    request<void>(`/api/documents/${id}`, { method: "DELETE" }),

  listChunks: (documentId: string) =>
    request<ChunkItem[]>(`/api/documents/${documentId}/chunks`),

  reindexDocument: (id: string) =>
    request<DocumentItem>(`/api/documents/${id}/reindex`, { method: "POST" }),

  search: (payload: {
    query: string;
    dataset_ids: string[];
    mode?: RetrievalMode;
    top_k?: number;
  }) =>
    request<SearchResult>("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  listConversations: (datasetId?: string) =>
    request<Conversation[]>(
      `/api/chat/conversations${
        datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ""
      }`
    ),

  getMessages: (conversationId: string) =>
    request<StoredMessage[]>(`/api/chat/conversations/${conversationId}/messages`),

  deleteConversation: (conversationId: string) =>
    request<void>(`/api/chat/conversations/${conversationId}`, { method: "DELETE" }),

  getAgentSetup: () => request<AgentSetup>("/api/tools/setup"),

  getSettings: () => request<Settings>("/api/settings"),

  listModels: (payload?: { api_base?: string; api_key?: string }) =>
    request<ModelList>("/api/settings/models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload ?? {}),
    }),

  updateSettings: (payload: Record<string, unknown>) =>
    request<Settings>("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  testSettings: (payload?: SettingsTestPayload) =>
    request<SettingsTest>("/api/settings/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload ?? {}),
    }),

  resetVectors: () =>
    request<{ reindexed_documents: number; embedding_dim: number }>(
      "/api/settings/reset-vectors",
      { method: "POST" }
    ),
};

export type ChatEvent =
  | { type: "meta"; conversationId: string }
  | { type: "citations"; citations: Citation[] }
  | { type: "delta"; text: string }
  | { type: "done"; latencyMs: number }
  | { type: "error"; message: string };

interface StreamChatOptions {
  question: string;
  datasetIds: string[];
  mode: RetrievalMode;
  conversationId?: string | null;
  signal?: AbortSignal;
}

/**
 * 手写 SSE 解析：按空行切帧，逐帧读 event/data。
 * 用异步生成器而不是回调，调用方可以直接 for await 消费。
 */
export async function* streamChat({
  question,
  datasetIds,
  mode,
  conversationId,
  signal,
}: StreamChatOptions): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question,
      dataset_ids: datasetIds,
      mode,
      conversation_id: conversationId ?? null,
      stream: true,
    }),
    signal,
  });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  if (!res.body) throw new Error("响应没有 body");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";

    for (const frame of frames) {
      let event = "message";
      const dataLines: string[] = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) continue;

      let payload: Record<string, unknown>;
      try {
        payload = JSON.parse(dataLines.join(""));
      } catch {
        continue;
      }

      if (event === "meta") {
        yield { type: "meta", conversationId: payload.conversation_id as string };
      } else if (event === "citations") {
        yield { type: "citations", citations: payload.citations as Citation[] };
      } else if (event === "delta") {
        yield { type: "delta", text: payload.text as string };
      } else if (event === "done") {
        yield { type: "done", latencyMs: (payload.latency_ms as number) ?? 0 };
      } else if (event === "error") {
        yield { type: "error", message: payload.message as string };
      }
    }
  }
}
