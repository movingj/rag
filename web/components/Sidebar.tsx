"use client";

import { useRef, useState } from "react";
import type { Dataset, DocumentItem } from "@/lib/types";
import { ConfirmDialog, PromptDialog } from "./Dialog";

const STATUS_LABEL: Record<DocumentItem["status"], string> = {
  pending: "排队",
  processing: "处理中",
  ready: "就绪",
  error: "失败",
};

const STATUS_CLASS: Record<DocumentItem["status"], string> = {
  pending: "bg-amber-50 text-amber-600",
  processing: "bg-amber-50 text-amber-600",
  ready: "bg-emerald-50 text-emerald-600",
  error: "bg-red-50 text-red-600",
};

interface Props {
  datasets: Dataset[];
  currentId: string | null;
  documents: DocumentItem[];
  onSelect: (id: string) => void;
  onCreate: (name: string) => void;
  onDelete: (id: string) => void;
  onUpload: (files: File[]) => void;
  onDeleteDocument: (id: string) => void;
}

export default function Sidebar({
  datasets,
  currentId,
  documents,
  onSelect,
  onCreate,
  onDelete,
  onUpload,
  onDeleteDocument,
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [creating, setCreating] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<Dataset | null>(null);

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files);
    if (files.length) onUpload(files);
  }

  return (
    <>
    <aside className="flex min-h-0 flex-col overflow-hidden border-r border-line bg-white pb-2">
      <div className="flex items-center justify-between px-4 pb-2.5 pt-3.5">
        <span className="text-xs font-semibold tracking-wide text-muted">知识库</span>
        <button
          onClick={() => setCreating(true)}
          className="rounded-md border border-line px-2 py-0.5 text-xs text-ink transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-600"
        >
          + 新建
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-2">
        {datasets.length === 0 && (
          <p className="px-2 py-2 text-xs leading-relaxed text-muted">
            还没有知识库，点击右上角「新建」
          </p>
        )}

        {datasets.map((ds) => {
          const active = ds.id === currentId;
          return (
            <div
              key={ds.id}
              onClick={() => onSelect(ds.id)}
              className={`group mb-2 cursor-pointer rounded-lg border p-2.5 transition ${
                active
                  ? "border-blue-600 bg-blue-50"
                  : "border-line bg-white hover:border-blue-200"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-[13px] font-semibold leading-snug">{ds.name}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    setPendingDelete(ds);
                  }}
                  className="shrink-0 text-[11px] text-muted opacity-0 transition group-hover:opacity-100 hover:text-red-600"
                >
                  删除
                </button>
              </div>
              <p className="mt-1 text-[11.5px] text-muted">
                {ds.document_count} 个文档 · {ds.chunk_count} 个片段
              </p>
            </div>
          );
        })}
      </div>

      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`mx-2.5 mb-3 cursor-pointer rounded-lg border-[1.5px] border-dashed px-3 py-3 text-center text-xs transition ${
          dragging
            ? "border-blue-600 bg-blue-50 text-blue-600"
            : "border-line text-muted hover:border-blue-600 hover:bg-blue-50 hover:text-blue-600"
        }`}
      >
        点击或拖拽文件到此处上传
        <br />
        <span className="text-[11px]">pdf / docx / md / txt / html / csv</span>
      </div>
      <input
        ref={inputRef}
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

      <div className="max-h-60 min-h-0 overflow-y-auto border-t border-line px-2.5 pb-1 pt-2">
        {documents.length > 0 && (
          <p className="px-1.5 pb-1.5 text-[11px] text-muted">文档</p>
        )}
        {documents.map((doc) => (
          <div
            key={doc.id}
            title={doc.status === "error" ? doc.error : doc.name}
            className="group flex items-center gap-2 rounded-md px-1.5 py-[5px] text-[12.5px] hover:bg-gray-50"
          >
            <span className="flex-1 truncate">{doc.name}</span>
            <span
              className={`shrink-0 rounded px-1.5 py-px text-[10.5px] ${
                STATUS_CLASS[doc.status]
              }`}
            >
              {doc.status === "ready"
                ? `${doc.chunk_count} 段`
                : STATUS_LABEL[doc.status]}
            </span>
            <button
              onClick={() => onDeleteDocument(doc.id)}
              className="shrink-0 text-[11px] text-muted opacity-0 transition group-hover:opacity-100 hover:text-red-600"
            >
              ✕
            </button>
          </div>
        ))}
      </div>
    </aside>

    {creating && (
      <PromptDialog
        title="新建知识库"
        label="知识库名称"
        placeholder="例如：产品文档"
        confirmText="创建"
        onCancel={() => setCreating(false)}
        onSubmit={(name) => {
          setCreating(false);
          onCreate(name);
        }}
      />
    )}

    {pendingDelete && (
      <ConfirmDialog
        title="删除知识库"
        danger
        confirmText="删除"
        message={
          <>
            将删除「{pendingDelete.name}」及其下全部 {pendingDelete.document_count} 个文档、
            {pendingDelete.chunk_count} 个片段，且不可恢复。确定继续？
          </>
        }
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          const id = pendingDelete.id;
          setPendingDelete(null);
          onDelete(id);
        }}
      />
    )}
    </>
  );
}
