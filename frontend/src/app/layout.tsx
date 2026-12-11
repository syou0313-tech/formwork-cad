import type { Metadata } from "next";
import { ApiErrorListener } from "@/components/ApiErrorListener";
import { SplashScreen } from "@/components/SplashScreen";
import { SupportChat } from "@/features/support-chat/SupportChat";
import { Toaster } from "sonner";
import "@fontsource-variable/inter/wght.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "型枠積算CAD",
  description: "AIの目で図面を解析し、型枠積算を簡易化・自動化する",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ja" suppressHydrationWarning>
      <body suppressHydrationWarning>
        {/* 起動演出。同じタブでは1回だけ・1.2秒（2026-08-11 UX検査で是正）。
            旧: 2.5秒＋フェード1秒を画面遷移のたびに再生し、実測 3.7 秒ブロックしていた */}
        <SplashScreen minDisplayTime={1200} />
        <Toaster richColors position="top-right" theme="dark" />
        <ApiErrorListener />
        {children}
        <SupportChat />
      </body>
    </html>
  );
}
