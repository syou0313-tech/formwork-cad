import type { Metadata } from "next";
import { Inter } from "next/font/google";
import { SplashScreen } from "@/components/SplashScreen";
import { Toaster } from "sonner";
import "./globals.css";

const inter = Inter({ subsets: ["latin"] });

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
      <body className={inter.className} suppressHydrationWarning>
        <SplashScreen minDisplayTime={2500} />
        <Toaster richColors position="top-right" theme="dark" />
        {children}
      </body>
    </html>
  );
}
