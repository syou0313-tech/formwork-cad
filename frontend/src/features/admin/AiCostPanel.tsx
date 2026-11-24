/**
 * AI の費用と上限（管理画面・2026-11-25・W2-b）
 *
 * 今日・今月に使った額（使用量 × 定価の計算値）と、4 段の上限。空欄に戻して保存すると既定へ戻る。
 */
'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { adminApi, apiErrorMessage, type AiCostLimitKey, type AiCostSummary } from '@/services/api';

const FIELDS: Array<{ key: AiCostLimitKey; label: string; note: string }> = [
    { key: 'request', label: '1 回の要求', note: '伏図 1 枚で 1〜6 回' },
    { key: 'page', label: '1 頁', note: '伏図 1 頁 2〜5' },
    { key: 'import', label: '1 回の取込', note: '構造図 14 頁で 22 ほど' },
    { key: 'org_day', label: '1 日（会社全体）', note: '日本時間の 0 時に戻る' },
];
const money = (value: number) => value.toLocaleString('ja-JP', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const AiCostPanel: React.FC = () => {
    const [summary, setSummary] = useState<AiCostSummary | null>(null);
    const [values, setValues] = useState<Record<AiCostLimitKey, string>>({ request: '', page: '', import: '', org_day: '' });
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

    const apply = useCallback((data: AiCostSummary, fill = true) => {
        setSummary(data);
        if (!fill) return;
        const text = (key: AiCostLimitKey) => data.overrides[key] === undefined ? '' : String(data.overrides[key]);
        setValues({ request: text('request'), page: text('page'), import: text('import'), org_day: text('org_day') });
    }, []);
    useEffect(() => {
        let live = true;
        adminApi.getAiCost().then(data => { if (live) apply(data); })
            .catch(e => { if (live) setMessage({ ok: false, text: apiErrorMessage(e, 'AI の費用を読み込めませんでした') }); });
        return () => { live = false; };
    }, [apply]);

    const run = async (action: () => Promise<AiCostSummary>, done: string, fill: boolean) => {
        setBusy(true);
        setMessage(null);
        try {
            apply(await action(), fill);
            setMessage({ ok: true, text: done });
        } catch (e) {
            setMessage({ ok: false, text: apiErrorMessage(e, '保存できませんでした') });
        } finally {
            setBusy(false);
        }
    };

    return (
        <section aria-label="AI の費用と上限" className="lg:col-span-3 space-y-4 rounded-lg bg-gray-800 p-6">
            <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2">
                <h3 className="text-lg font-bold text-amber-400">AI の費用と上限</h3>
                {summary && (
                    <>
                        <span className="text-sm">今日 <b className="tabular-nums">{money(summary.today_usd)}</b> / {money(summary.today_limit_usd)} 米ドル
                            {summary.today_extension_usd > 0 && `（今日だけ ${money(summary.today_extension_usd)} 増やしています）`}</span>
                        <span className="text-sm">今月 <b className="tabular-nums">{money(summary.month_usd)}</b> 米ドル（{summary.month_requests} 回）</span>
                    </>
                )}
            </div>
            <p className="text-sm text-gray-300">
                上限に達する読み取りは AI へ送らず、その頁を止めます。止めた頁は、案件の画面から管理者が続けられます。
                額は使用量と定価から計算した値で、請求書の額ではありません
                {summary && summary.month_unconfirmed_requests > 0
                    && `（今月のうち ${summary.month_unconfirmed_requests} 回は使用量が届かず、最大の額で数えています）`}。
            </p>
            {summary && !summary.enforced && (
                <p role="status" className="text-sm text-amber-300">今の AI の提供元では、上限と費用の記録は働きません。</p>
            )}
            {summary?.overrides_unreadable && (
                <p role="alert" className="text-sm text-red-300">保存した上限を読めないため、既定の上限で数えています。もう一度保存してください。</p>
            )}
            <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
                {FIELDS.map(field => (
                    <label key={field.key} className="block text-sm">
                        <span className="block font-medium">{field.label}</span>
                        <span className="block text-xs text-gray-400">既定 {summary ? summary.defaults[field.key] : '—'}・{field.note}</span>
                        <span className="mt-1 flex items-center gap-2">
                            <input inputMode="decimal" aria-label={`${field.label}の上限（米ドル）`} value={values[field.key]}
                                onChange={e => setValues(v => ({ ...v, [field.key]: e.target.value }))}
                                placeholder={summary ? String(summary.defaults[field.key]) : ''}
                                className="w-full rounded border border-gray-600 bg-gray-700 px-3 py-2 text-right tabular-nums" />
                            <span className="whitespace-nowrap text-gray-400">米ドル</span>
                        </span>
                    </label>
                ))}
            </div>
            <div className="flex flex-wrap items-center gap-3">
                <button type="button" disabled={busy || !summary}
                    onClick={() => run(() => adminApi.saveAiCostLimits(values), '上限を保存しました', true)}
                    className="rounded bg-amber-600 px-6 py-2 font-medium hover:bg-amber-700 disabled:bg-gray-600">上限を保存</button>
                <button type="button" disabled={busy || !summary}
                    onClick={() => run(() => adminApi.extendAiCostToday(), '今日の上限を増やしました（明日は元に戻ります）', false)}
                    className="rounded border border-gray-500 px-4 py-2 text-sm hover:bg-gray-700 disabled:opacity-50">
                    今日の上限を 1 日分増やす{summary ? `（+${money(summary.limits.org_day)} 米ドル）` : ''}
                </button>
                {message && (
                    <span role="status" className={`text-sm ${message.ok ? 'text-green-300' : 'text-red-300'}`}>{message.text}</span>
                )}
            </div>
        </section>
    );
};
