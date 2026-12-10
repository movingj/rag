"use client";

import { useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import type { SettingsTest } from "@/lib/types";
import { ConfirmDialog } from "./Dialog";

interface Props {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
  notify: (msg: string) => void;
}

interface Form {
  api_base: string;
  chat_model: string;
  temperature: number;
  embedding_provider: string;
  embedding_model: string;
  embedding_api_base: string;
  rerank_enabled: boolean;
  rerank_provider: string;
  rerank_model: string;
  rerank_api_base: string;
}

const EMPTY: Form = {
  api_base: "https://api.openai.com/v1",
  chat_model: "gpt-4o-mini",
  temperature: 0.3,
  embedding_provider: "auto",
  embedding_model: "text-embedding-3-small",
  embedding_api_base: "",
  rerank_enabled: false,
  rerank_provider: "openai",
  rerank_model: "",
  rerank_api_base: "",
};

const RERANK_MODELS = [
  { value: "BAAI/bge-reranker-v2-m3", label: "硅基流动 · 中英双语" },
  { value: "BAAI/bge-reranker-large", label: "硅基流动 · 中文" },
  { value: "jina-reranker-v2-base-multilingual", label: "Jina · 多语言" },
];

const EMBEDDING_MODELS = [
  { value: "text-embedding-3-small", label: "1536 维 · OpenAI" },
  { value: "text-embedding-3-large", label: "3072 维 · OpenAI" },
  { value: "text-embedding-ada-002", label: "1536 维 · OpenAI 旧版" },
  { value: "text-embedding-v3", label: "1024 维 · 阿里通义" },
  { value: "bge-m3", label: "1024 维 · BGE" },
  { value: "bge-large-zh-v1.5", label: "1024 维 · BGE 中文" },
  { value: "nomic-embed-text", label: "768 维 · Ollama" },
];

const PRESETS = [
  {
    name: "OpenAI",
    form: {
      api_base: "https://api.openai.com/v1",
      chat_model: "gpt-4o-mini",
      embedding_provider: "openai",
      embedding_model: "text-embedding-3-small",
    },
  },
  {
    name: "DeepSeek",
    form: {
      api_base: "https://api.deepseek.com/v1",
      chat_model: "deepseek-chat",
      embedding_provider: "mock",
      embedding_model: "text-embedding-3-small",
      embedding_api_base: "",
    },
  },
  {
    name: "通义千问",
    form: {
      api_base: "https://dashscope.aliyuncs.com/compatible-mode/v1",
      chat_model: "qwen-plus",
      embedding_provider: "openai",
      embedding_model: "text-embedding-v3",
      embedding_api_base: "",
    },
  },
  {
    name: "本地 Ollama",
    form: {
      api_base: "http://localhost:11434/v1",
      chat_model: "qwen2.5:7b",
      embedding_provider: "openai",
      embedding_model: "nomic-embed-text",
      embedding_api_base: "",
    },
  },
];

export default function SettingsDialog({ open, onClose, onSaved, notify }: Props) {
  const [form, setForm] = useState<Form>(EMPTY);
  const [keyInput, setKeyInput] = useState("");
  const [keyDirty, setKeyDirty] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [masked, setMasked] = useState("");
  const [embKeyInput, setEmbKeyInput] = useState("");
  const [embKeyDirty, setEmbKeyDirty] = useState(false);
  const [hasEmbKey, setHasEmbKey] = useState(false);
  const [embMasked, setEmbMasked] = useState("");
  const [rerankKeyInput, setRerankKeyInput] = useState("");
  const [rerankKeyDirty, setRerankKeyDirty] = useState(false);
  const [hasRerankKey, setHasRerankKey] = useState(false);
  const [rerankMasked, setRerankMasked] = useState("");
  const [dim, setDim] = useState(0);
  const [chatModels, setChatModels] = useState<string[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelsDetail, setModelsDetail] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [test, setTest] = useState<SettingsTest | null>(null);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError("");
    setConflict(false);
    setTest(null);
    setChatModels([]);
    setModelsDetail("");
    setKeyInput("");
    setKeyDirty(false);
    setEmbKeyInput("");
    setEmbKeyDirty(false);
    setRerankKeyInput("");
    setRerankKeyDirty(false);
    api
      .getSettings()
      .then((s) => {
        setForm({
          api_base: s.api_base,
          chat_model: s.chat_model,
          temperature: s.temperature,
          embedding_provider: s.embedding_provider,
          embedding_model: s.embedding_model,
          embedding_api_base: s.embedding_api_base,
          rerank_enabled: s.rerank_enabled,
          rerank_provider: s.rerank_provider,
          rerank_model: s.rerank_model,
          rerank_api_base: s.rerank_api_base,
        });
        setHasKey(s.has_api_key);
        setMasked(s.api_key_masked);
        setHasEmbKey(s.has_embedding_api_key);
        setEmbMasked(s.embedding_api_key_masked);
        setHasRerankKey(s.has_rerank_api_key);
        setRerankMasked(s.rerank_api_key_masked);
        setDim(s.embedding_dim);
        void fetchModels({ api_base: s.api_base }, true);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [open]);

  if (!open) return null;

  const isMock = form.embedding_provider !== "openai";

  async function fetchModels(
    overrides?: { api_base?: string; api_key?: string },
    silent = false
  ) {
    setModelsLoading(true);
    if (!silent) setError("");
    try {
      const r = await api.listModels({
        api_base: overrides?.api_base ?? form.api_base,
        api_key: overrides?.api_key ?? (keyDirty ? keyInput : undefined),
      });
      setChatModels(r.models);
      setModelsDetail(r.detail);
      return r;
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setModelsDetail(msg);
      if (!silent) setError(msg);
      return null;
    } finally {
      setModelsLoading(false);
    }
  }

  /**
   * 用弹窗里「当前填写」的值测试，而不是已保存的值。
   * 密钥只在用户改过时才带上（未改时传 undefined，后端沿用已保存的 Key）。
   */
  function buildTestPayload() {
    return {
      api_base: form.api_base,
      api_key: keyDirty ? keyInput : undefined,
      chat_model: form.chat_model,
      temperature: form.temperature,
      embedding_provider: form.embedding_provider,
      embedding_model: form.embedding_model,
      embedding_api_base: form.embedding_api_base,
      embedding_api_key: embKeyDirty ? embKeyInput : undefined,
      rerank_enabled: form.rerank_enabled,
      rerank_provider: form.rerank_provider,
      rerank_model: form.rerank_model,
      rerank_api_base: form.rerank_api_base,
      rerank_api_key: rerankKeyDirty ? rerankKeyInput : undefined,
    };
  }

  async function handleTest() {
    setTesting(true);
    setTest(null);
    setError("");
    try {
      setTest(await api.testSettings(buildTestPayload()));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setTesting(false);
    }
  }

  async function handleSave() {
    setSaving(true);
    setError("");
    setConflict(false);
    const payload: Record<string, unknown> = { ...form };
    if (keyDirty) payload.api_key = keyInput;
    if (embKeyDirty) payload.embedding_api_key = embKeyInput;
    if (rerankKeyDirty) payload.rerank_api_key = rerankKeyInput;
    try {
      const s = await api.updateSettings(payload);
      setDim(s.embedding_dim);
      notify("配置已保存并生效");
      onSaved();
      onClose();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setConflict(true);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  async function handleResetVectors() {
    setConfirmReset(false);
    setResetting(true);
    setError("");
    try {
      const r = await api.resetVectors();
      notify(`已重建向量表（${r.embedding_dim} 维），重新索引 ${r.reindexed_documents} 个文档`);
      setConflict(false);
      onSaved();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setResetting(false);
    }
  }

  return (
    <>
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
      onClick={onClose}
    >
      <div
        className="max-h-full w-[540px] overflow-y-auto rounded-xl border border-line bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <h2 className="text-sm font-semibold">模型配置</h2>
          <button
            onClick={onClose}
            className="text-lg leading-none text-muted transition hover:text-ink"
          >
            ✕
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <div>
            <label className="mb-1.5 block text-xs text-muted">常用服务</label>
            <div className="flex flex-wrap gap-1.5">
              {PRESETS.map((p) => (
                <button
                  key={p.name}
                  onClick={() => {
                    setForm((f) => ({ ...f, ...p.form }));
                    setChatModels([]);
                    setModelsDetail("服务已切换，点「获取列表」刷新模型");
                  }}
                  className="rounded-md border border-line px-2.5 py-1 text-xs text-ink transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-600"
                >
                  {p.name}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs text-muted">服务地址（OpenAI 兼容）</label>
            <input
              value={form.api_base}
              onChange={(e) => setForm({ ...form, api_base: e.target.value })}
              placeholder="https://api.openai.com/v1"
              className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-muted">
              API Key
              {hasKey && (
                <span className="ml-2 text-[11px] text-emerald-600">
                  已配置 {masked}
                </span>
              )}
            </label>
            <div className="flex gap-2">
              <input
                type="password"
                value={keyInput}
                onChange={(e) => {
                  setKeyInput(e.target.value);
                  setKeyDirty(true);
                }}
                placeholder={hasKey ? "留空则不修改" : "sk-..."}
                className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
              />
              {hasKey && (
                <button
                  onClick={() => {
                    setKeyInput("");
                    setKeyDirty(true);
                  }}
                  className="shrink-0 rounded-md border border-line px-2.5 text-xs text-muted transition hover:border-red-300 hover:text-red-600"
                >
                  清除
                </button>
              )}
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-muted">
              仅存在本地数据库，接口返回时只显示掩码。
            </p>
          </div>

          <div className="grid grid-cols-[1fr_100px] gap-3">
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <label className="text-xs text-muted">对话模型</label>
                <button
                  type="button"
                  onClick={() => void fetchModels()}
                  disabled={modelsLoading}
                  className="rounded border border-line px-1.5 py-0.5 text-[11px] text-muted transition hover:border-blue-300 hover:text-blue-600 disabled:opacity-50"
                >
                  {modelsLoading ? "获取中…" : "获取列表"}
                </button>
              </div>
              <input
                list="chat-model-options"
                value={form.chat_model}
                onChange={(e) => setForm({ ...form, chat_model: e.target.value })}
                placeholder="gpt-4o-mini"
                className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
              />
              <datalist id="chat-model-options">
                {chatModels.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
              <p
                className="mt-1 truncate text-[11px] text-muted"
                title={modelsDetail || "可从服务拉取列表，也可以直接手动输入"}
              >
                {modelsDetail || "可从服务拉取列表，也可以直接手动输入"}
              </p>
            </div>
            <div>
              <label className="mb-1 block text-xs text-muted">温度</label>
              <input
                type="number"
                step="0.1"
                min="0"
                max="2"
                value={form.temperature}
                onChange={(e) =>
                  setForm({ ...form, temperature: Number(e.target.value) })
                }
                className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
              />
            </div>
          </div>

          <div className="border-t border-line pt-3.5">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-medium text-ink">向量检索</span>
              <span className="text-[11px] text-muted">当前维度 {dim}</span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs text-muted">向量来源</label>
                <select
                  value={form.embedding_provider === "openai" ? "openai" : "mock"}
                  onChange={(e) =>
                    setForm({ ...form, embedding_provider: e.target.value })
                  }
                  className="w-full rounded-md border border-line bg-white px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                >
                  <option value="mock">本地 mock（无需 Key）</option>
                  <option value="openai">OpenAI 兼容（真实向量）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-muted">向量模型</label>
                <input
                  list="embedding-model-options"
                  value={form.embedding_model}
                  onChange={(e) =>
                    setForm({ ...form, embedding_model: e.target.value })
                  }
                  placeholder="text-embedding-3-small"
                  className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                />
                <datalist id="embedding-model-options">
                  {EMBEDDING_MODELS.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </datalist>
              </div>
            </div>

            <div className="mt-3 space-y-3">
              <div>
                <label className="mb-1 block text-xs text-muted">
                  向量服务地址
                  <span className="ml-1.5 text-[11px] text-muted/70">可选</span>
                </label>
                <input
                  value={form.embedding_api_base}
                  onChange={(e) =>
                    setForm({ ...form, embedding_api_base: e.target.value })
                  }
                  placeholder="留空则复用上面对话服务的地址"
                  className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs text-muted">
                  向量服务 Key
                  <span className="ml-1.5 text-[11px] text-muted/70">可选</span>
                  {hasEmbKey && (
                    <span className="ml-2 text-[11px] text-emerald-600">
                      已配置 {embMasked}
                    </span>
                  )}
                </label>
                <div className="flex gap-2">
                  <input
                    type="password"
                    value={embKeyInput}
                    onChange={(e) => {
                      setEmbKeyInput(e.target.value);
                      setEmbKeyDirty(true);
                    }}
                    placeholder={
                      hasEmbKey ? "留空则不修改" : "留空则复用上面对话服务的 Key"
                    }
                    className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                  />
                  {hasEmbKey && (
                    <button
                      onClick={() => {
                        setEmbKeyInput("");
                        setEmbKeyDirty(true);
                      }}
                      className="shrink-0 rounded-md border border-line px-2.5 text-xs text-muted transition hover:border-red-300 hover:text-red-600"
                    >
                      清除
                    </button>
                  )}
                </div>
              </div>
            </div>

            <p className="mt-2 text-[11px] leading-relaxed text-muted">
              {isMock
                ? "当前用本地 mock 向量，上面的地址和 Key 不生效。"
                : "切换向量模型会改变维度，已有片段需重建索引后才能检索。"}
              想让 DeepSeek 负责对话、别家负责向量，把这里填成对应服务即可。
            </p>
          </div>

          <div className="rounded-lg border border-line p-3.5">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h3 className="text-[13px] font-semibold">结果重排</h3>
                <p className="mt-0.5 text-[11px] text-muted">
                  召回后对候选二次打分，不改向量维度
                </p>
              </div>
              <button
                onClick={() =>
                  setForm({ ...form, rerank_enabled: !form.rerank_enabled })
                }
                className={`relative h-5 w-9 shrink-0 rounded-full transition ${
                  form.rerank_enabled ? "bg-blue-600" : "bg-gray-300"
                }`}
                aria-label="启用重排"
              >
                <span
                  className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all ${
                    form.rerank_enabled ? "left-[18px]" : "left-0.5"
                  }`}
                />
              </button>
            </div>

            {form.rerank_enabled && (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs text-muted">重排方式</label>
                    <select
                      value={form.rerank_provider}
                      onChange={(e) =>
                        setForm({ ...form, rerank_provider: e.target.value })
                      }
                      className="w-full rounded-md border border-line bg-white px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                    >
                      <option value="openai">OpenAI 兼容接口</option>
                      <option value="local">本地 bigram（无需 Key）</option>
                    </select>
                  </div>
                  {form.rerank_provider === "openai" && (
                    <div>
                      <label className="mb-1 block text-xs text-muted">重排模型</label>
                      <input
                        list="rerank-model-options"
                        value={form.rerank_model}
                        onChange={(e) =>
                          setForm({ ...form, rerank_model: e.target.value })
                        }
                        placeholder="BAAI/bge-reranker-v2-m3"
                        className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                      />
                      <datalist id="rerank-model-options">
                        {RERANK_MODELS.map((m) => (
                          <option key={m.value} value={m.value}>
                            {m.label}
                          </option>
                        ))}
                      </datalist>
                    </div>
                  )}
                </div>

                {form.rerank_provider === "openai" && (
                  <>
                    <div>
                      <label className="mb-1 block text-xs text-muted">
                        重排服务地址
                        <span className="ml-1.5 text-[11px] text-muted/70">可选</span>
                      </label>
                      <input
                        value={form.rerank_api_base}
                        onChange={(e) =>
                          setForm({ ...form, rerank_api_base: e.target.value })
                        }
                        placeholder="留空则复用向量 / 对话服务地址"
                        className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs text-muted">
                        重排服务 Key
                        <span className="ml-1.5 text-[11px] text-muted/70">可选</span>
                        {hasRerankKey && (
                          <span className="ml-2 text-[11px] text-emerald-600">
                            已配置 {rerankMasked}
                          </span>
                        )}
                      </label>
                      <div className="flex gap-2">
                        <input
                          type="password"
                          value={rerankKeyInput}
                          onChange={(e) => {
                            setRerankKeyInput(e.target.value);
                            setRerankKeyDirty(true);
                          }}
                          placeholder={
                            hasRerankKey ? "留空则不修改" : "留空则复用向量 / 对话服务 Key"
                          }
                          className="w-full rounded-md border border-line px-2.5 py-2 text-[13px] outline-none focus:border-blue-600"
                        />
                        {hasRerankKey && (
                          <button
                            onClick={() => {
                              setRerankKeyInput("");
                              setRerankKeyDirty(true);
                            }}
                            className="shrink-0 rounded-md border border-line px-2.5 text-xs text-muted transition hover:border-red-300 hover:text-red-600"
                          >
                            清除
                          </button>
                        )}
                      </div>
                    </div>
                  </>
                )}
                <p className="text-[11px] leading-relaxed text-muted">
                  重排失败时会自动保留原来的混合检索排序，不会导致问答失败。
                </p>
              </div>
            )}
          </div>

          {test && (
            <div className="space-y-1.5 rounded-lg bg-gray-50 p-3">
              <p className="text-[11px] leading-relaxed text-muted">
                按当前填写的内容测试（未保存），对话地址：
                <span className="font-mono text-ink">{test.api_base || form.api_base}</span>
              </p>
              {(
                [
                  ["向量模型", test.embedding],
                  ["结果重排", test.rerank],
                  ["对话模型", test.chat],
                ] as const
              ).map(([label, r]) => (
                <div key={label} className="flex gap-2 text-[12px] leading-relaxed">
                  <span
                    className={`shrink-0 font-medium ${
                      r.ok ? "text-emerald-600" : "text-red-600"
                    }`}
                  >
                    {r.ok ? "✓" : "✗"} {label}
                  </span>
                  <span className="text-muted">{r.detail}</span>
                </div>
              ))}
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[12px] leading-relaxed text-amber-800">
              {error}
              {conflict && (
                <button
                  onClick={() => setConfirmReset(true)}
                  disabled={resetting}
                  className="mt-2 block rounded-md bg-amber-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-amber-700 disabled:opacity-50"
                >
                  {resetting ? "重建中…" : "重建向量索引"}
                </button>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 border-t border-line px-5 py-3">
          <button
            onClick={handleTest}
            disabled={testing || loading}
            className="rounded-md border border-line px-3 py-1.5 text-xs text-ink transition hover:border-blue-300 hover:text-blue-600 disabled:opacity-50"
          >
            {testing ? "测试中…" : "测试连接"}
          </button>
          <div className="flex-1" />
          <button
            onClick={onClose}
            className="rounded-md px-3 py-1.5 text-xs text-muted transition hover:text-ink"
          >
            取消
          </button>
          <button
            onClick={handleSave}
            disabled={saving || loading}
            className="rounded-md bg-blue-600 px-4 py-1.5 text-xs font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            {saving ? "保存中…" : "保存"}
          </button>
        </div>
      </div>
    </div>

    {confirmReset && (
      <ConfirmDialog
        title="重建向量索引"
        danger
        confirmText="开始重建"
        message="将清空全部向量并按新维度重建，随后自动重新索引已有文档。原始文件保留，确定继续？"
        onCancel={() => setConfirmReset(false)}
        onConfirm={handleResetVectors}
      />
    )}
  </>
  );
}
