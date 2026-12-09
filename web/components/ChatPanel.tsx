"use client";

import { useEffect, useRef, useState } from "react";
import type { Conversation, Message, RetrievalMode } from "@/lib/types";
import MessageItem from "./MessageItem";

interface Props {
  messages: Message[];
  busy: boolean;
  mode: RetrievalMode;
  onModeChange: (m: RetrievalMode) => void;
  onSend: (question: string) => void;
  onClear: () => void;
  ready: boolean;
  conversations: Conversation[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onDeleteConversation: (id: string) => void;
}

const MODES: { value: RetrievalMode; label: string }[] = [
  { value: "hybrid", label: "混合检索（向量 + 关键词）" },
  { value: "vector", label: "仅向量检索（pgvector）" },
  { value: "keyword", label: "仅关键词检索（BM25）" },
];

export default function ChatPanel({
  messages,
  busy,
  mode,
  onModeChange,
  onSend,
  onClear,
  ready,
  conversations,
  activeConversationId,
  onSelectConversation,
  onDeleteConversation,
}: Props) {
  const [input, setInput] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  function submit() {
    const q = input.trim();
    if (!q || busy || !ready) return;
    setInput("");
    if (areaRef.current) areaRef.current.style.height = "auto";
    onSend(q);
  }

  return (
    <section className="relative flex min-h-0 flex-col overflow-hidden">
      <div className="flex shrink-0 items-center gap-2.5 border-b border-line bg-white px-5 py-2.5">
        <label className="text-xs text-muted">检索模式</label>
        <select
          value={mode}
          onChange={(e) => onModeChange(e.target.value as RetrievalMode)}
          className="rounded-md border border-line bg-white px-2 py-1 text-[12.5px] text-ink outline-none focus:border-blue-600"
        >
          {MODES.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>
        <div className="flex-1" />
        <button
          onClick={() => setHistoryOpen((v) => !v)}
          className={`rounded-md border px-2.5 py-1 text-xs transition ${
            historyOpen
              ? "border-blue-300 bg-blue-50 text-blue-600"
              : "border-line text-muted hover:border-blue-300 hover:text-blue-600"
          }`}
        >
          历史对话{conversations.length ? ` (${conversations.length})` : ""}
        </button>
        <button
          onClick={() => {
            setHistoryOpen(false);
            onClear();
          }}
          className="rounded-md border border-line px-2.5 py-1 text-xs text-muted transition hover:border-blue-300 hover:text-blue-600"
        >
          + 新对话
        </button>
      </div>

      {historyOpen && (
        <div className="absolute right-5 top-[42px] z-30 w-[360px] overflow-hidden rounded-lg border border-line bg-white shadow-xl">
          <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
            <span className="text-xs font-semibold">历史对话</span>
            <button
              onClick={() => setHistoryOpen(false)}
              className="text-xs text-muted hover:text-ink"
            >
              收起
            </button>
          </div>
          <div className="max-h-[360px] overflow-y-auto">
            {conversations.length === 0 && (
              <p className="px-3.5 py-8 text-center text-xs text-muted">还没有历史对话</p>
            )}
            {conversations.map((c) => (
              <div
                key={c.id}
                className={`group flex items-center gap-2 border-b border-line px-3.5 py-2.5 transition ${
                  c.id === activeConversationId ? "bg-blue-50" : "hover:bg-gray-50"
                }`}
              >
                <button
                  onClick={() => {
                    onSelectConversation(c.id);
                    setHistoryOpen(false);
                  }}
                  className="min-w-0 flex-1 text-left"
                >
                  <p className="truncate text-[12.5px] text-ink">{c.title}</p>
                  <p className="mt-0.5 text-[10.5px] text-muted">
                    {c.message_count} 条 ·{" "}
                    {new Date(c.last_at).toLocaleString("zh-CN", {
                      month: "2-digit",
                      day: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </p>
                </button>
                <button
                  title="删除这条会话"
                  onClick={() => onDeleteConversation(c.id)}
                  className="text-[11px] text-muted opacity-0 transition hover:text-red-600 group-hover:opacity-100"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div
        ref={listRef}
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-5 py-6"
      >
        {messages.length === 0 && (
          <div className="m-auto max-w-md text-center text-sm leading-relaxed text-muted">
            <h2 className="mb-2 text-base font-semibold text-ink">基于知识库的问答</h2>
            先在左侧新建知识库并上传文档，等状态变为「就绪」后即可提问。
            <br />
            回答会附带引用来源，展开「查看引用」可核对原文。
          </div>
        )}
        {messages.map((m) => (
          <MessageItem key={m.id} message={m} />
        ))}
      </div>

      <div className="shrink-0 border-t border-line bg-white px-5 pb-4 pt-3.5">
        <div className="mx-auto flex max-w-[860px] items-end gap-2.5">
          <textarea
            ref={areaRef}
            rows={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              const el = e.currentTarget;
              el.style.height = "auto";
              el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder="输入问题，Enter 发送，Shift+Enter 换行"
            className="max-h-40 min-h-[42px] flex-1 resize-none rounded-lg border border-line px-3 py-2.5 text-sm leading-normal outline-none transition focus:border-blue-600 focus:ring-[3px] focus:ring-blue-600/10"
          />
          <button
            onClick={submit}
            disabled={busy || !ready || !input.trim()}
            className="h-[42px] shrink-0 rounded-lg bg-blue-600 px-4 text-sm font-medium text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {busy ? "生成中" : "发送"}
          </button>
        </div>
      </div>
    </section>
  );
}
