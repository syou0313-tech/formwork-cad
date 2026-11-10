'use client';
import { useState } from 'react';
import { IndependentReviewPreview } from './IndependentReviewPreview';
import { makeSyntheticReviewFixture, syntheticIdentity } from './independentReviewFixture';
import type { ReviewLoadPhase } from './independentReviewTypes';

export function IndependentReviewDemo() {
    const [scenario, setScenario] = useState('issues');
    const [revision, setRevision] = useState(1);
    const [loadedRevision, setLoadedRevision] = useState(1);
    const envelope = makeSyntheticReviewFixture(scenario === 'matched');
    if (scenario === 'unavailable') envelope.preview = null;
    if (scenario === 'stale') { envelope.status = 'stale'; envelope.preview = null; }
    const phase: ReviewLoadPhase = scenario === 'loading' ? 'loading' : scenario === 'error' ? 'error' : 'loaded';
    return <main className="min-h-screen bg-zinc-950">
        <div className="border-b border-zinc-800 bg-zinc-900 px-6 py-3">
            <div className="mx-auto flex max-w-[1552px] flex-wrap items-center gap-3">
                <strong className="text-sm text-sky-200">開発用・合成デモ</strong>
                <label className="text-sm text-zinc-300">表示ケース <select aria-label="表示ケース" value={scenario} onChange={event => setScenario(event.target.value)} className="ml-2 rounded border border-zinc-600 bg-zinc-950 p-2">
                    <option value="issues">不足・重複・寸法矛盾・向き不明</option>
                    <option value="matched">一致しても未承認</option>
                    <option value="unavailable">結果なし</option><option value="stale">原図失効</option>
                    <option value="paused">工程停止</option><option value="loading">再取得中</option><option value="error">取得失敗</option>
                </select></label>
                <button type="button" onClick={() => setRevision(value => value + 1)} className="rounded border border-zinc-600 px-3 py-2 text-xs text-zinc-200">入力変更を模擬</button>
                <button type="button" onClick={() => setLoadedRevision(revision)} className="rounded border border-sky-800 px-3 py-2 text-xs text-sky-200">合成結果を再表示</button>
                <span className="text-xs text-zinc-400">操作はこの画面だけ。通信・保存は行いません。</span>
            </div>
        </div>
        <IndependentReviewPreview envelope={envelope} phase={phase} syntheticOnly
            currentIdentity={{ ...syntheticIdentity, viewRevision: 'synthetic-input-' + revision, paused: scenario === 'paused' }}
            loadedIdentity={{ ...syntheticIdentity, viewRevision: 'synthetic-input-' + loadedRevision }} />
    </main>;
}
