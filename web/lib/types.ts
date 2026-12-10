export interface Dataset {
  id: string;
  name: string;
  description: string;
  embedding_model: string;
  document_count: number;
  chunk_count: number;
  created_at: string;
}

export interface DocumentItem {
  id: string;
  dataset_id: string;
  name: string;
  source_type: string;
  size: number;
  status: "pending" | "processing" | "ready" | "error";
  error: string;
  chunk_count: number;
  created_at: string;
}

export interface ChunkItem {
  id: string;
  document_id: string;
  document_name: string;
  seq: number;
  content: string;
}

export interface SearchHit {
  chunk_id: string;
  document_id: string;
  document_name: string;
  seq: number;
  content: string;
  score: number;
  source: string;
}

export interface SearchResult {
  query: string;
  mode: string;
  hits: SearchHit[];
  latency_ms: number;
}

export interface Citation {
  index: number;
  chunk_id: string;
  document_name: string;
  score: number;
  snippet: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  streaming?: boolean;
}

export type RetrievalMode = "hybrid" | "vector" | "keyword";

export interface Conversation {
  id: string;
  title: string;
  message_count: number;
  last_at: string;
  dataset_ids: string;
}

export interface StoredMessage {
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export interface Health {
  status: string;
  app: string;
  embedding: string;
  llm_configured: boolean;
  chat_model: string | null;
  retrieval_mode: string;
  rerank: string | null;
  rerank_provider: string | null;
  // 启动时数据库初始化失败的原因；非 null 说明接口会大面积失败
  db_error: string | null;
}

export interface Settings {
  api_base: string;
  chat_model: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_api_base: string;
  embedding_dim: number;
  temperature: number;
  has_api_key: boolean;
  api_key_masked: string;
  has_embedding_api_key: boolean;
  embedding_api_key_masked: string;
  rerank_enabled: boolean;
  rerank_provider: string;
  rerank_model: string;
  rerank_api_base: string;
  has_rerank_api_key: boolean;
  rerank_api_key_masked: string;
  llm_configured: boolean;
  source: string;
}

export interface ProbeResult {
  ok: boolean;
  detail: string;
}

export interface SettingsTest {
  embedding: ProbeResult;
  rerank: ProbeResult;
  chat: ProbeResult;
  api_base?: string;
  embedding_api_base?: string;
  rerank_api_base?: string;
}

export interface SettingsTestPayload {
  api_base?: string;
  api_key?: string;
  chat_model?: string;
  temperature?: number;
  embedding_provider?: string;
  embedding_model?: string;
  embedding_api_base?: string;
  embedding_api_key?: string;
  rerank_enabled?: boolean;
  rerank_provider?: string;
  rerank_model?: string;
  rerank_api_base?: string;
  rerank_api_key?: string;
}

export interface ModelList {
  ok: boolean;
  models: string[];
  base: string;
  detail: string;
}

export interface AgentSetup {
  mcp_config: {
    mcpServers: Record<string, { command: string; args: string[] }>;
  };
  api_base: string;
  tools_url: string;
  call_url: string;
  tools: string[];
  prompt: string;
}
