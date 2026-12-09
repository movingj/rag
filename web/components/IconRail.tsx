"use client";

/** FastGPT 风格的最左侧图标导航。 */

interface Props {
  view: "chat" | "kb" | "agent";
  onChange: (v: "chat" | "kb" | "agent") => void;
  onSettings: () => void;
}

function RailIcon({ name }: { name: "chat" | "kb" | "agent" | "gear" }) {
  const common = {
    className: "h-[19px] w-[19px]",
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  if (name === "chat")
    return (
      <svg {...common}>
        <path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9 9 0 0 1-4-.9L3 21l1.9-4.5A8.4 8.4 0 0 1 12 3.1a8.4 8.4 0 0 1 9 8.4Z" />
      </svg>
    );
  if (name === "kb")
    return (
      <svg {...common}>
        <ellipse cx="12" cy="5" rx="8" ry="3" />
        <path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
        <path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" />
      </svg>
    );
  if (name === "agent")
    return (
      <svg {...common}>
        <path d="M9 3v5M15 3v5" />
        <path d="M6 8h12v3a6 6 0 0 1-12 0V8Z" />
        <path d="M12 17v4" />
      </svg>
    );
  return (
    <svg {...common}>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.04 1.56V21a2 2 0 1 1-4 0v-.08A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.64 15a1.7 1.7 0 0 0-1.56-1.04H3a2 2 0 1 1 0-4h.08A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.64a1.7 1.7 0 0 0 1.04-1.56V3a2 2 0 1 1 4 0v.08A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.36 9v.08A1.7 1.7 0 0 0 20.92 10H21a2 2 0 1 1 0 4h-.08a1.7 1.7 0 0 0-1.52 1Z" />
    </svg>
  );
}

function Item({
  icon,
  label,
  active,
  onClick,
}: {
  icon: "chat" | "kb" | "agent" | "gear";
  label: string;
  active?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      title={label}
      className={`flex w-full flex-col items-center gap-1 py-2.5 text-[10px] transition ${
        active ? "bg-blue-50 font-medium text-blue-600" : "text-[#8b9099] hover:bg-gray-50 hover:text-ink"
      }`}
    >
      <RailIcon name={icon} />
      <span>{label}</span>
    </button>
  );
}

export default function IconRail({ view, onChange, onSettings }: Props) {
  return (
    <div className="flex w-[58px] shrink-0 flex-col items-center border-r border-line bg-white py-3">
      <div className="mb-4 flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-[15px] font-bold text-white shadow-sm">
        M
      </div>
      <div className="w-full px-1.5">
        <Item icon="chat" label="对话" active={view === "chat"} onClick={() => onChange("chat")} />
        <Item icon="kb" label="知识库" active={view === "kb"} onClick={() => onChange("kb")} />
        <Item icon="agent" label="接入" active={view === "agent"} onClick={() => onChange("agent")} />
      </div>
      <div className="flex-1" />
      <div className="w-full px-1.5">
        <Item icon="gear" label="配置" onClick={onSettings} />
      </div>
    </div>
  );
}
