"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AgentSetup } from "@/lib/types";

interface Props {
  notify: (msg: string) => void;
  onBackToChat: () => void;
}

function CodeBlock({
  title,
  code,
  copyKey,
  copied,
  onCopy,
}: {
  title: string;
  code: string;
  copyKey: string;
  copied: string;
  onCopy: (key: string, text: string) => void;
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-white">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <span className="text-[12px] font-medium text-ink">{title}</span>
        <button
          type="button"
          onClick={() => onCopy(copyKey, code)}
          className="rounded-md border border-line px-2 py-1 text-[11px] text-muted transition hover:border-blue-300 hover:text-blue-600"
        >
          {copied === copyKey ? "已复制" : "一键复制"}
        </button>
      </div>
      <pre className="max-h-80 overflow-auto bg-[#111827] p-3.5 text-[11.5px] leading-relaxed text-[#e5e7eb]">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export default function AgentPage({ notify, onBackToChat }: Props) {
  const [setup, setSetup] = useState<AgentSetup | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState("");

  useEffect(() => {
    api
      .getAgentSetup()
      .then(setSetup)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  async function handleCopy(key: string, text: string) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      setCopied(key);
      window.setTimeout(() => setCopied(""), 1600);
      notify("已复制到剪贴板");
    } catch {
      notify("复制失败，请手动选择文本复制");
    }
  }

  const mcpJson = setup ? JSON.stringify(setup.mcp_config, null, 2) : "";
  const fnSnippet = setup
    ? `# 1. 获取 OpenAI 兼容的 tools 定义
curl ${setup.tools_url}

# 2. 模型返回 tool_calls 后，逐个执行
curl -X POST ${setup.call_url} \\
  -H 'Content-Type: application/json' \\
  -d '{"name":"search_knowledge","arguments":{"query":"RRF 是什么","top_k":3}}'`
    : "";

  return (
    <div className="flex h-full flex-col bg-[#f7f8fa]">
      <header className="flex h-[52px] shrink-0 items-center justify-between border-b border-line bg-white px-5">
        <div>
          <h1 className="text-[15px] font-bold tracking-tight">接入 Agent</h1>
          <p className="text-[11px] text-muted">把 MiniRAG 的知识库能力暴露给外部智能体</p>
        </div>
        <button
          onClick={onBackToChat}
          className="rounded-md border border-line px-3 py-1.5 text-xs text-muted transition hover:border-blue-300 hover:text-blue-600"
        >
          返回对话
        </button>
      </header>

      <main className="flex-1 overflow-y-auto p-6">
        <div className="mx-auto max-w-4xl space-y-5">
          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-[12px] text-red-600">
              加载接入配置失败：{error}
            </div>
          )}

          <div className="rounded-lg border border-line bg-white p-4">
            <div className="mb-2 flex items-center gap-2">
              <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-600">
                推荐
              </span>
              <span className="text-[13px] font-semibold">MCP Server</span>
            </div>
            <p className="text-[12px] leading-relaxed text-muted">
              标准 MCP stdio 服务，Cursor / Claude Desktop / Cline 等客户端可直接连接。配置里不需要数据库地址和模型
              Key——服务会复用项目的 .env 与数据库里保存的配置。
            </p>
          </div>

          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-blue-600 text-[11px] font-semibold text-white">
                1
              </span>
              <h2 className="text-[14px] font-semibold">复制下面的配置</h2>
            </div>
            <CodeBlock
              title="mcpServers 配置（JSON）"
              code={mcpJson || "加载中…"}
              copyKey="mcp"
              copied={copied}
              onCopy={handleCopy}
            />
            <p className="text-[11.5px] leading-relaxed text-muted">
              粘贴到客户端的 MCP 配置文件里，例如 Cursor 的 <code className="text-ink">.cursor/mcp.json</code> 或
              Claude Desktop 的 <code className="text-ink">claude_desktop_config.json</code>。
            </p>
          </section>

          <section className="space-y-3">
            <div className="flex items-center gap-2">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-blue-600 text-[11px] font-semibold text-white">
                2
              </span>
              <h2 className="text-[14px] font-semibold">重启客户端</h2>
            </div>
            <p className="pl-7 text-[12px] leading-relaxed text-muted">
              重启后客户端会自动列出 8 个知识库工具。调用失败时工具返回 {" "}
              <code className="text-ink">{"{ ok: false, error }"}</code>，不会抛 HTTP 500，方便智能体自行改参数重试。
            </p>
          </section>

          <div className="border-t border-line pt-5">
            <h2 className="mb-3 text-[14px] font-semibold">不用 MCP？用 Function Calling</h2>
            <p className="mb-3 text-[12px] leading-relaxed text-muted">
              直接把 <code className="text-ink">GET /api/tools</code> 的返回值放进 chat.completions 的{" "}
              <code className="text-ink">tools</code> 参数，模型产出 tool_calls 后逐个打到{" "}
              <code className="text-ink">POST /api/tools/call</code>。
            </p>
            <CodeBlock
              title="curl 示例"
              code={fnSnippet || "加载中…"}
              copyKey="fn"
              copied={copied}
              onCopy={handleCopy}
            />
          </div>

          <div className="border-t border-line pt-5">
            <h2 className="mb-3 text-[14px] font-semibold">方式三：提示词接入</h2>
            <p className="mb-3 text-[12px] leading-relaxed text-muted">
              适合已经能发 HTTP 请求、但没有 Function Calling / MCP 的 Agent。把下面的系统提示词整段复制过去即可；
              提示词里已经带上当前服务地址、工具清单和调用示例。
            </p>
            <p className="mb-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] leading-relaxed text-amber-700">
              注意：提示词本身不能凭空产生网络能力。外部 Agent 仍需具备浏览器或 HTTP 请求工具；如果完全没有工具调用能力，请使用上面的 MCP 或 Function Calling 方式。
            </p>
            <CodeBlock
              title="系统提示词（System Prompt）"
              code={setup?.prompt || "加载中…"}
              copyKey="prompt"
              copied={copied}
              onCopy={handleCopy}
            />
          </div>

          <div className="border-t border-line pt-5">
            <h2 className="mb-3 text-[14px] font-semibold">可用工具（8 个）</h2>
            <div className="flex flex-wrap gap-2">
              {(setup?.tools ?? []).map((tool) => (
                <code
                  key={tool}
                  className="rounded-md border border-line bg-white px-2 py-1 text-[11.5px] text-ink"
                >
                  {tool}
                </code>
              ))}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
