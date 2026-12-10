"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import AgentPage from "@/components/AgentPage";
import ChatPanel from "@/components/ChatPanel";
import IconRail from "@/components/IconRail";
import KnowledgeBasePage from "@/components/KnowledgeBasePage";
import SettingsDialog from "@/components/SettingsDialog";
import Sidebar from "@/components/Sidebar";
import { API_BASE, api, streamChat } from "@/lib/api";
import type {
  Conversation,
  Dataset,
  DocumentItem,
  Health,
  Message,
  RetrievalMode,
} from "@/lib/types";

function newId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : Math.random().toString(36).slice(2);
}

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [mode, setMode] = useState<RetrievalMode>("hybrid");
  const [busy, setBusy] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [view, setView] = useState<"chat" | "kb" | "agent">("chat");
  const deepLinkDone = useRef(false);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 2200);
  }, []);

  const loadDatasets = useCallback(async () => {
    const list = await api.listDatasets();
    setDatasets(list);
    return list;
  }, []);

  const loadDocuments = useCallback(async (datasetId: string) => {
    setDocuments(await api.listDocuments(datasetId));
  }, []);

  const loadConversations = useCallback(async (datasetId: string) => {
    const list = await api.listConversations(datasetId);
    setConversations(list);
    return list;
  }, []);

  useEffect(() => {
    api
      .health()
      .then((h) => {
        setHealth(h);
        // 后端活着但数据库初始化失败时，把真实原因直接抛给用户，
        // 否则界面上只会看到一堆「加载知识库失败」。
        if (h.db_error) {
          notify(`数据库不可用：${h.db_error.slice(0, 200)}`);
        }
      })
      .catch((e) => {
        setHealth(null);
        // 后端连不上时，把实际请求的地址一起报出来。
        // 如果是 127.0.0.1:8000，说明 NEXT_PUBLIC_API_BASE 被配成了本地地址。
        const target = API_BASE || "同源（当前域名）";
        notify(`后端连接失败：${e.message}（请求地址：${target}）`);
      });
    loadDatasets()
      .then((list) => {
        if (list.length) setCurrentId((cur) => cur ?? list[0].id);
      })
      .catch((e) => notify(`加载知识库失败：${e.message}`));
  }, [loadDatasets, notify]);

  const refreshHealth = useCallback(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  useEffect(() => {
    if (!currentId) {
      setDocuments([]);
      return;
    }
    loadDocuments(currentId).catch((e) => notify(`加载文档失败：${e.message}`));
  }, [currentId, loadDocuments, notify]);

  // 切换知识库时恢复该库最近一次的会话；刷新页面也能接着聊
  useEffect(() => {
    if (!currentId) {
      setMessages([]);
      setConversationId(null);
      setConversations([]);
      return;
    }
    loadConversations(currentId).catch(() => setConversations([]));

    const saved = window.localStorage.getItem(`minirag.conv.${currentId}`);
    if (!saved) {
      setConversationId(null);
      setMessages([]);
      return;
    }
    setConversationId(saved);
    api
      .getMessages(saved)
      .then((rows) =>
        setMessages(
          rows.map((r, i) => ({
            id: `history-${i}`,
            role: r.role,
            content: r.content,
          }))
        )
      )
      .catch(() => {
        window.localStorage.removeItem(`minirag.conv.${currentId}`);
        setConversationId(null);
        setMessages([]);
      });
  }, [currentId, loadConversations]);

  // 有文档在排队/处理中时轮询，全部就绪后自动停
  useEffect(() => {
    if (!currentId) return;
    const pending = documents.some(
      (d) => d.status === "pending" || d.status === "processing"
    );
    if (!pending) return;
    const timer = window.setTimeout(() => {
      loadDocuments(currentId);
      loadDatasets();
    }, 1200);
    return () => window.clearTimeout(timer);
  }, [documents, currentId, loadDocuments, loadDatasets]);

  const updateMessage = useCallback((id: string, patch: Partial<Message>) => {
    setMessages((prev) =>
      prev.map((m) => (m.id === id ? { ...m, ...patch } : m))
    );
  }, []);

  const appendDelta = useCallback((id: string, text: string) => {
    setMessages((prev) =>
      prev.map((m) => (m.id === id ? { ...m, content: m.content + text } : m))
    );
  }, []);

  const send = useCallback(
    async (question: string) => {
      if (!currentId) {
        notify("请先选择知识库");
        return;
      }
      const userId = newId();
      const botId = newId();

      setMessages((prev) => [
        ...prev,
        { id: userId, role: "user", content: question },
        { id: botId, role: "assistant", content: "", streaming: true },
      ]);
      setBusy(true);

      try {
        for await (const ev of streamChat({
          question,
          datasetIds: [currentId],
          mode,
          conversationId,
        })) {
          if (ev.type === "meta") {
            setConversationId(ev.conversationId);
            window.localStorage.setItem(
              `minirag.conv.${currentId}`,
              ev.conversationId
            );
            loadConversations(currentId).catch(() => undefined);
          }
          else if (ev.type === "citations")
            updateMessage(botId, { citations: ev.citations });
          else if (ev.type === "delta") appendDelta(botId, ev.text);
          else if (ev.type === "error")
            updateMessage(botId, { content: `出错了：${ev.message}` });
        }
      } catch (e) {
        updateMessage(botId, {
          content: `请求失败：${e instanceof Error ? e.message : String(e)}`,
        });
      } finally {
        updateMessage(botId, { streaming: false });
        setBusy(false);
      }
    },
    [currentId, mode, conversationId, notify, updateMessage, appendDelta, loadConversations]
  );

  // 支持 /?q=xxx 深链直达提问
  useEffect(() => {
    if (deepLinkDone.current || !currentId) return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("settings") === "1") setSettingsOpen(true);
    const q = params.get("q");
    if (!q) return;
    deepLinkDone.current = true;
    send(q);
  }, [currentId, send]);

  async function handleCreate(name: string) {
    try {
      const ds = await api.createDataset(name);
      await loadDatasets();
      setCurrentId(ds.id);
      notify("已创建，可以上传文档了");
    } catch (e) {
      notify(`创建失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function handleDeleteDataset(id: string) {
    try {
      await api.deleteDataset(id);
      const list = await loadDatasets();
      if (currentId === id) setCurrentId(list[0]?.id ?? null);
      notify("已删除");
    } catch (e) {
      notify(`删除失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function handleUpload(files: File[]) {
    if (!currentId) {
      notify("请先选择或新建一个知识库");
      return;
    }
    try {
      await api.uploadDocuments(currentId, files);
      notify("已提交，正在解析入库…");
      await loadDocuments(currentId);
      await loadDatasets();
    } catch (e) {
      notify(`上传失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function handleDeleteDocument(id: string) {
    try {
      await api.deleteDocument(id);
      if (currentId) await loadDocuments(currentId);
      await loadDatasets();
    } catch (e) {
      notify(`删除失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  function handleNewChat() {
    setMessages([]);
    setConversationId(null);
    if (currentId) window.localStorage.removeItem(`minirag.conv.${currentId}`);
  }

  async function handleSelectConversation(id: string) {
    setConversationId(id);
    if (currentId) window.localStorage.setItem(`minirag.conv.${currentId}`, id);
    try {
      const rows = await api.getMessages(id);
      setMessages(
        rows.map((r, i) => ({
          id: `history-${i}`,
          role: r.role,
          content: r.content,
        }))
      );
    } catch (e) {
      notify(`加载历史失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  async function handleDeleteConversation(id: string) {
    try {
      await api.deleteConversation(id);
      if (currentId) {
        if (conversationId === id) handleNewChat();
        await loadConversations(currentId);
      }
      notify("已删除该会话");
    } catch (e) {
      notify(`删除失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const v = params.get("view");
    if (v === "kb" || v === "agent") setView(v);
  }, []);

  function changeView(next: "chat" | "kb" | "agent") {
    setView(next);
    const url = new URL(window.location.href);
    if (next === "chat") url.searchParams.delete("view");
    else url.searchParams.set("view", next);
    window.history.replaceState({}, "", url);
  }

  async function handleReindexDocument(id: string) {
    try {
      await api.reindexDocument(id);
      notify("已提交重建，正在重新解析…");
      if (currentId) await loadDocuments(currentId);
      await loadDatasets();
    } catch (e) {
      notify(`重建失败：${e instanceof Error ? e.message : String(e)}`);
    }
  }

  const llmLabel = health?.llm_configured
    ? `已就绪 · ${health.chat_model}`
    : "已就绪 · 未配置大模型（抽取式回答）";

  return (
    <div className="flex h-full">
      <IconRail
        view={view}
        onChange={changeView}
        onSettings={() => setSettingsOpen(true)}
      />
      <div className="flex min-w-0 flex-1 flex-col">
      {view === "chat" ? (
        <>
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-line bg-white px-4">
        <span className="text-[15px] font-bold tracking-tight">
          Mini<span className="text-blue-600">RAG</span>
        </span>
        <span
          className={`rounded-full border px-2 py-0.5 text-[11px] ${
            health
              ? "border-blue-100 bg-blue-50 text-blue-600"
              : "border-line bg-gray-50 text-muted"
          }`}
        >
          {health ? `embedding: ${health.embedding}` : "连接中…"}
        </span>
        <span className="rounded-full border border-line bg-gray-50 px-2 py-0.5 text-[11px] text-muted">
          PostgreSQL · pgvector
        </span>
        <div className="flex-1" />
        <button
          onClick={() => setSettingsOpen(true)}
          className="rounded-md border border-line px-2.5 py-1 text-xs text-ink transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-600"
        >
          模型配置
        </button>
        <div className="flex items-center gap-1.5 text-xs text-muted">
          <span
            className={`h-[7px] w-[7px] rounded-full ${
              health ? "bg-emerald-600" : "bg-red-500"
            }`}
          />
          {health ? llmLabel : "服务未连接"}
        </div>
      </header>

      <main className="grid min-h-0 flex-1 grid-cols-[300px_1fr] overflow-hidden">
        <Sidebar
          datasets={datasets}
          currentId={currentId}
          documents={documents}
          onSelect={(id) => {
            setCurrentId(id);
            setMessages([]);
            setConversationId(null);
          }}
          onCreate={handleCreate}
          onDelete={handleDeleteDataset}
          onUpload={handleUpload}
          onDeleteDocument={handleDeleteDocument}
        />
        <ChatPanel
          messages={messages}
          busy={busy}
          mode={mode}
          onModeChange={setMode}
          onSend={send}
          onClear={handleNewChat}
          ready={!!currentId}
          conversations={conversations}
          activeConversationId={conversationId}
          onSelectConversation={handleSelectConversation}
          onDeleteConversation={handleDeleteConversation}
        />
      </main>
        </>
      ) : view === "agent" ? (
        <AgentPage notify={notify} onBackToChat={() => changeView("chat")} />
      ) : (
        <KnowledgeBasePage
          datasets={datasets}
          currentId={currentId}
          onSelectDataset={(id) => {
            setCurrentId(id);
            setMessages([]);
            setConversationId(null);
          }}
          onDatasetChanged={() => {
            loadDatasets();
          }}
          onCreateDataset={handleCreate}
          onDeleteDataset={handleDeleteDataset}
          documents={documents}
          onUpload={handleUpload}
          onDeleteDocument={handleDeleteDocument}
          onReindexDocument={handleReindexDocument}
          onBackToChat={() => changeView("chat")}
          onOpenSettings={() => setSettingsOpen(true)}
          health={health}
          notify={notify}
        />
      )}
      </div>

      <div
        className={`pointer-events-none fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-ink px-4 py-2 text-[13px] text-white transition-opacity ${
          toast ? "opacity-95" : "opacity-0"
        }`}
      >
        {toast}
      </div>

      <SettingsDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={refreshHealth}
        notify={notify}
      />
    </div>
  );
}
