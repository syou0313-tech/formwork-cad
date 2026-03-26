'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { healthApi } from '@/services/api';

export default function Home() {
  const [healthStatus, setHealthStatus] = useState<string>('確認中...');

  useEffect(() => {
    healthApi.check()
      .then(() => setHealthStatus('🟢 正常'))
      .catch(() => setHealthStatus('🔴 未接続'));
  }, []);

  return (
    <main className="min-h-screen flex flex-col items-center justify-center p-8">
      <div className="max-w-2xl text-center">
        {/* ロゴ */}
        <h1 className="text-5xl font-bold mb-4 bg-gradient-to-r from-blue-500 to-amber-500 bg-clip-text text-transparent">
          型枠積算CAD
        </h1>

        <p className="text-xl text-gray-400 mb-8">
          AIの目で図面を解析し、型枠積算を簡易化・自動化する
        </p>

        {/* ステータス */}
        <div className="mb-8 p-4 bg-card rounded-lg border border-border">
          <div className="flex items-center justify-center gap-4">
            <span className="text-gray-400">バックエンド:</span>
            <span>{healthStatus}</span>
          </div>
        </div>

        {/* アクション */}
        <div className="flex gap-4 justify-center">
          <Link
            href="/projects"
            className="btn-primary text-lg px-6 py-3"
          >
            プロジェクト一覧へ
          </Link>
        </div>

        {/* 機能一覧 */}
        <div className="mt-12 grid grid-cols-3 gap-6 text-left">
          <div className="p-4 bg-card rounded-lg border border-border">
            <div className="text-2xl mb-2">📐</div>
            <h3 className="font-semibold mb-1">2D/3D表示</h3>
            <p className="text-sm text-gray-400">図面を2Dと3Dで同時に確認</p>
          </div>
          <div className="p-4 bg-card rounded-lg border border-border">
            <div className="text-2xl mb-2">🤖</div>
            <h3 className="font-semibold mb-1">AI積算</h3>
            <p className="text-sm text-gray-400">図面から自動で部材を抽出</p>
          </div>
          <div className="p-4 bg-card rounded-lg border border-border">
            <div className="text-2xl mb-2">📊</div>
            <h3 className="font-semibold mb-1">出力</h3>
            <p className="text-sm text-gray-400">Excel/PDF/CSV/JSONで出力</p>
          </div>
        </div>
      </div>
    </main>
  );
}
