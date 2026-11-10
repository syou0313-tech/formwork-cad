/**
 * 図面一括取込ウィザード（WS-F・2026-07-31 import-trust プラン）
 *
 * 4ステップ: ①図面選択 → ②頁の役割（AI判定を人間が修正） → ③実行確認 → ④進捗
 * - 全画面幅モーダル（max-w-6xl）・横並びレイアウト（縦スタック禁止ルール準拠）
 * - AI判定は初期値であって固定でない（人間の修正が常に勝つ）
 * - 実行後の追跡は importTaskWatcher（パネルを閉じても継続）
 */
'use client';

import { AiStatusNotice } from '@/components/AiStatusNotice';
import { useAiStatus } from '@/hooks/useAiStatus';
import React, { useEffect, useMemo, useReducer, useState } from 'react';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import { apiErrorStatus, batchImportApi, drawingsApi, projectsApi, schedulesApi, spatialCalcApi } from '@/services/api';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import {
    DRAWING_FILE_ACCEPT,
    DRAWING_FORMATS_LABEL,
    drawingFileKind,
    drawingFileValidationError,
    dxfEmptyImportMessage,
    dxfImportUnitWarning,
    dxfHeightMissingMessage,
    DXF_REFRESH_FAILED_MESSAGE,
} from '@/lib/drawing-file-formats';

// 頁判定の待ち方。通常は数十秒で終わる
const CLASSIFY_POLL_INTERVAL_MS = 2000;
const CLASSIFY_MAX_STATUS_FAILURES = 10;
// 頁の判定は 1 頁ずつ進む（100 頁を超える図面では 10 分を超える）。待ち時間そのものに上限は置かず、
// 進み具合が変わらなくなった時だけ手動の選択へ切り替える（取込の進捗カードと同じ「5 分間更新なし」）。
const CLASSIFY_STALL_MS = 5 * 60 * 1000;

type Role = 'FLOOR_PLAN' | 'SCHEDULE' | 'SKIP';

interface PageRow {
    page: number;
    role: Role;
    aiRole: string | null;       // AI 初期判定（修正差分の表示用）
    title: string | null;
    floorLabel: string | null;
    confidence: number | null;
    floorId: string | null;      // FLOOR_PLAN のみ
    // SCHEDULE のみ（段階2-3）: この断面リストが何階の断面か。
    // null = 共通（階を特定しない断面表）。既定を「現在の階」にしない ──
    // 階を特定した断面は他階から引き当てられないため、推測で階を付けると
    // 他階の部材が「断面なし」になって数量の根拠が消える
    scheduleFloorId: string | null;
    // AI が判定できたか。false は「その他と判定した」ではなく「判定できなかった」。
    // レート制限等で落ちた伏図がスキップ既定に紛れると階まるごと数量から消える
    aiOk: boolean;
    aiError: string | null;
}

interface WizardState {
    step: 1 | 2 | 3 | 4;
    drawingId: string | null;
    pages: PageRow[];
    mode: 'replace' | 'append';
}

type Action =
    | { type: 'SET_DRAWING'; drawingId: string | null }
    | { type: 'SET_PAGES'; pages: PageRow[] }
    | { type: 'PATCH_PAGE'; page: number; patch: Partial<PageRow> }
    | { type: 'SET_MODE'; mode: 'replace' | 'append' }
    | { type: 'GO'; step: WizardState['step'] };

function reducer(state: WizardState, action: Action): WizardState {
    switch (action.type) {
        case 'SET_DRAWING':
            return { ...state, drawingId: action.drawingId, pages: [] };
        case 'SET_PAGES':
            return { ...state, pages: action.pages };
        case 'PATCH_PAGE':
            return {
                ...state,
                pages: state.pages.map(p => p.page === action.page ? { ...p, ...action.patch } : p),
            };
        case 'SET_MODE':
            return { ...state, mode: action.mode };
        case 'GO':
            return { ...state, step: action.step };
        default:
            return state;
    }
}

const ROLE_LABEL: Record<string, string> = {
    FLOOR_PLAN: '伏図（部材を拾う）',
    SCHEDULE: '断面リスト（符号表・寸法を読む）',
    SKIP: '対象外',
};

// AI 判定 → ウィザードの3択への丸め
function toRole(aiRole: string | null | undefined): Role {
    if (aiRole === 'FLOOR_PLAN') return 'FLOOR_PLAN';
    if (aiRole === 'SCHEDULE') return 'SCHEDULE';
    return 'SKIP';
}

export const ImportWizard: React.FC<{ onClose: () => void }> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const aiStatus = useAiStatus();
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const importInProgress = !!activeImportTask
        && activeImportTask.projectId === currentProject?.id
        && activeImportTask.status !== 'COMPLETED'
        && activeImportTask.status !== 'FAILED';
    const [state, dispatch] = useReducer(reducer, {
        step: 1, drawingId: null, pages: [], mode: 'replace',
    });
    // 開き直し・通信断の間も、既存の取込を追跡し新しい取込を重ねない。
    const visibleStep = importInProgress ? 4 : state.step;

    // ---- 図面一覧（Step1） ----
    type DrawingRow = { id: string; filename: string; page_count: number; size_bytes: number };
    const [drawings, setDrawings] = useState<DrawingRow[]>([]);
    const [uploading, setUploading] = useState(false);
    const [draggingFile, setDraggingFile] = useState(false);
    const [scheduleTotal, setScheduleTotal] = useState<number | null>(null);
    const selectedDrawing = drawings.find(d => d.id === state.drawingId) ?? null;

    const refresh = async () => {
        if (!currentProject) return;
        try {
            const data = await drawingsApi.list(currentProject.id);
            setDrawings(data.drawings ?? []);
        } catch (e) { notifyApiError(e, { fallback: '保管済み図面の一覧を取得できませんでした' }); }
        try {
            const s = await schedulesApi.list(currentProject.id);
            setScheduleTotal(s.total ?? 0);
        } catch (e) { notifyApiError(e, { fallback: '断面リストの一覧を取得できませんでした' }); }
    };
    useEffect(() => { refresh(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    const handleUpload = async (file: File) => {
        if (importInProgress) return;
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        const validationError = drawingFileValidationError(file);
        if (validationError) {
            toast.error(validationError);
            return;
        }

        if (drawingFileKind(file.name) === 'dxf') {
            if (!currentFloorId) {
                toast.error('DXFの取込先となる階を選択してください');
                return;
            }
            setUploading(true);
            const toastId = toast.loading(`DXFを取り込み中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
            try {
                const res = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
                const count = Number(res.count ?? 0);
                if (count > 0) {
                    const unitWarning = dxfImportUnitWarning(res);
                    if (unitWarning) toast.warning(unitWarning, { duration: 12000 });
                    const heightMissing = dxfHeightMissingMessage(res);
                    if (heightMissing) toast.warning(heightMissing, { duration: 15000 });
                    const refreshed = await fetchProject(
                        currentProject.id,
                        { onlyIfCurrent: true },
                    );
                    if (!refreshed) {
                        toast.warning(DXF_REFRESH_FAILED_MESSAGE, { id: toastId, duration: 12000 });
                        return;
                    }
                    toast.success(`DXFから${count}部材を追加しました`, { id: toastId });
                    onClose();
                } else {
                    toast.error(dxfEmptyImportMessage(res), { id: toastId });
                }
            } catch (e: any) {
                notifyApiError(e, { id: toastId });
            } finally {
                setUploading(false);
            }
            return;
        }

        setUploading(true);
        const toastId = toast.loading(`図面を保管中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
        try {
            const res = await drawingsApi.upload(currentProject.id, file);
            await refresh();
            dispatch({ type: 'SET_DRAWING', drawingId: res.id });
            toast.success(res.message ?? '図面を保管しました', { id: toastId });
        } catch (e: any) {
            notifyApiError(e, { id: toastId });
        } finally {
            setUploading(false);
        }
    };

    // ---- 頁分類（Step2 遷移時） ----
    const [classifying, setClassifying] = useState(false);

    const startClassify = async () => {
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        if (!currentFloorId) {
            toast.error('取込先となる階を選択してください');
            return;
        }
        if (!state.drawingId || !selectedDrawing) {
            toast.error('図面を選択してください');
            return;
        }
        dispatch({ type: 'GO', step: 2 });
        setClassifying(true);
        try {
            const res = await drawingsApi.classifyPages(currentProject.id, state.drawingId);
            // 過去の判定キャッシュがあれば即時表示し、新判定は完了後に上書き
            if (res.cached_page_roles) applyClassification(res.cached_page_roles);
            if (res.task_id) {
                // 分類タスクを軽量ポーリング（1 頁あたり数秒・完了で頁一覧を更新）
                // 手動選択へ落とせば取込は続けられるので、進まなくなった時は待ち続けない
                let lastChangeAt = Date.now();
                let lastSignature = '';
                let statusFailures = 0;
                for (;;) {
                    await new Promise(r => setTimeout(r, CLASSIFY_POLL_INTERVAL_MS));
                    let task;
                    try {
                        task = await spatialCalcApi.getTaskStatus(res.task_id);
                        statusFailures = 0;
                    } catch (e) {
                        statusFailures += 1;
                        if (apiErrorStatus(e) === 404 || statusFailures >= CLASSIFY_MAX_STATUS_FAILURES) {
                            toast.warning('AI判定の状況を確認できないため、全頁を手動で選択してください');
                            applyClassification(null);
                            break;
                        }
                        continue;  // 一時的な通信断は待つ
                    }
                    if (task.status === 'COMPLETED') {
                        applyClassification(task.result?.pages ?? []);
                        break;
                    }
                    if (task.status === 'FAILED') {
                        toast.warning('AI判定に失敗したため、全頁を手動で選択してください');
                        applyClassification(null);
                        break;
                    }
                    const signature = JSON.stringify([
                        task.status, task.result?.progress, task.result?.message, task.result?.ai_note,
                    ]);
                    if (signature !== lastSignature) {
                        lastSignature = signature;
                        lastChangeAt = Date.now();
                    }
                    if (Date.now() - lastChangeAt > CLASSIFY_STALL_MS) {
                        toast.warning('AI判定が5分間進んでいないため、全頁を手動で選択してください');
                        applyClassification(null);
                        break;
                    }
                }
            }
        } catch (e: any) {
            toast.warning(`AI判定を実行できませんでした（${formatApiError(e)}）。全頁を手動で選択してください`);
            applyClassification(null);
        } finally {
            setClassifying(false);
        }
    };

    const applyClassification = (aiPages: any[] | null) => {
        if (!selectedDrawing) return;
        const count = selectedDrawing.page_count;
        const byPage = new Map<number, any>((aiPages ?? []).map(p => [p.page, p]));
        const rows: PageRow[] = Array.from({ length: count }, (_, i) => {
            const p = i + 1;
            const ai = byPage.get(p);
            const prev = state.pages.find(r => r.page === p);
            return {
                page: p,
                // 人間が既に修正済みの行は AI 再判定で上書きしない（人間の修正が常に勝つ）
                role: prev && prev.aiRole !== null ? prev.role : toRole(ai?.role),
                aiRole: ai?.role ?? null,
                title: ai?.title ?? null,
                floorLabel: ai?.floor_label ?? null,
                confidence: ai?.confidence ?? null,
                aiOk: ai ? ai.ok !== false : true,
                aiError: ai?.error ?? null,
                floorId: prev?.floorId ?? currentFloorId ?? null,
                scheduleFloorId: prev?.scheduleFloorId ?? null,
            };
        });
        dispatch({ type: 'SET_PAGES', pages: rows });
    };

    // ---- 実行（Step3 → Step4） ----
    const plan = useMemo(() => ({
        schedules: state.pages.filter(p => p.role === 'SCHEDULE'),
        plans: state.pages.filter(p => p.role === 'FLOOR_PLAN'),
        skips: state.pages.filter(p => p.role === 'SKIP'),
    }), [state.pages]);

    // AIが判定できなかった頁（「その他と判定した頁」とは別物）
    const unclassified = useMemo(
        () => state.pages.filter(p => !p.aiOk), [state.pages]);

    const handleRun = async () => {
        if (importInProgress) return;
        if (!currentProject || !currentFloorId) {
            toast.error('プロジェクトまたは取込先の階が選択されていません');
            return;
        }
        if (!state.drawingId) {
            toast.error('図面を選択してください');
            return;
        }
        const toastId = toast.loading('一括取込を開始しています…');
        try {
            const entries = [...plan.schedules, ...plan.plans].map(p => ({
                page: p.page,
                role: p.role as 'FLOOR_PLAN' | 'SCHEDULE',
                // 符号表頁も階を送る（段階2-3）。実図面の柱リストは同一符号C1が
                // 階ごとに違う断面を持つため、その階の断面として保存する。
                // 未選択（null）は「共通」＝階の断面が無いときのフォールバック
                floor_id: p.role === 'FLOOR_PLAN' ? p.floorId : p.scheduleFloorId,
            }));
            const res = await batchImportApi.start(
                currentProject.id, currentFloorId, state.drawingId, state.mode, entries);
            importTaskWatcher.start({
                taskId: res.task_id, projectId: currentProject.id,
                floorId: currentFloorId, toastId,
            });
            dispatch({ type: 'GO', step: 4 });
        } catch (e: any) {
            notifyApiError(e, { id: toastId });
        }
    };

    if (!currentProject) return null;
    if (typeof document === 'undefined') return null;
    const floors = currentProject.floors ?? [];

    const stepChip = (n: WizardState['step'], label: string) => (
        <div className={`flex items-center gap-1.5 ${visibleStep === n ? 'text-indigo-300 font-bold' : 'text-gray-500'}`}>
            <span className={`inline-flex items-center justify-center w-5 h-5 rounded-full text-xs
                ${visibleStep > n ? 'bg-emerald-600' : visibleStep === n ? 'bg-indigo-600' : 'bg-gray-700'}`}>
                {visibleStep > n ? '✓' : n}
            </span>
            <span className="text-sm">{label}</span>
        </div>
    );

    // Portal 必須: 本コンポーネントは Sidebar（transition-transform 付き aside）内から
    // 開かれるが、transform を持つ祖先の内側では fixed が viewport 基準にならず、
    // モーダルがサイドバー幅（w-64）に閉じ込められる（2026-07-31 視覚検証ループで実検出）
    return createPortal(
        <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-6">
            <div className="w-full max-w-6xl max-h-[92vh] bg-gray-900 border border-gray-700 rounded-lg shadow-2xl text-white flex flex-col">
                {/* ヘッダー: タイトル + ステップバー（横並び） */}
                <div className="flex items-center gap-6 px-5 py-3 border-b border-gray-700 shrink-0">
                    <h2 className="text-lg font-bold shrink-0">📚 図面一括取込</h2>
                    <div className="flex items-center gap-4 flex-1">
                        {stepChip(1, '図面選択')}
                        <div className="h-px w-6 bg-gray-600" />
                        {stepChip(2, '頁の役割')}
                        <div className="h-px w-6 bg-gray-600" />
                        {stepChip(3, '実行確認')}
                        <div className="h-px w-6 bg-gray-600" />
                        {stepChip(4, '進捗')}
                    </div>
                    <button onClick={onClose}
                        title="閉じる（実行中の取込は右下カードで追えます）"
                        className="text-gray-400 hover:text-white text-xl">✕</button>
                </div>

                {/* 本体: 左カラム + メイン領域（スクロールはメイン内のみ） */}
                <div className="flex flex-1 min-h-0">
                    {/* 左カラム */}
                    {visibleStep !== 4 && <div className="w-64 shrink-0 border-r border-gray-700 p-4 space-y-3 overflow-y-auto">
                        <div className="text-xs text-gray-400">保管済み図面</div>
                        {drawings.length === 0 && (
                            <div className="text-xs text-gray-500">まだ保管された図面がありません</div>
                        )}
                        {drawings.map(d => (
                            <button key={d.id}
                                onClick={() => dispatch({ type: 'SET_DRAWING', drawingId: d.id })}
                                className={`w-full text-left px-2 py-1.5 rounded text-xs border
                                    ${state.drawingId === d.id
                                        ? 'border-indigo-500 bg-indigo-900/30 text-indigo-200'
                                        : 'border-gray-700 hover:bg-gray-800 text-gray-300'}`}>
                                📁 {d.filename}
                                <span className="block text-gray-500">
                                    全{d.page_count}頁・{(d.size_bytes / 1024 / 1024).toFixed(1)}MB
                                </span>
                            </button>
                        ))}
                        <div
                            onDragEnter={(e) => { e.preventDefault(); if (!uploading) setDraggingFile(true); }}
                            onDragOver={(e) => { e.preventDefault(); if (!uploading) setDraggingFile(true); }}
                            onDragLeave={(e) => {
                                e.preventDefault();
                                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDraggingFile(false);
                            }}
                            onDrop={(e) => {
                                e.preventDefault();
                                setDraggingFile(false);
                                if (!uploading) {
                                    const dropped = e.dataTransfer.files[0];
                                    if (dropped) void handleUpload(dropped);
                                }
                            }}
                            className={`rounded border border-dashed text-center transition-colors
                                ${draggingFile ? 'border-indigo-400 bg-indigo-900/30' : 'border-gray-500'}`}
                        >
                            <label className={`block w-full px-2 py-2 text-xs cursor-pointer
                                ${uploading ? 'text-gray-500' : 'text-gray-300 hover:bg-gray-800'}`}>
                                {uploading ? '取込中…' : '＋ 選択またはドロップ'}
                                <input
                                    type="file"
                                    accept={DRAWING_FILE_ACCEPT}
                                    className="hidden"
                                    disabled={uploading}
                                    onChange={(e) => {
                                        const selected = e.currentTarget.files?.[0];
                                        e.currentTarget.value = '';
                                        if (selected) void handleUpload(selected);
                                    }}
                                />
                            </label>
                            <div className="px-1 pb-2 text-[10px] leading-tight text-gray-500">
                                {DRAWING_FORMATS_LABEL}<br />
                                DXFは現在の階へ直接取込
                            </div>
                        </div>
                        <div className="pt-2 border-t border-gray-700 text-xs text-gray-400">
                            断面リスト（符号表）の登録:{' '}
                            <span className={scheduleTotal === 0 ? 'text-amber-400 font-bold' : 'text-emerald-400'}>
                                {scheduleTotal ?? '—'} 符号
                            </span>
                            {scheduleTotal === 0 && (
                                <div className="text-amber-400/80 mt-1">
                                    断面リストの頁を「断面リスト（符号表）」に指定すると先に読み取ります
                                </div>
                            )}
                        </div>
                    </div>}

                    {/* メイン領域 */}
                    <div className="flex-1 min-w-0 p-4 overflow-y-auto">
                        {visibleStep === 1 && (
                            <div className="h-full flex flex-col items-center justify-center gap-4 text-center">
                                <AiStatusNotice state={aiStatus} />
                                <div className="text-4xl">🗂️</div>
                                <div className="text-sm text-gray-300">
                                    左の一覧から図面を選ぶか、新しいファイルを選択・ドロップしてください。<br />
                                    <span className="text-gray-500 text-xs">
                                        JWW・PDF・画像は保管後に頁を判定します。DXFは現在選択中の階へ直接取り込みます。
                                        JWWは原本のままAI読取できます。DWGはDXFまたはPDFへ書き出してください。
                                    </span>
                                </div>
                                <button
                                    disabled={!state.drawingId || aiStatus.blocked}
                                    onClick={startClassify}
                                    className="px-4 py-2 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-sm font-bold">
                                    選択した図面の頁を判定する →
                                </button>
                            </div>
                        )}

                        {visibleStep === 2 && (
                            <div className="space-y-3">
                                <div className="flex items-center gap-3 text-sm">
                                    <span className="font-bold text-indigo-300">頁の役割を確認・修正してください</span>
                                    {classifying && (
                                        <span className="text-xs text-gray-400 flex items-center gap-1.5">
                                            <span className="animate-spin h-3 w-3 border-2 border-indigo-400 border-t-transparent rounded-full" />
                                            AIが頁の種類を判定中…（判定は初期値です。いつでも修正できます）
                                        </span>
                                    )}
                                </div>
                                <div className="grid grid-cols-4 xl:grid-cols-5 gap-3">
                                    {state.pages.map(p => (
                                        <div key={p.page}
                                            className={`rounded border p-2 space-y-1.5
                                                ${!p.aiOk ? 'border-red-500' : p.role === 'SKIP' ? 'border-gray-700 opacity-60' : 'border-gray-600'}`}>
                                            {/* eslint-disable-next-line @next/next/no-img-element */}
                                            <img
                                                src={drawingsApi.thumbnailUrl(currentProject.id, state.drawingId!, p.page)}
                                                alt={`${p.page}頁`}
                                                loading="lazy"
                                                className="w-full border border-gray-700 rounded bg-white"
                                            />
                                            <div className="flex items-center justify-between text-[11px] text-gray-400">
                                                <span>p{p.page}</span>
                                                {!p.aiOk ? (
                                                    // 「判定できなかった」を「その他」と同じ顔で出さない。
                                                    // 伏図が1頁落ちると階まるごと数量から消えるため必ず目に入れる
                                                    <span title={p.aiError ?? 'AIが頁の種類を判定できませんでした'}
                                                        className="text-red-400 font-bold">
                                                        ⚠ 判定できず・要選択
                                                    </span>
                                                ) : p.aiRole && (
                                                    <span title={`AI判定: ${p.aiRole}${p.confidence != null ? `（確信度${p.confidence.toFixed(1)}）` : ''}`}
                                                        className={(p.confidence ?? 1) < 0.7 ? 'text-amber-400' : 'text-gray-500'}>
                                                        🤖{p.aiRole === 'FLOOR_PLAN' ? '伏図' : p.aiRole === 'SCHEDULE' ? '符号表' : '他'}
                                                    </span>
                                                )}
                                            </div>
                                            {p.title && (
                                                <div className="text-[11px] text-gray-300 truncate" title={p.title}>{p.title}</div>
                                            )}
                                            <select
                                                value={p.role}
                                                onChange={e => dispatch({
                                                    type: 'PATCH_PAGE', page: p.page,
                                                    patch: { role: e.target.value as Role },
                                                })}
                                                className="w-full px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded">
                                                <option value="FLOOR_PLAN">{ROLE_LABEL.FLOOR_PLAN}</option>
                                                <option value="SCHEDULE">{ROLE_LABEL.SCHEDULE}</option>
                                                <option value="SKIP">{ROLE_LABEL.SKIP}</option>
                                            </select>
                                            {p.role === 'FLOOR_PLAN' && (
                                                <select
                                                    value={p.floorId ?? ''}
                                                    onChange={e => dispatch({
                                                        type: 'PATCH_PAGE', page: p.page,
                                                        patch: { floorId: e.target.value || null },
                                                    })}
                                                    className="w-full px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded">
                                                    {floors.map(f => (
                                                        <option key={f.id} value={f.id}>階: {f.name}</option>
                                                    ))}
                                                </select>
                                            )}
                                            {p.role === 'SCHEDULE' && (
                                                // 断面リストが何階の断面か（柱リストは階ごとに断面が違う）。
                                                // 既定は共通＝全階のフォールバック
                                                <select
                                                    value={p.scheduleFloorId ?? ''}
                                                    title="この断面リストが適用される階（共通＝階の断面が無いときのフォールバック）"
                                                    onChange={e => dispatch({
                                                        type: 'PATCH_PAGE', page: p.page,
                                                        patch: { scheduleFloorId: e.target.value || null },
                                                    })}
                                                    className="w-full px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded">
                                                    <option value="">断面の階: 共通</option>
                                                    {floors.map(f => (
                                                        <option key={f.id} value={f.id}>断面の階: {f.name}</option>
                                                    ))}
                                                </select>
                                            )}
                                        </div>
                                    ))}
                                </div>
                                <div className="flex justify-between pt-2">
                                    <button onClick={() => dispatch({ type: 'GO', step: 1 })}
                                        className="px-3 py-1.5 rounded border border-gray-600 text-sm text-gray-300 hover:bg-gray-800">← 戻る</button>
                                    <button
                                        disabled={classifying && state.pages.length === 0}
                                        onClick={() => dispatch({ type: 'GO', step: 3 })}
                                        className="px-4 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-sm font-bold">
                                        実行内容の確認 →
                                    </button>
                                </div>
                            </div>
                        )}

                        {visibleStep === 3 && (
                            <div className="space-y-4 max-w-3xl">
                                <div className="text-sm font-bold text-indigo-300">この内容で実行します</div>

                                {/* AIが判定できなかった頁は、対象外へ黙って流さず必ず名指しで見せる。
                                    伏図が1頁落ちるとその階の数量がまるごとゼロになる */}
                                {unclassified.length > 0 && (
                                    <div className="rounded border border-red-500 bg-red-900/20 p-3 text-sm">
                                        <div className="font-bold text-red-300">
                                            ⚠ AIが種類を判定できなかった頁が {unclassified.length} 件あります
                                            （p{unclassified.map(p => p.page).join(', p')}）
                                        </div>
                                        <div className="text-xs text-gray-300 mt-1">
                                            この頁が伏図だった場合、その階の数量はゼロのままになります。
                                            前の手順に戻って種類を選ぶか、対象外でよいか確認してください。
                                        </div>
                                        {unclassified[0].aiError && (
                                            <div className="text-xs text-gray-400 mt-1">理由: {unclassified[0].aiError}</div>
                                        )}
                                    </div>
                                )}
                                <div className="grid grid-cols-3 gap-3 text-sm">
                                    <div className="rounded border border-amber-600/50 bg-amber-900/10 p-3">
                                        <div className="font-bold text-amber-300 mb-1">① 断面リスト（符号表）を先に読取</div>
                                        {plan.schedules.length === 0
                                            ? <div className="text-xs text-gray-500">なし{(scheduleTotal ?? 0) === 0 && '（⚠ 符号表未登録のまま伏図を拾います）'}</div>
                                            : plan.schedules.map(p => (
                                                <div key={p.page} className="text-xs">
                                                    p{p.page} → 断面の階:{' '}
                                                    {floors.find(f => f.id === p.scheduleFloorId)?.name ?? '共通'}
                                                    {p.title ? ` ${p.title}` : ''}
                                                </div>
                                            ))}
                                    </div>
                                    <div className="rounded border border-indigo-600/50 bg-indigo-900/10 p-3">
                                        <div className="font-bold text-indigo-300 mb-1">② 伏図を順に取込</div>
                                        {plan.plans.length === 0
                                            ? <div className="text-xs text-red-400">なし（1頁も取り込みません）</div>
                                            : plan.plans.map(p => (
                                                <div key={p.page} className="text-xs">
                                                    p{p.page} → {floors.find(f => f.id === p.floorId)?.name ?? '?'}
                                                </div>
                                            ))}
                                    </div>
                                    <div className="rounded border border-gray-700 p-3">
                                        <div className="font-bold text-gray-400 mb-1">対象外</div>
                                        {plan.skips.map(p => <div key={p.page} className="text-xs text-gray-500">p{p.page}</div>)}
                                    </div>
                                </div>

                                <div className="rounded border border-gray-700 p-3 space-y-1.5 text-sm">
                                    <div className="text-xs text-gray-400">既存部材の扱い（各階の最初の伏図頁に適用・2頁目以降は自動で追記）</div>
                                    <label className="flex items-center gap-2 cursor-pointer">
                                        <input type="radio" checked={state.mode === 'replace'}
                                            onChange={() => dispatch({ type: 'SET_MODE', mode: 'replace' })} />
                                        <span>置き換え <span className="text-xs text-gray-500">（未確定部材を置換・確定/ロック済みは保持・直前状態は自動保存）</span></span>
                                    </label>
                                    <label className="flex items-center gap-2 cursor-pointer">
                                        <input type="radio" checked={state.mode === 'append'}
                                            onChange={() => dispatch({ type: 'SET_MODE', mode: 'append' })} />
                                        <span>追記 <span className="text-xs text-gray-500">（既存部材を残したまま追加）</span></span>
                                    </label>
                                </div>

                                <div className="text-xs text-gray-500">
                                    立体計算は全頁の登録後に1回だけ実行されます（頁ごとには走りません）。
                                </div>

                                <div className="flex justify-between">
                                    <button onClick={() => dispatch({ type: 'GO', step: 2 })}
                                        className="px-3 py-1.5 rounded border border-gray-600 text-sm text-gray-300 hover:bg-gray-800">← 戻る</button>
                                    <button
                                        disabled={(plan.plans.length === 0 && plan.schedules.length === 0) || aiStatus.blocked}
                                        onClick={handleRun}
                                        className="px-5 py-2 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-sm font-bold">
                                        🚀 一括取込を実行
                                    </button>
                                </div>
                            </div>
                        )}

                        {visibleStep === 4 && (
                            <div className="max-w-3xl space-y-3">
                                {activeImportTask
                                    ? <ImportProgressCard />
                                    : <div className="text-sm text-gray-400">取込は完了しました（結果はトーストと部材一覧をご確認ください）。</div>}
                                <div className="text-xs text-gray-500">
                                    このウィザードを閉じても取込は続き、進捗は画面右下に表示されます。
                                </div>
                                <div className="flex justify-end">
                                    <button onClick={onClose}
                                        className="px-4 py-1.5 rounded border border-gray-600 text-sm text-gray-300 hover:bg-gray-800">閉じる</button>
                                </div>
                            </div>
                        )}
                    </div>
                </div>
            </div>
        </div>,
        document.body,
    );
};
