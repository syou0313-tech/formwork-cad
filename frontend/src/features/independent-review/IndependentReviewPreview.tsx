'use client';

import { useState } from 'react';
import { displayReviewValue, evidenceKey, findingLabel, reviewDisplay, reviewFieldLabel } from './independentReviewModel';
import type { ReviewEvidence, ReviewLoadPhase, ReviewViewIdentity } from './independentReviewTypes';

export interface IndependentReviewPreviewProps {
    envelope: unknown;
    currentIdentity: ReviewViewIdentity;
    loadedIdentity: ReviewViewIdentity | null;
    phase: ReviewLoadPhase;
    syntheticOnly?: boolean;
}
const badge = 'rounded-full border border-amber-700 bg-amber-950/50 px-2 py-1 text-xs text-amber-200';
const originLabel = (origin: string) => origin === 'candidate' ? '候補側' : '比較観測側';

function EvidencePanel({ evidence, synthetic }: { evidence: ReviewEvidence; synthetic: boolean }) {
    const box = evidence.bbox;
    return <section aria-label="選択した出典" className="min-w-0 space-y-3 rounded-xl border border-sky-800 bg-zinc-950 p-4">
        <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold text-sky-200">{originLabel(evidence.origin)}の出典</h3>
            <span className={badge}>{synthetic ? '合成資料' : '読取の正しさは未確認'}</span>
        </div>
        <p className="break-all text-sm">図面 ID: {evidence.drawing_id}</p>
        <p className="text-sm">頁: {evidence.page} / 根拠 ID: <span className="break-all">{evidence.evidence_id}</span></p>
        <p className="break-all text-xs text-zinc-400">原本 SHA-256: {evidence.source_sha256}</p>
        <p className="break-all text-xs text-zinc-400">観測 ID: {evidence.observation_ids?.length ? evidence.observation_ids.join(', ') : evidence.observation_id ?? '未記録（範囲の根拠）'}</p>
        <div className="rounded-lg border border-dashed border-zinc-700 bg-zinc-900 p-3">
            <p className="mb-2 text-sm font-medium">頁内位置の模式図。原図画像ではありません。</p>
            <svg viewBox="0 0 400 220" role="img" aria-label="出典位置の模式図（原図未接続）" className="max-h-48 w-full rounded bg-zinc-100">
                <rect x="8" y="8" width="384" height="204" fill="#f4f4f5" stroke="#a1a1aa" />
                <path d="M8 76H392M8 144H392M136 8V212M264 8V212" stroke="#d4d4d8" strokeDasharray="4 4" />
                {box && <rect x={8 + box[0] * 384} y={8 + box[1] * 204}
                    width={(box[2] - box[0]) * 384} height={(box[3] - box[1]) * 204}
                    fill="#f59e0b" fillOpacity="0.18" stroke="#b45309" strokeWidth="3" />}
                <text x="200" y="200" textAnchor="middle" fill="#52525b" fontSize="11">SOURCE LOCATION ONLY</text>
            </svg>
            <p className="mt-2 text-xs text-zinc-400">位置: {box ? '[' + box.join(', ') + ']' : '未記録'}。頁内の0〜1の比率です。m単位の寸法ではありません。</p>
        </div>
        <div className="rounded-lg border border-zinc-700 p-3">
            <h4 className="mb-1 text-xs text-zinc-400">記録された原文（正しさは未確認）</h4>
            <p className="whitespace-pre-wrap break-words text-sm">{evidence.text ?? '原文は未記録。位置だけでは寸法の正しさを確認できません。'}</p>
        </div>
        <p className="text-xs leading-5 text-zinc-400">図面画像を開く機能は未接続です。ここでの出典移動は保存済みの記録の表示だけです。原図ファイルの再読・継続監視・数量の採用は行いません。</p>
    </section>;
}

/** Pure read-only view: no store, API, fetch, images, links, confirmation or adoption. */
export function IndependentReviewPreview(props: IndependentReviewPreviewProps) {
    const [selection, setSelection] = useState<{ binding: string; key: string } | null>(null);
    const view = reviewDisplay(props);
    const preview = view.preview, envelope = view.envelope;
    const binding = JSON.stringify([props.currentIdentity?.sessionId, props.currentIdentity?.sessionVersion,
        props.currentIdentity?.viewRevision, props.loadedIdentity?.viewRevision]);
    const selectedEvidence = preview?.evidence.find(row => selection?.binding === binding && evidenceKey(row) === selection.key)
        ?? preview?.evidence[0];
    const evidenceMap = new Map(preview?.evidence.map(row => [evidenceKey(row), row]) ?? []);
    return <section aria-label="独立観測との照合プレビュー" className="mx-auto max-w-[1600px] space-y-4 p-4 text-zinc-100 sm:p-6">
        <header className="flex flex-wrap items-start justify-between gap-3">
            <div>
                <p className="text-xs font-semibold tracking-widest text-sky-300">READ-ONLY REVIEW PREVIEW</p>
                <h1 className="mt-1 text-2xl font-semibold">独立に用意した観測との照合</h1>
                <p className="mt-2 text-sm text-zinc-400">候補と比較観測の差を、項目と出典ごとに確認します。</p>
            </div>
            <span className={badge}>未承認・自動採用なし</span>
        </header>
        <div role="note" className="rounded-xl border border-amber-700 bg-amber-950/30 p-4 text-sm leading-6 text-amber-100">
            原図をAIが独立再読したことは検証していません。一致しても、人の入力確認や数量の承認にはなりません。
            {props.syntheticOnly && <p className="font-semibold">合成デモです。顧客図面・実案件は使わず、API / Celery / 既存の確認画面とは未接続です。</p>}
        </div>
        {!preview || !envelope ? <div role="status" data-review-state={view.state} className="rounded-xl border border-zinc-700 bg-zinc-900 p-8">
            <h2 className="mb-2 text-lg font-semibold">{view.state === 'stale' ? 'この照合結果は失効しています' : '照合結果を表示できません'}</h2>
            <p className="text-sm text-zinc-300">{view.reason}</p>
            <p className="mt-3 text-sm text-zinc-400">過去の項目・出典・数量は表示しません。未確定の値を0で補いません。</p>
        </div> : <>
            <p className="text-sm text-amber-200" role="status">比較観測の来歴: {({
                synthetic_assertions: '合成データ。原図の独立再読ではありません。',
                unverified_original_source_observations: '原図から用意された観測。独立性は未検証です。',
                candidate_replay: '候補の再利用。独立した検査ではありません。',
                absent: '比較観測なし。未比較です。',
            })[envelope.provenance_status]}</p>
            <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-zinc-700 bg-zinc-900 p-4"><p className="text-xs text-zinc-400">照合状態</p><p className="mt-1 text-lg font-semibold text-amber-200">未承認 / {preview.summary.comparison_status === 'matched' ? '観測値一致（正しさ未検証）' : preview.summary.comparison_status === 'issues' ? '差異・不足あり' : '未比較'}</p></div>
                <div className="rounded-xl border border-zinc-700 bg-zinc-900 p-4"><p className="text-xs text-zinc-400">観測件数（確定部材数ではありません）</p><p className="mt-1 text-lg">候補 {preview.summary.candidate_instances} / 比較 {preview.summary.review_instances ?? '不明・未読'}</p></div>
                <div className="rounded-xl border border-zinc-700 bg-zinc-900 p-4"><p className="text-xs text-zinc-400">数量</p><p className="mt-1 text-lg text-amber-200">未確定・合計未表示</p><p className="text-xs text-zinc-400">{preview.quantity_preview ? '数量候補の記録あり。採用・計算結果への反映なし。' : '数量候補なし。不足値は0に置換しません。'}</p></div>
            </div>
            <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.45fr)_minmax(360px,1fr)]">
                <div className="min-w-0 space-y-3">
                    <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">項目別の検査結果</h2><span className="text-sm text-zinc-400">{preview.issues.length}件</span></div>
                    {preview.issues.length === 0 && <p className="rounded-xl border border-amber-700 p-4 text-sm text-amber-200">差異の記録はありません。検査対象の網羅性・独立性・原図との一致は別途確認が必要です。</p>}
                    {preview.issues.map((issue, index) => <article key={index} aria-label={'検査項目 ' + (index + 1)} className="min-w-0 rounded-xl border border-zinc-700 bg-zinc-900 p-4">
                        <div className="flex flex-wrap items-center gap-2"><span className={badge}>{findingLabel(issue.code)}</span><h3 className="break-all font-medium">{issue.entity_id ?? '全体の検査'}{issue.field ? ' / ' + reviewFieldLabel(issue.field) : ''}</h3><span className="text-xs text-amber-300">未解決</span></div>
                        <p className="mt-2 break-all text-xs text-zinc-400">{issue.code}</p>
                        <div className="mt-3 grid gap-2 sm:grid-cols-2">
                            <div className="min-w-0 rounded-lg bg-zinc-950 p-3"><h4 className="mb-1 text-xs text-zinc-400">候補の値</h4><pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all text-xs">{displayReviewValue(issue.candidate_value)}</pre></div>
                            <div className="min-w-0 rounded-lg bg-zinc-950 p-3"><h4 className="mb-1 text-xs text-zinc-400">比較観測の値</h4><pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all text-xs">{displayReviewValue(issue.review_value)}</pre></div>
                        </div>
                        <p className="mt-2 break-all text-xs text-zinc-400">候補観測: {issue.candidate_observation_ids.join(', ') || 'なし'} / 比較観測: {issue.review_observation_ids.join(', ') || 'なし'}</p>
                        <div className="mt-3 flex flex-wrap gap-2" aria-label="項目の出典">
                            {issue.evidence_refs.length === 0 ? <p className="text-xs text-amber-200">この項目の出典参照はありません。未確認のままです。</p> : issue.evidence_refs.map((ref, refIndex) => {
                                const evidence = evidenceMap.get(evidenceKey(ref));
                                return <button key={refIndex} type="button" disabled={!evidence}
                                    onClick={() => setSelection({ binding, key: evidenceKey(ref) })}
                                    aria-pressed={selectedEvidence ? evidenceKey(selectedEvidence) === evidenceKey(ref) : false}
                                    className="max-w-full break-all rounded-lg border border-sky-800 bg-sky-950/40 px-3 py-2 text-left text-xs text-sky-200 hover:bg-sky-900/40 disabled:border-amber-800 disabled:text-amber-300">
                                    {originLabel(ref.origin)}の出典 {evidence ? 'p.' + evidence.page : '不明'} / {ref.evidence_id}
                                </button>;
                            })}
                        </div>
                    </article>)}
                </div>
                <aside className="min-w-0 space-y-3 lg:sticky lg:top-4">
                    <h2 className="text-lg font-semibold">原図・頁・根拠をたどる</h2>
                    {preview.evidence.length > 0 && <label className="block text-xs text-zinc-400">出典記録を選択
                        <select aria-label="出典記録を選択" className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm text-zinc-100"
                            value={selectedEvidence ? evidenceKey(selectedEvidence) : ''} onChange={event => setSelection({ binding, key: event.target.value })}>
                            {preview.evidence.map(row => <option key={evidenceKey(row)} value={evidenceKey(row)}>{originLabel(row.origin)} / {row.drawing_id} / p.{row.page} / {row.evidence_id}</option>)}
                        </select>
                    </label>}
                    {selectedEvidence ? <EvidencePanel evidence={selectedEvidence} synthetic={envelope.provenance_status === 'synthetic_assertions'} />
                        : <p className="rounded-xl border border-amber-700 p-4 text-sm text-amber-200">参照できる出典がありません。根拠なしで確認済みにはできません。</p>}
                </aside>
            </div>
            <footer className="space-y-2 rounded-xl border border-zinc-700 p-4 text-xs text-zinc-400">
                <p>原図チェック: {envelope.source_check === 'synthetic_fixture_not_source_checked' ? '合成データのみ。実ファイル未検査。' : '検査処理の前後だけ。継続監視ではありません。'}</p>
                <p>取込版 {envelope.session_version} / 入力・原図・停止状態が変わったら結果を失効し、再取得が必要です。</p>
                <details><summary className="cursor-pointer text-sky-300">保留理由と制約の記録</summary><ul className="mt-2 list-inside list-disc space-y-1">{[...envelope.unresolved_reasons, ...envelope.limitations].map((reason, index) => <li key={index} className="break-all">{reason}</li>)}</ul></details>
            </footer>
        </>}
    </section>;
}
