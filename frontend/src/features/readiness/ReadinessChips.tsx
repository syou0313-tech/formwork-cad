/**
 * 積算準備チェックリスト（WS-F・2026-07-31）
 *
 * ヘッダー常設のチップ列＋クリックで詳細ポップオーバー。
 * 「足りない物を人間に促す」の常時可視部分。error=赤 / warning=琥珀のみチップ表示し、
 * 問題ゼロ時は「準備OK」1チップに集約（ヘッダーを汚さない）。
 */
'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { readinessApi, ReadinessItem, NextAction } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { ReadinessItemDetails } from './ReadinessItemDetails';

export function useReadiness(projectId: string | null) {
    const [items, setItems] = useState<ReadinessItem[]>([]);
    // 次の一手（U1・2026-08-10）。判定はサーバが持ち、フロントは表示だけ
    const [loaded, setLoaded] = useState<{ projectId: string; nextAction: NextAction | null } | null>(null);
    // 別の案件の答え（案件を移った直後・遅れて届いた応答）を、この案件の次の一手として出さない
    const nextAction = loaded?.projectId === projectId ? loaded.nextAction : null;
    const [summary, setSummary] = useState<{ errors: number; warnings: number; can_calculate: boolean } | null>(null);
    const refresh = useCallback(async () => {
        if (!projectId) return;
        try {
            const data = await readinessApi.get(projectId);
            setItems(data.items);
            setLoaded({ projectId, nextAction: data.next_action ?? null });
            setSummary(data.summary);
        } catch { /* 取得失敗時は表示を変えない（チップは古いまま＝嘘の「OK」を新規に出さない） */ }
    }, [projectId]);

    // 取得タイミング: ロード時・取込タスク完了時（activeImportTask が null に戻った時）・
    // 積算の設定の保存や底盤の指定の後（ストアの readinessRevision が変わった時）
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const prevTask = useRef(activeImportTask);
    useEffect(() => { refresh(); }, [refresh]);
    useEffect(() => {
        if (prevTask.current && !activeImportTask) refresh();
        prevTask.current = activeImportTask;
    }, [activeImportTask, refresh]);
    const revision = useProjectStore(s => s.readinessRevision);
    const prevRevision = useRef(revision);
    useEffect(() => {
        if (prevRevision.current === revision) return;
        prevRevision.current = revision;
        void refresh();
    }, [revision, refresh]);

    return { items, nextAction, summary, refresh };
}

export const ReadinessChips: React.FC = () => {
    const currentProject = useProjectStore(s => s.currentProject);
    const { items, summary, refresh } = useReadiness(currentProject?.id ?? null);
    const [open, setOpen] = useState(false);
    const rootRef = useRef<HTMLDivElement | null>(null);

    // 外側クリック / Escape で閉じる（閉じ手段がないと z-50 のポップオーバーが
    // 下のウィザード操作をブロックし続ける＝2026-07-31 視覚検証ループで実検出）
    useEffect(() => {
        if (!open) return;
        const onDown = (e: MouseEvent) => {
            if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
        };
        const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
        };
    }, [open]);

    if (!currentProject || !summary) return null;
    // info（既定で進んでいる項目）は知らせるだけで、準備の問題に数えない
    const problems = items.filter(i => i.level !== 'ok' && i.level !== 'info');

    return (
        <div className="relative" ref={rootRef}>
            <button
                onClick={() => { setOpen(v => !v); if (!open) refresh(); }}
                title="積算準備の状態（クリックで詳細）"
                // shrink-0 + nowrap 必須: 混雑したヘッダー flex 内で縮められると
                // ラベルが縦1文字折返しになる（2026-07-31 視覚検証ループで実検出）。
                // モバイルはアイコン+件数のみに縮退
                className="shrink-0 whitespace-nowrap flex items-center gap-1.5 px-2 py-1 rounded border border-border text-xs hover:bg-accent transition-colors">
                {problems.length === 0 ? (
                    <span className="text-emerald-500">✓<span className="hidden sm:inline"> 準備OK</span></span>
                ) : (
                    <>
                        {summary.errors > 0 && (
                            <span className="text-red-400 font-bold">⛔ {summary.errors}</span>
                        )}
                        {summary.warnings > 0 && (
                            <span className="text-amber-400 font-bold">⚠ {summary.warnings}</span>
                        )}
                        <span className="text-muted-foreground hidden sm:inline">積算準備</span>
                    </>
                )}
            </button>

            {open && (
                // 底盤の候補などの一覧が入ると縦に伸びる。画面の高さを超えた分は中で送る
                <div className="absolute right-0 top-full mt-1 w-96 max-h-[75vh] overflow-y-auto z-50 bg-gray-900 border border-gray-700 rounded-lg shadow-2xl p-3 space-y-2 text-white">
                    <div className="flex items-center justify-between">
                        <span className="text-sm font-bold">積算準備チェック</span>
                        <button onClick={() => setOpen(false)} aria-label="積算準備チェックを閉じる" className="text-gray-400 hover:text-white">✕</button>
                    </div>
                    {items.map(i => (
                        <div key={i.key} data-readiness-key={i.key} className={`rounded border p-2 text-xs
                            ${i.level === 'error' ? 'border-red-700 bg-red-900/20'
                            : i.level === 'warning' ? 'border-amber-700 bg-amber-900/10'
                            : 'border-gray-700'}`}>
                            <div className="flex items-center gap-1.5">
                                <span>{i.level === 'error' ? '⛔' : i.level === 'warning' ? '⚠' : i.level === 'info' ? 'ℹ' : '✓'}</span>
                                <span className={i.level === 'ok' ? 'text-gray-400' : 'font-bold'}>{i.label_ja}</span>
                            </div>
                            {i.hint_ja && i.level !== 'ok' && (
                                <div className="mt-1 text-gray-400 leading-relaxed">{i.hint_ja}</div>
                            )}
                            {/* 一覧や操作を持つ項目（底盤の候補・高さが同じ階・積算の設定）の中身 */}
                            <ReadinessItemDetails item={i} onOpenSettings={() => setOpen(false)} onClose={() => setOpen(false)} />
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
};

/**
 * 積算実行前ゲート: error は実行不可・warning は確認の上で実行可。
 * 実行ハンドラの先頭で await して true なら続行。
 */
export async function confirmReadinessGate(projectId: string): Promise<boolean> {
    try {
        const data = await readinessApi.get(projectId);
        const errors = data.items.filter(i => i.level === 'error');
        const warnings = data.items.filter(i => i.level === 'warning');
        if (errors.length > 0) {
            const { toast } = await import('sonner');
            toast.error(`積算を実行できません: ${errors[0].label_ja}`, {
                description: errors[0].hint_ja ?? undefined, duration: 10000,
            });
            return false;
        }
        if (warnings.length > 0) {
            // ブロックしない: 内容を列挙して人間に決めさせる
            const list = warnings.map(w => `・${w.label_ja}`).join('\n');
            return window.confirm(
                `確認が必要な項目があります:\n\n${list}\n\nこのまま積算を実行しますか？`);
        }
        return true;
    } catch {
        return true;  // チェック取得の失敗で業務を止めない
    }
}
