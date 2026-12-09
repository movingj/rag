import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MiniRAG",
  description: "基于 FastAPI + PostgreSQL/pgvector 的简洁 RAG 系统",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body className="h-full font-sans">{children}</body>
    </html>
  );
}
