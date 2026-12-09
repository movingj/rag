"use client";

/**
 * FastGPT 风格的知识库页面。
 * 布局：二级知识库菜单（数据集 / 搜索测试 / 配置）+ 主内容区。
 * 最左侧的图标导航由 page.tsx 提供。
 */

import {
  Fragment,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type RefObject,
  type SetStateAction,
} from "react";
import { api } from "@/lib/api";
import type {
  ChunkItem,
  Dataset,
  DocumentItem,
  Health,
  RetrievalMode,
  SearchResult,
  Settings,
} from "@/lib/types";
import { ConfirmDialog, PromptDialog } from "./Dialog";

type Tab = "dataset" | "test" | "config";

interface Props {
  datasets: Dataset[];
  currentId: string | null;
  onSelectDataset: (id: string) => void;
  onDatasetChanged: () => void;
  onCreateDataset: (name: string) => void;
  onDeleteDataset: (id: string) => void;
  documents: DocumentItem[];
  onUpload: (files: File[]) => void;
  onDeleteDocument: (id: string) => void;
  onReindexDocument: (id: string) => void;
  onBackToChat: () => void;
  onOpenSettings: () => void;
  health: Health | null;
  notify: (msg: string) => void;
}

const STATUS: Record<DocumentItem["status"], { text: string; cls: string }> = {
  pending: { text: "排队中", cls: "bg-amber-50 text-amber-600" },
  processing: { text: "索引向量化", cls: "bg-blue-50 text-blue-600" },
  ready: { text: "已就绪", cls: "bg-emerald-50 text-emerald-600" },
  error: { text: "训练异常", cls: "bg-red-50 text-red-600" },
};

function Icon({ name, className = "" }: { name: string; className?: string }) {
  const common = {
    className: `h-[15px] w-[15px] ${className}`,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  if (name === "dataset")
    return (
      <svg {...common}>
        <rect x="3" y="4" width="18" height="6" rx="1.5" />
        <rect x="3" y="14" width="18" height="6" rx="1.5" />
        <path d="M7 7h.01M7 17h.01" />
      </svg>
    );
  if (name === "test")
    return (
      <svg {...common}>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </svg>
    );
  if (name === "config")
    return (
      <svg {...common}>
        <circle cx="12" cy="12" r="3" />
        <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.04 1.56V21a2 2 0 1 1-4 0v-.08A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.64 15a1.7 1.7 0 0 0-1.56-1.04H3a2 2 0 1 1 0-4h.08A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.64a1.7 1.7 0 0 0 1.04-1.56V3a2 2 0 1 1 4 0v.08A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.36 9v.08A1.7 1.7 0 0 0 20.92 10H21a2 2 0 1 1 0 4h-.08a1.7 1.7 0 0 0-1.52 1Z" />
      </svg>
    );
  if (name === "file")
    return (
      <svg {...common}>
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />
        <path d="M14 2v6h6" />
      </svg>
    );
  if (name === "trash")
    return (
      <svg {...common}>
        <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" />
      </svg>
    );
  if (name === "refresh")
    return (
      <svg {...common}>
        <path d="M21 12a9 9 0 1 1-3-6.7" />
        <path d="M21 3v6h-6" />
      </svg>
    );
  if (name === "upload")
    return (
      <svg {...common}>
        <path d="M12 16V4m0 0L8 8m4-4 4 4" />
        <path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" />
      </svg>
    );
  return null;
}

export default function KnowledgeBasePage({
  datasets,
  currentId,
  onSelectDataset,
  onDatasetChanged,
  onCreateDataset,
  onDeleteDataset,
  documents,
  onUpload,
  onDeleteDocument,
  onReindexDocument,
  onBackToChat,
  onOpenSettings,
  health,
  notify,
}: Props) {
  const [tab, setTab] = useState<Tab>("dataset");
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [chunks, setChunks] = useState<ChunkItem[]>([]);
  const [pendingDocDelete, setPendingDocDelete] = useState<DocumentItem | null>(null);
  const [pendingDsDelete, setPendingDsDelete] = useState<Dataset | null>(null);
  const [creating, setCreating] = useState(false);

  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid");
  const [topK, setTopK] = useState(5);
  const [minScore, setMinScore] = useState(0);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [history, setHistory] = useState<string[]>([]);

  const [settings, setSettings] = useState<Settings | null>(null);
  const [formName, setFormName] = useState("");
  const [formDesc, setFormDesc] = useState("");
  const [saving, setSaving] = useState(false);

  const current = datasets.find((d) => d.id === currentId) ?? null;

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => setSettings(null));
  }, []);

  useEffect(() => {
    if (!current) return;
    setFormName(current.name);
    setFormDesc(current.description);
  }, [current?.id, current?.name, current?.description]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setOpenDoc(null);
    setChunks([]);
    setResult(null);
  }, [currentId]);

  async function toggleDoc(id: string) {
    if (openDoc === id) {
      setOpenDoc(null);
      return;
    }
    setOpenDoc(id);
    try {
      setChunks(await api.listChunks(id));
    } catch (e) {
      notify(`加载片段失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function runSearch(text = query) {
    const q = text.trim();
    if (!q || !currentId) return;
    setQuery(q);
    setSearching(true);
    try {
      const r = await api.search({ query: q, dataset_ids: [currentId], mode, top_k: topK });
      setResult(r);
      setHistory((h) => [q, ...h.filter((x) => x !== q)].slice(0, 8));
      window.localStorage.setItem("minirag.search.history", JSON.stringify(history));
    } catch (e) {
      notify(`测试失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setSearching(false);
    }
  }

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("minirag.search.history");
      if (saved) setHistory(JSON.parse(saved));
    } catch {
      /* 坏数据直接忽略 */
    }
  }, []);

  async function saveConfig() {
    if (!currentId || !formName.trim()) return;
    setSaving(true);
    try {
      await api.updateDataset(currentId, {
        name: formName.trim(),
        description: formDesc,
      });
      notify("已保存");
      onDatasetChanged();
    } catch (e) {
      notify(`保存失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setSaving(false);
    }
  }

  const visibleHits = result?.hits.filter((h) => h.score >= minScore) ?? [];

  return (
    <div className="flex h-full min-h-0">
      {/* 二级菜单 */}
      <div className="flex w-[214px] shrink-0 flex-col border-r border-line bg-[#fafbfc]">
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-sm font-bold text-white">
            M
          </div>
          <div className="min-w-0">
            <p className="text-[10px] text-muted">工作空间</p>
            <p className="truncate text-[13px] font-semibold">MiniRAG</p>
          </div>
        </div>

        <div className="px-3 pt-3">
          <p className="mb-1.5 px-1 text-[11px] text-muted">知识库</p>
          {datasets.map((ds) => (
            <button
              key={ds.id}
              onClick={() => onSelectDataset(ds.id)}
              className={`mb-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-[12.5px] transition ${
                ds.id === currentId
                  ? "border border-blue-100 bg-blue-50 font-medium text-blue-700"
                  : "border border-transparent text-ink hover:bg-white"
              }`}
            >
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded bg-blue-600/10 text-blue-600">
                <Icon name="dataset" />
              </span>
              <span className="truncate">{ds.name}</span>
            </button>
          ))}
          {datasets.length === 0 && (
            <p className="px-1 py-2 text-[11px] leading-relaxed text-muted">暂无知识库</p>
          )}
        </div>

        <nav className="mt-4 flex-1 px-2">
          {(
            [
              ["dataset", "数据集"],
              ["test", "搜索测试"],
              ["config", "配置"],
            ] as [Tab, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`mb-1 flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-[13px] transition ${
                tab === key
                  ? "bg-blue-100 font-medium text-blue-700"
                  : "text-[#4b5563] hover:bg-white"
              }`}
            >
              <Icon name={key} />
              {label}
            </button>
          ))}
        </nav>

        <div className="border-t border-line px-4 py-3 text-[11px] text-muted">
          <p className="mb-1 flex items-center gap-1.5">
            <span className="h-1.5 w-8 rounded-full bg-emerald-500" />
            QA 训练队列（空闲）
          </p>
          <p className="mb-3 flex items-center gap-1.5">
            <span className="h-1.5 w-8 rounded-full bg-emerald-500" />
            索引队列（空闲）
          </p>
          <button
            onClick={onBackToChat}
            className="w-full rounded-md border border-line bg-white px-2 py-1.5 text-[11.5px] text-ink transition hover:border-blue-300 hover:text-blue-600"
          >
            ← 返回对话
          </button>
        </div>
      </div>

      {/* 主内容 */}
      <main className="min-w-0 flex-1 overflow-y-auto bg-white">
        {!current ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted">
            <p>还没有知识库</p>
            <button
              onClick={() => setCreating(true)}
              className="rounded-md bg-blue-600 px-4 py-2 text-xs text-white hover:bg-blue-700"
            >
              创建知识库
            </button>
          </div>
        ) : tab === "dataset" ? (
          <DatasetPanel
            ds={current}
            documents={documents}
            dragging={dragging}
            setDragging={setDragging}
            fileRef={fileRef}
            onUpload={onUpload}
            openDoc={openDoc}
            chunks={chunks}
            onToggleDoc={toggleDoc}
            onReindex={onReindexDocument}
            onDelete={setPendingDocDelete}
            notify={notify}
          />
        ) : tab === "test" ? (
          <TestPanel
            query={query}
            setQuery={setQuery}
            mode={mode}
            setMode={setMode}
            topK={topK}
            setTopK={setTopK}
            minScore={minScore}
            setMinScore={setMinScore}
            searching={searching}
            result={result}
            visibleHits={visibleHits}
            history={history}
            setHistory={setHistory}
            onRun={runSearch}
            rerankLabel={
              settings?.rerank_enabled
                ? settings.rerank_provider === "local"
                  ? "本地 bigram"
                  : settings.rerank_model || settings.rerank_provider
                : null
            }
          />
        ) : (
          <ConfigPanel
            ds={current}
            health={health}
            settings={settings}
            formName={formName}
            setFormName={setFormName}
            formDesc={formDesc}
            setFormDesc={setFormDesc}
            saving={saving}
            onSave={saveConfig}
            onSettings={onOpenSettings}
            onDelete={() => setPendingDsDelete(current)}
          />
        )}
      </main>

      {creating && (
        <PromptDialog
          title="新建知识库"
          label="知识库名称"
          placeholder="例如：产品文档"
          confirmText="创建"
          onCancel={() => setCreating(false)}
          onSubmit={(name) => {
            setCreating(false);
            onCreateDataset(name);
          }}
        />
      )}
      {pendingDocDelete && (
        <ConfirmDialog
          title="删除文档"
          danger
          confirmText="删除"
          message={`将删除「${pendingDocDelete.name}」及其 ${pendingDocDelete.chunk_count} 个片段，不可恢复。`}
          onCancel={() => setPendingDocDelete(null)}
          onConfirm={() => {
            onDeleteDocument(pendingDocDelete.id);
            setPendingDocDelete(null);
          }}
        />
      )}
      {pendingDsDelete && (
        <ConfirmDialog
          title="删除知识库"
          danger
          confirmText="删除"
          message={`将删除「${pendingDsDelete.name}」及其下全部 ${pendingDsDelete.document_count} 个文档，不可恢复。`}
          onCancel={() => setPendingDsDelete(null)}
          onConfirm={() => {
            onDeleteDataset(pendingDsDelete.id);
            setPendingDsDelete(null);
          }}
        />
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 数据集                                                               */
/* ------------------------------------------------------------------ */

interface DatasetPanelProps {
  ds: Dataset;
  documents: DocumentItem[];
  dragging: boolean;
  setDragging: (v: boolean) => void;
  fileRef: RefObject<HTMLInputElement | null>;
  onUpload: (files: File[]) => void;
  openDoc: string | null;
  chunks: ChunkItem[];
  onToggleDoc: (id: string) => void;
  onReindex: (id: string) => void;
  onDelete: (doc: DocumentItem) => void;
  notify: (msg: string) => void;
}

function DatasetPanel({
  ds,
  documents,
  dragging,
  setDragging,
  fileRef,
  onUpload,
  openDoc,
  chunks,
  onToggleDoc,
  onReindex,
  onDelete,
  notify,
}: DatasetPanelProps) {
  return (
    <div className="px-8 py-6">
      <p className="mb-5 text-xs text-muted">
        根目录 <span className="mx-2 text-line">/</span>
        <span className="text-ink">{ds.name}</span>
      </p>

      <div className="mb-5 flex items-center gap-3">
        <h1 className="text-[17px] font-semibold">数据集</h1>
        <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-muted">
          {documents.length} 个文件
        </span>
        <div className="flex-1" />
        <button
          onClick={() => fileRef.current?.click()}
          className="flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-blue-700"
        >
          <Icon name="upload" />
          导入文档
        </button>
      </div>

      <div className="overflow-hidden rounded-lg border border-line">
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-[#fafbfc] text-[11.5px] text-muted">
            <tr>
              <th className="px-4 py-2.5 font-normal">文件名</th>
              <th className="w-24 px-3 py-2.5 font-normal">状态</th>
              <th className="w-20 px-3 py-2.5 text-right font-normal">片段</th>
              <th className="w-24 px-3 py-2.5 text-right font-normal">大小</th>
              <th className="w-36 px-3 py-2.5 font-normal">创建时间</th>
              <th className="w-32 px-3 py-2.5 text-right font-normal">操作</th>
            </tr>
          </thead>
          <tbody>
            {documents.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-12 text-center text-xs text-muted">
                  还没有文档，点击右上角「导入文档」或拖拽文件到下方区域
                </td>
              </tr>
            )}
            {documents.map((doc) => {
              const st = STATUS[doc.status];
              const expanded = openDoc === doc.id;
              return (
                <Fragment key={doc.id}>
                  <tr className="border-t border-line hover:bg-[#fafbfc]">
                    <td className="px-4 py-3">
                      <button
                        onClick={() => onToggleDoc(doc.id)}
                        className="flex items-center gap-2 text-left hover:text-blue-600"
                      >
                        <span className="text-blue-500">
                          <Icon name="file" />
                        </span>
                        <span className="max-w-[320px] truncate">{doc.name}</span>
                        <span className="text-[10px] text-muted">{expanded ? "▾" : "▸"}</span>
                      </button>
                      {doc.status === "error" && doc.error && (
                        <p className="mt-1 max-w-[420px] truncate text-[11px] text-red-500" title={doc.error}>
                          {doc.error}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <span className={`rounded px-1.5 py-0.5 text-[10.5px] ${st.cls}`}>
                        {st.text}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-right text-muted">{doc.chunk_count}</td>
                    <td className="px-3 py-3 text-right text-muted">
                      {(doc.size / 1024).toFixed(1)} KB
                    </td>
                    <td className="px-3 py-3 text-muted">
                      {new Date(doc.created_at).toLocaleString("zh-CN", {
                        month: "2-digit",
                        day: "2-digit",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex justify-end gap-2 text-[11px] text-muted">
                        <button
                          onClick={() => onToggleDoc(doc.id)}
                          className="hover:text-blue-600"
                        >
                          分块
                        </button>
                        <button
                          onClick={() => onReindex(doc.id)}
                          title="重新解析并索引"
                          className="hover:text-blue-600"
                        >
                          重建
                        </button>
                        <button
                          onClick={() => onDelete(doc)}
                          className="hover:text-red-600"
                        >
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                  {expanded && (
                    <tr className="border-t border-line bg-[#fafbfc]">
                      <td colSpan={6} className="px-6 py-3">
                        <p className="mb-2 flex items-center gap-2 text-[11px] text-muted">
                          分块预览
                          <span>{chunks.length} 段</span>
                          <button
                            onClick={() => {
                              navigator.clipboard
                                ?.writeText(chunks.map((c) => c.content).join("\n\n---\n\n"))
                                .then(() => notify("已复制全部分块"))
                                .catch(() => notify("复制失败"));
                            }}
                            className="rounded border border-line bg-white px-1.5 py-0.5 hover:text-blue-600"
                          >
                            复制全部
                          </button>
                        </p>
                        <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                          {chunks.map((c) => (
                            <div
                              key={c.id}
                              className="rounded-md border border-line bg-white px-3 py-2 text-[12px] leading-relaxed"
                            >
                              <span className="mr-2 rounded bg-blue-50 px-1.5 py-0.5 text-[10px] text-blue-600">
                                #{c.seq + 1}
                              </span>
                              <span className="whitespace-pre-wrap text-[#374151]">{c.content}</span>
                            </div>
                          ))}
                          {chunks.length === 0 && (
                            <p className="text-xs text-muted">暂无分块</p>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>

      <div
        onClick={() => fileRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          const files = Array.from(e.dataTransfer.files);
          if (files.length) onUpload(files);
        }}
        className={`mt-4 cursor-pointer rounded-lg border-[1.5px] border-dashed px-4 py-6 text-center text-xs transition ${
          dragging
            ? "border-blue-600 bg-blue-50 text-blue-600"
            : "border-line text-muted hover:border-blue-400 hover:bg-blue-50/40"
        }`}
      >
        点击或拖拽文件到这里导入，支持 pdf / docx / md / txt / html / csv
      </div>
      <input
        ref={fileRef}
        type="file"
        multiple
        hidden
        accept=".pdf,.docx,.md,.txt,.html,.htm,.csv,.json,.log"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          if (files.length) onUpload(files);
          e.target.value = "";
        }}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 搜索测试                                                             */
/* ------------------------------------------------------------------ */

interface TestPanelProps {
  query: string;
  setQuery: (v: string) => void;
  mode: RetrievalMode;
  setMode: (v: RetrievalMode) => void;
  topK: number;
  setTopK: (v: number) => void;
  minScore: number;
  setMinScore: (v: number) => void;
  searching: boolean;
  result: SearchResult | null;
  visibleHits: SearchResult["hits"];
  history: string[];
  setHistory: Dispatch<SetStateAction<string[]>>;
  onRun: (q?: string) => void;
  rerankLabel: string | null;
}

function TestPanel({
  query,
  setQuery,
  mode,
  setMode,
  topK,
  setTopK,
  minScore,
  setMinScore,
  searching,
  result,
  visibleHits,
  history,
  setHistory,
  onRun,
  rerankLabel,
}: TestPanelProps) {
  const MODE_LABEL: Record<RetrievalMode, string> = {
    hybrid: "混合检索（向量 + 关键词）",
    vector: "语义检索",
    keyword: "全文检索（BM25）",
  };

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(320px,42%)_1fr]">
      <div className="overflow-y-auto border-r border-line px-7 py-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-[15px] font-semibold">输入测试内容</h2>
          <span className="text-[11px] text-muted">搜索配置</span>
        </div>
        <textarea
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) onRun();
          }}
          placeholder="输入需要测试的内容"
          className="h-52 w-full resize-none rounded-lg border border-line px-3 py-2.5 text-[13px] leading-relaxed outline-none transition focus:border-blue-500"
        />
        <button
          onClick={() => onRun()}
          disabled={searching || !query.trim()}
          className="mt-3 w-full rounded-md bg-blue-600 py-2 text-xs font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
        >
          {searching ? "测试中…" : "测试"}
        </button>
        <p className="mt-1.5 text-right text-[10px] text-muted">⌘/Ctrl + Enter 快速测试</p>

        <h3 className="mb-2 mt-8 text-[14px] font-semibold">测试历史</h3>
        <div className="space-y-1.5">
          {history.length === 0 && <p className="text-xs text-muted">暂无历史</p>}
          {history.map((h) => (
            <div
              key={h}
              className="group flex items-center gap-2 rounded-md border border-line px-3 py-2 text-[12px] transition hover:border-blue-300"
            >
              <button
                onClick={() => onRun(h)}
                className="min-w-0 flex-1 truncate text-left hover:text-blue-600"
                title={h}
              >
                {h}
              </button>
              <button
                onClick={() =>
                  setHistory((prev) => {
                    const next = prev.filter((x) => x !== h);
                    window.localStorage.setItem("minirag.search.history", JSON.stringify(next));
                    return next;
                  })
                }
                className="text-muted opacity-0 transition hover:text-red-600 group-hover:opacity-100"
              >
                <Icon name="trash" />
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="overflow-y-auto px-7 py-6">
        <h2 className="mb-4 text-[15px] font-semibold">测试参数</h2>
        <div className="mb-6 grid grid-cols-4 gap-3 rounded-lg bg-[#f5f7ff] px-4 py-3">
          <label className="block">
            <span className="mb-1 block text-[11px] text-muted">搜索方式</span>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as RetrievalMode)}
              className="w-full rounded border border-line bg-white px-2 py-1.5 text-[11.5px] outline-none focus:border-blue-500"
            >
              {Object.entries(MODE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-[11px] text-muted">引用上限</span>
            <input
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
              className="w-full rounded border border-line bg-white px-2 py-1.5 text-[11.5px] outline-none focus:border-blue-500"
            />
          </label>
          <label className="block">
            <span className="mb-1 block text-[11px] text-muted">最低相关度</span>
            <input
              type="number"
              step={0.01}
              min={0}
              max={1}
              value={minScore}
              onChange={(e) => setMinScore(Math.max(0, Number(e.target.value) || 0))}
              className="w-full rounded border border-line bg-white px-2 py-1.5 text-[11.5px] outline-none focus:border-blue-500"
            />
          </label>
          <div>
            <span className="mb-1 block text-[11px] text-muted">结果重排</span>
            <span
              className={`block truncate py-1.5 text-[12px] ${
                rerankLabel ? "text-emerald-600" : "text-muted"
              }`}
              title={rerankLabel ?? "在「模型配置」里开启"}
            >
              {rerankLabel ?? "✕ 未启用"}
            </span>
          </div>
        </div>

        <div className="mb-3 flex items-center gap-2">
          <h2 className="text-[15px] font-semibold">测试结果</h2>
          {result && (
            <span className="text-[11px] text-muted">({result.latency_ms.toFixed(0)}ms)</span>
          )}
        </div>
        {!result && (
          <p className="rounded-lg border border-line bg-[#fafbfc] px-4 py-10 text-center text-xs text-muted">
            在左侧输入内容并点击「测试」，结果会显示在这里
          </p>
        )}
        <div className="space-y-3">
          {visibleHits.map((hit, i) => (
            <div key={hit.chunk_id} className="rounded-lg bg-[#f7f8fa] px-4 py-3.5">
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <span className="rounded-md border border-blue-200 bg-white px-2 py-1 text-[11px] text-blue-600">
                  #{i + 1} | {MODE_LABEL[hit.source as RetrievalMode] ?? hit.source}{" "}
                  {hit.score.toFixed(4)}
                </span>
              </div>
              <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-[#374151]">
                {hit.content}
              </p>
              <p className="mt-3 text-[11px] text-muted">
                {hit.document_name} · 第 {hit.seq + 1} 段
              </p>
            </div>
          ))}
          {result && visibleHits.length === 0 && (
            <p className="rounded-lg border border-line px-4 py-8 text-center text-xs text-muted">
              没有命中结果，试试降低「最低相关度」
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 配置                                                                 */
/* ------------------------------------------------------------------ */

interface ConfigPanelProps {
  ds: Dataset;
  health: Health | null;
  settings: Settings | null;
  formName: string;
  setFormName: (v: string) => void;
  formDesc: string;
  setFormDesc: (v: string) => void;
  saving: boolean;
  onSave: () => void;
  onSettings: () => void;
  onDelete: () => void;
}

function ConfigPanel({
  ds,
  health,
  settings,
  formName,
  setFormName,
  formDesc,
  setFormDesc,
  saving,
  onSave,
  onSettings,
  onDelete,
}: ConfigPanelProps) {
  const field = "w-full max-w-[420px] rounded-md border border-line px-3 py-2 text-[13px] outline-none transition focus:border-blue-500";
  const readonly = "w-full max-w-[420px] rounded-md border border-line bg-[#fafbfc] px-3 py-2 text-[13px] text-muted";

  return (
    <div className="px-8 py-6">
      <p className="mb-5 text-xs text-muted">
        根目录 <span className="mx-2 text-line">/</span>
        <span className="text-ink">{ds.name}</span> <span className="mx-2 text-line">/</span>
        配置
      </p>

      <div className="space-y-5">
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">知识库 ID</label>
          <div className={readonly}>{ds.id}</div>
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">索引模型</label>
          <div className={readonly}>
            {settings
              ? `${settings.embedding_provider}:${settings.embedding_model} · ${settings.embedding_dim} 维`
              : health?.embedding ?? "加载中…"}
          </div>
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">文件处理模型</label>
          <div className={readonly}>{health?.chat_model ?? "未配置（抽取式回答）"}</div>
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">数据规模</label>
          <div className={readonly}>
            {ds.document_count} 个文档 · {ds.chunk_count} 个片段
          </div>
        </div>

        <div className="border-t border-line pt-5" />

        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">知识库头像</label>
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-600 text-sm font-bold text-white">
            M
          </div>
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">知识库名称</label>
          <input
            value={formName}
            onChange={(e) => setFormName(e.target.value)}
            className={field}
          />
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">介绍</label>
          <textarea
            value={formDesc}
            onChange={(e) => setFormDesc(e.target.value)}
            placeholder="介绍这个知识库的用途"
            className={`${field} h-24 resize-none`}
          />
        </div>
        <div className="flex items-start gap-4">
          <label className="w-32 shrink-0 pt-2 text-[13px] font-medium">默认权限</label>
          <div className={readonly}>仅协作者访问（本地单机）</div>
        </div>

        <div className="flex items-center gap-3 border-t border-line pt-5">
          <button
            onClick={onSave}
            disabled={saving || !formName.trim()}
            className="rounded-md bg-blue-600 px-4 py-2 text-xs font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            {saving ? "保存中…" : "保存配置"}
          </button>
          <button
            onClick={onSettings}
            className="rounded-md border border-line px-3 py-2 text-xs text-ink transition hover:border-blue-300 hover:text-blue-600"
          >
            模型配置
          </button>
          <div className="flex-1" />
          <button
            onClick={onDelete}
            className="flex items-center gap-1.5 rounded-md border border-red-200 px-3 py-2 text-xs text-red-600 transition hover:bg-red-50"
          >
            <Icon name="trash" />
            删除知识库
          </button>
        </div>
      </div>
    </div>
  );
}
