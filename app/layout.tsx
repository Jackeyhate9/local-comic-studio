import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "Local Comic Studio · 本地漫画工作台",
  description: "本地运行的漫画创作工作台",
};
export default function Layout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
