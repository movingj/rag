"use client";

/**
 * 应用内弹窗，替代 window.prompt / window.confirm。
 *
 * 原生对话框在 iframe（含各类内嵌预览面板）里常被浏览器直接拦截，
 * prompt() 静默返回 null、confirm() 静默返回 false，表现为「点了没反应」，
 * 而且不会有任何报错，排查成本极高。所以统一改用自绘弹窗。
 */

import { useEffect, useRef, useState } from "react";

interface ShellProps {
  title: string;
  children: React.ReactNode;
  footer: React.ReactNode;
  onClose: () => void;
}

function Shell({ title, children, footer, onClose }: ShellProps) {
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/30 p-4"
      onClick={onClose}
    >
      <div
        className="w-[380px] max-w-full rounded-xl border border-line bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="border-b border-line px-5 py-3.5">
          <h2 className="text-sm font-semibold">{title}</h2>
        </div>
        <div className="px-5 py-4">{children}</div>
        <div className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>
      </div>
    </div>
  );
}

const BTN_CANCEL =
  "rounded-md border border-line px-3 py-1.5 text-xs text-ink transition hover:bg-gray-50";
const BTN_PRIMARY =
  "rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50";
const BTN_DANGER =
  "rounded-md bg-red-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-red-700 disabled:opacity-50";

interface PromptProps {
  title: string;
  label?: string;
  placeholder?: string;
  defaultValue?: string;
  confirmText?: string;
  onCancel: () => void;
  onSubmit: (value: string) => void;
}

export function PromptDialog({
  title,
  label,
  placeholder,
  defaultValue = "",
  confirmText = "确定",
  onCancel,
  onSubmit,
}: PromptProps) {
  const [value, setValue] = useState(defaultValue);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const trimmed = value.trim();

  function submit() {
    if (trimmed) onSubmit(trimmed);
  }

  return (
    <Shell
      title={title}
      onClose={onCancel}
      footer={
        <>
          <button onClick={onCancel} className={BTN_CANCEL}>
            取消
          </button>
          <button onClick={submit} disabled={!trimmed} className={BTN_PRIMARY}>
            {confirmText}
          </button>
        </>
      }
    >
      {label && <label className="mb-1.5 block text-xs text-muted">{label}</label>}
      <input
        ref={inputRef}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") submit();
        }}
        placeholder={placeholder}
        className="w-full rounded-md border border-line px-3 py-2 text-sm outline-none transition focus:border-blue-500"
      />
    </Shell>
  );
}

interface ConfirmProps {
  title: string;
  message: React.ReactNode;
  confirmText?: string;
  danger?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmDialog({
  title,
  message,
  confirmText = "确定",
  danger = false,
  onCancel,
  onConfirm,
}: ConfirmProps) {
  return (
    <Shell
      title={title}
      onClose={onCancel}
      footer={
        <>
          <button onClick={onCancel} className={BTN_CANCEL}>
            取消
          </button>
          <button onClick={onConfirm} className={danger ? BTN_DANGER : BTN_PRIMARY}>
            {confirmText}
          </button>
        </>
      }
    >
      <p className="text-[13px] leading-relaxed text-ink">{message}</p>
    </Shell>
  );
}
