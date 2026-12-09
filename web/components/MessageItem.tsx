"use client";

import type { Message } from "@/lib/types";

export default function MessageItem({ message }: { message: Message }) {
  const isUser = message.role === "user";
  const maxScore = Math.max(...(message.citations ?? []).map((c) => c.score), 1e-9);

  return (
    <div className={`flex w-full max-w-[820px] gap-2.5 ${isUser ? "flex-row-reverse self-end" : ""}`}>
      <div
        className={`grid h-7 w-7 shrink-0 place-items-center rounded-md text-xs font-semibold ${
          isUser ? "bg-blue-600 text-white" : "bg-slate-100 text-muted"
        }`}
      >
        {isUser ? "我" : "AI"}
      </div>

      <div className={`flex min-w-0 flex-1 flex-col gap-2 ${isUser ? "items-end" : ""}`}>
        <div
          className={`max-w-full whitespace-pre-wrap break-words rounded-[10px] border px-3.5 py-2.5 text-sm leading-[1.75] ${
            isUser
              ? "border-blue-600 bg-blue-600 text-white"
              : "border-line bg-white text-ink"
          } ${message.streaming && !message.content ? "caret" : ""}`}
        >
          {message.content}
          {message.streaming && message.content && <span className="caret" />}
        </div>

        {message.citations && message.citations.length > 0 && (
          <details className="w-full border-t border-dashed border-line pt-2">
            <summary className="cursor-pointer select-none text-xs text-muted">
              查看引用（{message.citations.length}）
            </summary>
            <div className="mt-1.5 space-y-1.5">
              {message.citations.map((c) => (
                <div
                  key={c.chunk_id}
                  className="rounded-md border border-line bg-gray-50 px-2.5 py-1.5 text-xs leading-relaxed text-gray-700"
                >
                  <span className="font-semibold text-blue-600">[{c.index}]</span>{" "}
                  {c.document_name} · 相关度 {(c.score / maxScore).toFixed(2)}
                  <br />
                  {c.snippet}
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}
