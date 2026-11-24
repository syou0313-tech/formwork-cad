/**
 * 次の一手ガイド（U1・操作簡素化プラン 2026-08-10）
 *
 * 「今どこまで進んでいて、次に何をすべきか」を **1つだけ** 大きく表示する。
 * 判定はサーバ（readiness の derive_next_action）が持ち、ここは表示と遷移だけ。
 * 既存の ReadinessChips（ヘッダーのチップ列）とは併存＝熟練者の直接操作を奪わない。
 *
 * 1画面固定原則との両立（視覚検証 2026-08-10 指摘#1）:
 * 折りたたみ可能にし、選択を localStorage に記憶する。畳んでも「次の一手」の
 * ラベル1行は常に見える（見出しごと消すと「次に何をすべきか」が消えてしまう）。
 * ※実案件でサイドバー下部が見切れる主因は GRID LINES の行数＝U3（2層化）で扱う
 *
 * target の扱い:
 *   import_wizard = 図面一括取込ウィザードを開く（保管・符号表・伏図を内包）
 *   calculate     = 積算を実行（Sidebar の既存ハンドラをそのまま呼ぶ）
 *   warnings      = その場で警告一覧を展開（遷移なし＝1画面内で完結）
 *   review        = 読取確認を開く（数量に入っていない部材を直す。その階から）
 *   member        = 部材を選ぶ（読取確認では直せない部材をプロパティ欄で直す）
 *   export        = 出力できる状態（内訳書の表を開く）
 *   continue_import = AI の費用の上限で止めた取込を、止めた頁から続ける（管理者だけ）
 *   wait          = 読み取りなどが動いている（情報のみ・ボタンにしない）
 */
'use client';

import React, { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useProjectStore } from '@/store/useProjectStore';
import { resolveCalculationSettings, settingsDifferentFromDefault, choiceText } from '@/features/calculation-settings/calculationSettings';
import { useReadiness } from './ReadinessChips';
import { ContinueStoppedImport } from './ContinueStoppedImport';
import { ReadinessItemDetails } from './ReadinessItemDetails';

const COLLAPSE_KEY = 'formwork.nextActionGuide.collapsed';

interface NextActionGuideProps {
    /** 積算実行（Sidebar の handleCalculate をそのまま渡す） */
    onRunCalculation: () => void;
    /** 図面一括取込ウィザードを開く（図面の id があれば、その図面の続きから） */
    onOpenImportWizard: (drawingId?: string | null) => void;
    /** 積算実行中（実行中はボタンを無効化） */
    isCalculating: boolean;
    /** 値が変わるたびに readiness を再取得する（積算完了後の更新用） */
    refreshKey?: number;
}

export const NextActionGuide: React.FC<NextActionGuideProps> = ({
    onRunCalculation,
    onOpenImportWizard,
    isCalculating,
    refreshKey = 0,
}) => {
    const currentProject = useProjectStore(s => s.currentProject);
    const openBreakdown = useProjectStore(s => s.openBreakdown);
    const setCurrentFloor = useProjectStore(s => s.setCurrentFloor);
    const setSelection = useProjectStore(s => s.setSelection);
    const setCalculationSettingsOpen = useProjectStore(s => s.setCalculationSettingsOpen);
    const { items, nextAction, refresh } = useReadiness(currentProject?.id ?? null);
    const [showWarnings, setShowWarnings] = useState(false);
    // SSR とハイドレーションを分けるため、初期値は展開・マウント後に記憶を読む
    const [collapsed, setCollapsed] = useState(false);
    useEffect(() => {
        try { setCollapsed(localStorage.getItem(COLLAPSE_KEY) === '1'); } catch { /* 記憶なしは展開 */ }
    }, []);
    const toggleCollapsed = () => {
        setCollapsed(prev => {
            try { localStorage.setItem(COLLAPSE_KEY, prev ? '0' : '1'); } catch { /* 保存失敗は無視 */ }
            return !prev;
        });
    };

    // 積算完了などの合図（refreshKey の変化）で再取得。
    // 初回は useReadiness 側の useEffect が取得するため、変化した時だけ呼ぶ
    const prevKey = useRef(refreshKey);
    useEffect(() => {
        if (prevKey.current !== refreshKey) refresh();
        prevKey.current = refreshKey;
    }, [refreshKey, refresh]);

    // 部材 0 件の案内（EmptyProjectGuide）へ同じ結果を渡す（積算準備を取り直さない）
    const setNextStep = useProjectStore(s => s.setNextStep);
    const projectId = currentProject?.id ?? null;
    useEffect(() => {
        if (!projectId || !nextAction) return;
        setNextStep({
            projectId, action: nextAction,
            noMembers: items.some(i => i.key === 'members' && i.level === 'error'),
        });
    }, [projectId, nextAction, items, setNextStep]);

    if (!nextAction) return null;

    const isReady = nextAction.target === 'export';
    const isWaiting = nextAction.target === 'wait';
    // 頁の判定だけ済んだ別の図面（部材がある案件）。次の一手は押しのけず、続きの目印だけ出す
    const pending = items.find(i => i.key === 'drawing_stored')?.pending_import ?? null;
    const showPending = pending && !nextAction.drawing_id
        && pending.plan_pages + pending.schedule_pages + pending.column_key_pages > 0;
    // AI の費用の上限で止めた頁（部材がある案件）。同じく押しのけず、続ける所だけ出す
    const stopped = items.find(i => i.key === 'drawing_stored')?.cost_stop ?? null;
    const warnings = items.filter(i => i.level === 'warning');
    // 積算の設定で既定（基準どおり）と違う扱いを選んでいる時は、ここでも名指しする
    // （数量が基準の既定と違う数え方で出ていることを、設定の画面を開かなくても分かるように）
    const settingsItem = items.find(i => i.key === 'calculation_settings');
    const settingsState = settingsItem
        ? resolveCalculationSettings(settingsItem.settings, currentProject?.settings as Record<string, unknown> | undefined)
        : null;
    const differentSettings = settingsState ? settingsDifferentFromDefault(settingsState) : [];
    const openSettings = () => setCalculationSettingsOpen(true);

    const handleClick = () => {
        if (nextAction.target === 'import_wizard') onOpenImportWizard(nextAction.drawing_id ?? null);
        else if (nextAction.target === 'calculate') onRunCalculation();
        else if (nextAction.target === 'warnings') setShowWarnings(prev => !prev);
        else if (nextAction.target === 'export') openBreakdown();
        else if (nextAction.target === 'member') {
            if (nextAction.floor_id) setCurrentFloor(nextAction.floor_id);
            if (nextAction.member_id) setSelection([nextAction.member_id]);
        }
    };

    // 畳んだ状態: ラベル1行だけ（クリックで展開。誤って実行しないよう展開専用）
    if (collapsed) {
        return (
            <button
                data-testid="next-action-guide"
                onClick={toggleCollapsed}
                aria-expanded={false}
                aria-label={`次にすること: ${nextAction.label_ja}（クリックで展開）`}
                className={`w-full px-3 py-1.5 border-b border-border text-left text-xs
                    flex items-center gap-1.5 transition-colors hover:bg-accent
                    ${isReady ? 'bg-emerald-950/40 text-emerald-300' : 'bg-blue-950/40 text-gray-200'}`}
            >
                <span aria-hidden="true">🧭</span>
                <span className="truncate flex-1">{nextAction.label_ja}</span>
                <span aria-hidden="true" className="text-gray-500">▸</span>
            </button>
        );
    }

    return (
        <div
            data-testid="next-action-guide"
            className={`px-3 py-2 border-b border-border ${isReady ? 'bg-emerald-950/40' : 'bg-blue-950/40'}`}
        >
            <div className="text-[10px] text-gray-400 mb-1 flex items-center gap-1">
                <span aria-hidden="true">🧭</span> 次にすること
                <button
                    type="button"
                    onClick={openSettings}
                    title="構造の種類・同じ種類の部材が交わる所・基礎梁と柱の取り合い・別の階の部材との重なり"
                    className="ml-auto px-1 text-gray-400 hover:text-gray-200 underline decoration-dotted transition-colors"
                >積算の設定</button>
                <button
                    onClick={toggleCollapsed}
                    aria-expanded={true}
                    aria-label="ガイドを畳む"
                    title="ガイドを1行に畳む（畳んでも次の一手は見えます）"
                    className="px-1 text-gray-500 hover:text-gray-300 transition-colors"
                >▾</button>
            </div>
            {differentSettings.length > 0 && settingsState && (
                <button
                    type="button"
                    onClick={openSettings}
                    data-testid="next-action-settings-differ"
                    className="mb-1.5 w-full text-left text-[11px] leading-snug text-amber-200 hover:text-amber-100"
                >
                    既定と違う積算の設定：{differentSettings
                        .map(d => `${d.title}（${choiceText(d, settingsState[d.key].value, 'short')}）`).join('・')}
                </button>
            )}
            {isWaiting ? (
                // 処理中は「情報」であって操作ではない
                <div className="text-sm font-semibold text-blue-200">
                    {nextAction.label_ja}
                    {nextAction.hint_ja && (
                        <div className="mt-1 text-xs font-normal text-gray-300 leading-snug">{nextAction.hint_ja}</div>
                    )}
                </div>
            ) : nextAction.target === 'continue_import' && projectId && nextAction.task_id ? (
                <>
                    <ContinueStoppedImport projectId={projectId} taskId={nextAction.task_id} label={nextAction.label_ja}
                        drawingId={nextAction.drawing_id} primary testId="next-action-primary" />
                    {nextAction.hint_ja && <div className="mt-1 text-xs text-gray-300 leading-snug">{nextAction.hint_ja}</div>}
                </>
            ) : nextAction.target === 'review' && projectId ? (
                <>
                    <Link href={`/projects/${projectId}/review${nextAction.floor_id ? `?floor=${nextAction.floor_id}` : ''}`} data-testid="next-action-primary"
                        className="w-full py-2 px-3 rounded text-sm font-bold text-white text-left flex items-center justify-between gap-2 bg-amber-700 hover:bg-amber-600">
                        <span>{nextAction.label_ja}</span><span aria-hidden="true">▶</span>
                    </Link>
                    {nextAction.hint_ja && <div className="mt-1 text-xs text-gray-300 leading-snug">{nextAction.hint_ja}</div>}
                </>
            ) : (
                <>
                    <button
                        data-testid="next-action-primary"
                        onClick={handleClick}
                        disabled={isCalculating && nextAction.target === 'calculate'}
                        aria-label={nextAction.label_ja}
                        className={`w-full py-2 px-3 rounded text-sm font-bold text-white text-left
                            flex items-center justify-between gap-2 transition-colors shadow-lg
                            ${nextAction.target === 'calculate'
                                ? 'bg-amber-600 hover:bg-amber-500 shadow-amber-900/20'
                                : nextAction.target === 'warnings' || nextAction.target === 'member'
                                    // 警告の確認は注意喚起＝琥珀（視覚検証 2026-08-10 指摘#2。
                                    // 既存の警告リンク（階高未設定等）と同系色で一貫させる）
                                    ? 'bg-amber-700 hover:bg-amber-600 shadow-amber-900/20'
                                    : isReady ? 'bg-emerald-700 hover:bg-emerald-600 shadow-emerald-900/20'
                                    : 'bg-blue-600 hover:bg-blue-500 shadow-blue-900/20'}
                            ${isCalculating && nextAction.target === 'calculate'
                                ? 'opacity-50 cursor-not-allowed' : ''}`}
                    >
                        <span>{nextAction.label_ja}</span>
                        <span aria-hidden="true">{nextAction.target === 'warnings' ? (showWarnings ? '▲' : '▼') : '▶'}</span>
                    </button>
                    {nextAction.hint_ja && (
                        <div className="mt-1 text-xs text-gray-300 leading-snug">{nextAction.hint_ja}</div>
                    )}
                    {nextAction.failed_ja && (
                        <div className="mt-1 text-xs text-amber-300 leading-snug">前の読み取りは失敗しました：{nextAction.failed_ja}</div>
                    )}
                    {/* 警告確認はその場で展開（1画面内で完結・遷移で迷子にしない） */}
                    {nextAction.target === 'warnings' && showWarnings && (
                        <ul className="mt-2 space-y-1.5" data-testid="next-action-warnings">
                            {warnings.map(w => (
                                <li key={w.key} className="text-xs bg-amber-950/40 border border-amber-800/50 rounded p-2">
                                    <div className="text-amber-300 font-medium">{w.label_ja}</div>
                                    {w.hint_ja && (
                                        <div className="mt-0.5 text-gray-300 leading-snug">{w.hint_ja}</div>
                                    )}
                                    {/* 底盤の候補（1 クリックで計上しない）・高さが同じ階の一覧 */}
                                    <ReadinessItemDetails item={w} onOpenSettings={openSettings} />
                                </li>
                            ))}
                        </ul>
                    )}
                </>
            )}
            {/* 積算が済んでいれば、警告が残っていても・直す部材が残っていても内訳書へ進める（止めない） */}
            {(nextAction.target === 'warnings' || nextAction.key === 'fix_members') && (
                <button type="button" data-testid="next-action-breakdown" onClick={openBreakdown}
                    className="mt-2 w-full rounded border border-gray-600 px-3 py-1.5 text-left text-xs text-gray-200 hover:bg-gray-800">
                    このまま内訳書を見る ▶
                </button>
            )}
            {stopped && nextAction.key !== 'continue_import' && !isWaiting && projectId && (
                <div data-testid="cost-stop" className="mt-2 rounded border border-amber-600/60 bg-amber-900/20 p-2 text-xs leading-snug text-amber-200">
                    {stopped.pages.length} 頁（{stopped.pages.map(page => `${page}頁目`).join('・')}）は、AI の費用の上限（{stopped.limit_name} {stopped.limit_usd} 米ドル）で止めました。
                    <ContinueStoppedImport projectId={projectId} taskId={stopped.task_id}
                        label="上限を 1 回分増やして、止めた頁の続きを読み取る" testId="cost-stop-continue" />
                </div>
            )}
            {showPending && (
                <button
                    type="button"
                    data-testid="resume-import"
                    onClick={() => onOpenImportWizard(pending.drawing_id)}
                    className="mt-2 w-full text-left text-xs leading-snug text-blue-200 hover:text-blue-100 underline decoration-dotted"
                >取込の途中の図面があります：{pending.filename}（続きを開く）</button>
            )}
        </div>
    );
};
