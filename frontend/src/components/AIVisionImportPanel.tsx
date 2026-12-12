
/**
 * AI Vision Import Panel
 * Phase 6: PDF/Image Upload & Pipeline Trigger
 */
'use client';

import { AiStatusNotice } from '@/components/AiStatusNotice';
import { useAiStatus } from '@/hooks/useAiStatus';
import React, { useState, useRef, useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { drawingsApi, projectsApi, schedulesApi } from '@/services/api';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { ScheduleReviewPanel } from '@/components/ScheduleReviewPanel';
import { ScheduleRowEditor, type ScheduleRow } from '@/components/ScheduleRowEditor';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { notifyApiError } from '@/constants/errorMessages';
import { isStoredJww, useJwwRegions } from '@/features/import-wizard/JwwRegionEditor';
import {
    AI_DRAWING_FILE_ACCEPT,
    AI_DRAWING_FORMATS_LABEL,
    DRAWING_FILE_ACCEPT,
    DRAWING_FORMATS_LABEL,
    drawingFileKind,
    drawingFileValidationError,
    dxfEmptyImportMessage,
    dxfImportUnitWarning,
    dxfHeightMissingMessage,
    DXF_REFRESH_FAILED_MESSAGE,
    MAX_DRAWING_FILE_BYTES,
} from '@/lib/drawing-file-formats';

interface AIVisionImportPanelProps {
    onClose: () => void;
}

export const AIVisionImportPanel: React.FC<AIVisionImportPanelProps> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const aiStatus = useAiStatus();
    const [file, setFile] = useState<File | null>(null);
    const [loading, setLoading] = useState(false);
    const [useMock, setUseMock] = useState(false);
    // デモ用の解析は構築時に明示した時だけ出す。backend の ALLOW_MOCK_AI_IMPORT も要る
    const mockImportEnabled = process.env.NEXT_PUBLIC_ENABLE_MOCK_IMPORT === 'true';
    // 取込モード: replace=未確定部材を置き換え（自動スナップショット付き） / append=既存を残して追記
    const [importMode, setImportMode] = useState<'replace' | 'append'>('replace');
    // 複数ページ形式対応: inspect API でページ数を取得し、解析ページを選択する
    const [pageCount, setPageCount] = useState<number | null>(null);
    const [page, setPage] = useState(1);
    const fileInputRef = useRef<HTMLInputElement>(null);
    const scheduleInputRef = useRef<HTMLInputElement>(null);
    const fileSelectionVersion = useRef(0);
    const [draggingFile, setDraggingFile] = useState(false);
    // WS-C: ポーリングは importTaskWatcher（コンポーネント外シングルトン）が担う。
    // パネルを閉じても追跡が続くため、旧 cancelledRef 方式は廃止
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const importInProgress = activeImportTask?.projectId === currentProject?.id
        && !!activeImportTask
        && activeImportTask.status !== 'COMPLETED'
        && activeImportTask.status !== 'FAILED';

    // ① 寸法表（断面リスト）の読み込み状態（2026-07-28 フェーズ1-2）
    const [scheduleFile, setScheduleFile] = useState<File | null>(null);
    const [schedulePage, setSchedulePage] = useState(1);
    const [scheduleBusy, setScheduleBusy] = useState(false);
    const [scheduleTotal, setScheduleTotal] = useState(0);
    // 階別断面（段階2-3）: 同一符号C1でも階ごとに断面が違う（9F=900×900 / 2F=900×1000）。
    // どの階の断面リストを読ませているかを人が指定する。空＝共通（全階のフォールバック）
    const [scheduleFloorScope, setScheduleFloorScope] = useState<string>('');
    const [schedulePreview, setSchedulePreview] = useState<ScheduleRow[]>([]);
    const [editingRow, setEditingRow] = useState<ScheduleRow | null>(null);
    const [deleting, setDeleting] = useState(false);

    // S8: 符号表の貼り付け一括追加
    const [isSchedulePasteOpen, setIsSchedulePasteOpen] = useState(false);
    const [schedulePasteText, setSchedulePasteText] = useState('');
    const [schedulePasteBusy, setSchedulePasteBusy] = useState(false);
    const changingSchedule = scheduleBusy || schedulePasteBusy || deleting || !!editingRow;

    const handleSchedulePaste = async () => {
        if (!currentProject) return;
        const { parseSchedulePaste } = await import('@/utils/bulkPaste');
        const parsed = parseSchedulePaste(schedulePasteText);
        if (parsed.errors.length > 0) {
            toast.error(parsed.errors.slice(0, 4).join('\n')
                + (parsed.errors.length > 4 ? `\nほか ${parsed.errors.length - 4} 件` : ''));
            return;
        }
        if (parsed.rows.length === 0) {
            toast.info('貼り付ける行がありません');
            return;
        }
        setSchedulePasteBusy(true);
        try {
            const scope = scheduleFloorScope.trim();
            const res = await schedulesApi.bulkCreateManual(
                currentProject.id,
                parsed.rows.map(r => scope ? { ...r, floor_scope: scope } : r));
            toast.success(res.message);
            // パネルは閉じない: 階別の断面表を続けて貼るのが通常の使い方
            setSchedulePasteText('');
            await refreshSchedules();
        } catch (e: any) {
            // 全件拒否＝サーバが何行目が重複かを名指しで返す。そのまま見せる
            notifyApiError(e, { fallback: '符号の一括追加に失敗しました' });
        } finally {
            setSchedulePasteBusy(false);
        }
    };

    const refreshSchedules = async () => {
        if (!currentProject) return;
        try {
            const data = await schedulesApi.list(currentProject.id);
            setScheduleTotal(data.total ?? 0);
            // 全件を出す（表示だけ枠内スクロール）。階を間違えて読ませた行は
            // 読み直しても上書きされずに残り、その階の断面として最優先で採用される。
            // 一覧に出ない行は人が消せない＝数量が黙って狂ったまま直せない（段階2-3 是正）
            setSchedulePreview(data.schedules ?? []);
        } catch (e) {
            // 失敗すると一覧が空に見えるので、空なのか取れなかったのかを伝える
            notifyApiError(e, { fallback: '断面リストの一覧を取得できませんでした' });
        }
    };

    // 誤った階へ保存された符号表行の削除（人が消せる出口）
    const handleDeleteSchedule = async (row: { id: string; symbol: string; floor_scope?: string }) => {
        if (!currentProject) return;
        const scope = row.floor_scope ?? '共通';
        if (!window.confirm(`断面リスト（符号表）から「階 ${scope} / ${row.symbol}」を削除します。よろしいですか？`)) return;
        setDeleting(true);
        try {
            await schedulesApi.remove(currentProject.id, row.id);
            toast.success(`削除しました: 階 ${scope} / ${row.symbol}`);
            await refreshSchedules();
        } catch (e: any) {
            notifyApiError(e, { fallback: '符号の削除に失敗しました' });
        } finally {
            setDeleting(false);
        }
    };
    useEffect(() => { refreshSchedules(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    // 保管済み図面（2026-07-28 フェーズ1-3: 大容量PDFの再送回避）
    type DrawingRow = { id: string; filename: string; page_count: number; size_bytes: number; mime?: string };
    const [drawings, setDrawings] = useState<DrawingRow[]>([]);
    const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
    const [storingDrawing, setStoringDrawing] = useState(false);
    const selectedDrawing = drawings.find(d => d.id === selectedDrawingId) ?? null;
    const planRange = useJwwRegions(currentProject?.id, !useMock && (selectedDrawing ? isStoredJww(selectedDrawing) : /\.jww$/i.test(file?.name ?? ''))
        ? selectedDrawingId ?? file : null);
    const scheduleRange = useJwwRegions(currentProject?.id, scheduleFile && /\.jww$/i.test(scheduleFile.name) ? scheduleFile : null);

    // サーバー保存後に画面再取得だけが失敗した場合、同じ入力を残すと利用者が
    // 「失敗した」と誤解して再送し、保存済み部材を二重登録できてしまう。
    // 保存済みであることを警告した上で、再送可能な選択状態だけを破棄する。
    const clearImportSource = () => {
        fileSelectionVersion.current += 1;
        setSelectedDrawingId(null);
        setFile(null);
        setPageCount(null);
        setPage(1);
        if (fileInputRef.current) fileInputRef.current.value = '';
    };

    const refreshDrawings = async () => {
        if (!currentProject) return;
        try {
            const data = await drawingsApi.list(currentProject.id);
            setDrawings(data.drawings ?? []);
        } catch (e) {
            notifyApiError(e, { fallback: '保管済み図面の一覧を取得できませんでした' });
        }
    };
    useEffect(() => { refreshDrawings(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    const handleStoreDrawing = async () => {
        if (planRange.selection || planRange.editing || storingDrawing || loading) return;
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        if (!file) {
            toast.error('保管する図面を選択してください');
            return;
        }
        if (drawingFileKind(file.name) !== 'ai') {
            toast.error('DXFは保管せず、現在の階へ直接取り込みます');
            return;
        }
        setStoringDrawing(true);
        const toastId = toast.loading(`図面を保管中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
        try {
            const res = await drawingsApi.upload(currentProject.id, file);
            await refreshDrawings();
            setSelectedDrawingId(res.id);
            setFile(null);
            setPageCount(null);
            setPage(1);
            if (fileInputRef.current) fileInputRef.current.value = '';
            toast.success(res.message, { id: toastId });
        } catch (e: any) {
            notifyApiError(e, { fallback: '図面の保管に失敗しました', id: toastId });
        } finally {
            setStoringDrawing(false);
        }
    };

    const handleImportSchedule = async () => {
        if (scheduleRange.editing || changingSchedule) return;
        if (!currentProject) {
            toast.error('プロジェクトが選択されていません');
            return;
        }
        if (!scheduleFile) {
            toast.error('読み取る寸法表ファイルを選択してください');
            return;
        }
        setScheduleBusy(true);
        const toastId = toast.loading('寸法表を読み取り中…（数十秒かかります）');
        try {
            const res = await schedulesApi.importSchedule(
                currentProject.id, scheduleFile, schedulePage, scheduleFloorScope || null,
                ...(scheduleRange.selection ? [scheduleRange.selection] : []));
            setScheduleTotal(res.total ?? 0);
            setSchedulePreview(res.schedules ?? []);
            const skipped = res.skipped_manual > 0 ? `（手修正済み ${res.skipped_manual} 件は保護）` : '';
            toast.success(
                `寸法表を読み取りました: ${res.saved} 件 / 階 ${res.floor_scope ?? '共通'}${skipped}`,
                { id: toastId });
            for (const warning of res.warnings ?? []) {
                if (warning.message) toast.warning(warning.message);
            }
            for (const collision of res.case_collisions ?? []) {
                toast.warning(`${collision.floor_scope} の「${collision.kept}」と「${collision.skipped}」は大文字・小文字だけが違うため、前者のみ保存しました。断面を確認してください。`);
            }
            setScheduleFile(null);
        } catch (e: any) {
            notifyApiError(e, { id: toastId });
        } finally {
            setScheduleBusy(false);
            if (scheduleInputRef.current) scheduleInputRef.current.value = '';
        }
    };

    const handleScheduleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const selected = e.currentTarget.files?.[0];
        if (!selected) return;
        const validationError = drawingFileValidationError(selected, { allowDxf: false });
        if (validationError) {
            setScheduleFile(null);
            e.currentTarget.value = '';
            toast.error(validationError);
            return;
        }
        setScheduleFile(selected);
    };

    const selectLocalFile = async (selected: File) => {
        const version = ++fileSelectionVersion.current;
        // ローカルファイルと保管済み図面は必ず排他にする。両方残るとAPIは
        // drawing_idを優先し、画面に見えている新しいファイルではなく古い図面を解析してしまう。
        setSelectedDrawingId(null);
        setFile(null);
        setPage(1);
        setPageCount(null);

        const validationError = drawingFileValidationError(selected);
        if (validationError) {
            toast.error(validationError);
            return;
        }

        setFile(selected);
        if (drawingFileKind(selected.name) !== 'ai') return;

        // PDF・複数フレーム画像のページ数を取得する。検査失敗時も本取込時に
        // サーバーが実体を再検証するため、ここでは1ページのまま選択を維持する。
        if (currentProject && currentFloorId) {
            try {
                const info = await projectsApi.inspectImportFile(
                    currentProject.id, currentFloorId, selected,
                );
                if (fileSelectionVersion.current === version && info.page_count > 1) {
                    setPageCount(info.page_count);
                }
            } catch {
                // 取込前検査はページ選択を補助するだけで、本取込の可否は決めない
            }
        }
    };

    const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const selected = e.currentTarget.files?.[0];
        // 成否にかかわらず同じファイルを選び直せるよう、Fileを退避してinputを空にする。
        e.currentTarget.value = '';
        if (selected) void selectLocalFile(selected);
    };

    const handleImport = async () => {
        if (loading || importInProgress || planRange.editing || storingDrawing) return;
        if (!currentProject || !currentFloorId) {
            toast.error('プロジェクトまたは階が選択されていません');
            return;
        }
        if (!file && !selectedDrawingId && !useMock) {
            toast.error('ファイルを選択するか、保管済み図面を選んでください');
            return;
        }

        setLoading(true);
        const isDxf = file !== null && drawingFileKind(file.name) === 'dxf';
        const toastId = toast.loading(isDxf
            ? 'DXFを取り込み中…'
            : 'AI解析を実行中…（数十秒かかることがあります）');

        try {
            if (file && isDxf) {
                const result = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
                const count = Number(result.count ?? 0);
                if (count === 0) {
                    toast.error(dxfEmptyImportMessage(result), { id: toastId });
                    return;
                }
                const unitWarning = dxfImportUnitWarning(result);
                if (unitWarning) toast.warning(unitWarning, { duration: 12000 });
                const heightMissing = dxfHeightMissingMessage(result);
                if (heightMissing) toast.warning(heightMissing, { duration: 15000 });
                const refreshed = await fetchProject(
                    currentProject.id,
                    { onlyIfCurrent: true },
                );
                if (!refreshed) {
                    clearImportSource();
                    toast.warning(DXF_REFRESH_FAILED_MESSAGE, { id: toastId, duration: 12000 });
                    return;
                }
                toast.success(`DXFから${count}部材を追加しました`, { id: toastId });
                onClose();
                return;
            }

            // Mock mode doesn't strictly need a file, but API expects one.
            // If useMock is true and no file, create a dummy file.
            let uploadFile = file;
            if (useMock && !file) {
                uploadFile = new File(["dummy"], "mock_drawing.pdf", { type: "application/pdf" });
            }

            const result = await projectsApi.importAI(
                currentProject.id,
                currentFloorId,
                uploadFile,
                useMock,
                page,
                importMode,
                selectedDrawingId,
                ...(planRange.selection ? [planRange.selection] : [])
            );

            // 符号表ファースト案内（WS-B: 202 応答に W_SCHEDULE_EMPTY が載る）
            if (result.warning?.message) {
                toast.warning(result.warning.message, { duration: 12000 });
            }

            if (result.task_id) {
                // WS-C: 追跡は importTaskWatcher へ委譲。
                // 旧実装（この場での for(;;) 2秒ポーリング＋10分固定タイムアウト）は
                // パネルを閉じると追跡が切れ、バックエンド正常でもUIだけ失敗表示になっていた。
                // 進捗は右下の ImportProgressCard（store駆動）で追え、リロードしても復帰する
                importTaskWatcher.start({
                    taskId: result.task_id,
                    projectId: currentProject.id,
                    floorId: currentFloorId,
                    toastId,
                });
                onClose();
            } else {
                // 旧サーバー互換の即時結果経路（現行サーバーは常にtask_idを返す）
                const refreshed = await fetchProject(
                    currentProject.id,
                    { onlyIfCurrent: true },
                );
                if (!refreshed) {
                    clearImportSource();
                    toast.warning(
                        '取込データの保存は完了しましたが、画面を更新できませんでした。'
                        + '同じ図面を再取込せず、ページを再読み込みしてください。',
                        { id: toastId, duration: 12000 },
                    );
                    return;
                }
                toast.success(`インポート完了: ${result.extracted_count ?? 0} 部材`, { id: toastId });
                onClose();
            }

        } catch (error: any) {
            console.error(error);
            notifyApiError(error, { prefix: 'インポート失敗: ', id: toastId });
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className={`absolute top-16 left-2 sm:left-64 max-h-[calc(100dvh-5rem)] overflow-y-auto max-w-[calc(100vw-1rem)] sm:max-w-[calc(100vw-17rem)]
            ${planRange.editing || scheduleRange.editing ? 'w-[880px]' : 'w-[440px]'} bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-5 text-white z-50 animate-fade-in-up`}>
            {/* Header */}
            <div className="flex justify-between items-center mb-5">
                <div className="flex items-center gap-2">
                    <span className="text-2xl">👁️</span>
                    <h2 className="text-lg font-bold">図面取込（AI / DXF）</h2>
                </div>
                <button
                    onClick={onClose}
                    disabled={loading}
                    title={loading ? '送信中…' : '閉じる（解析中でも進捗は右下カードで追えます）'}
                    className="text-gray-400 hover:text-white text-xl disabled:opacity-30 disabled:cursor-not-allowed"
                >✕</button>
            </div>

            {/* Content */}
            <div className="space-y-4">
                <AiStatusNotice state={aiStatus} />
                {/* 実行中タスクの進捗（WS-C。パネルを開き直した時もここに出る） */}
                {activeImportTask && <ImportProgressCard />}
                <div className="p-3 bg-indigo-900/30 border border-indigo-500/50 rounded text-sm text-indigo-200">
                    寸法表と伏図はどちらからでも始められます。寸法表を後から追加したら、違いを照合して反映する部材を選んでください。
                </div>

                {/* ① 寸法表（断面リスト）2026-07-28 フェーズ1-2 */}
                <div className="p-3 rounded border border-amber-600/40 bg-amber-900/10 space-y-2">
                    <div className="flex items-center justify-between">
                        <div className="text-sm font-bold text-amber-300">① 寸法表（断面リスト）</div>
                        <div className="text-xs text-gray-400">
                            登録済み: <span className="text-amber-300 font-bold">{scheduleTotal}</span> 符号
                        </div>
                    </div>
                    <div className="flex gap-2 items-center">
                        <input
                            ref={scheduleInputRef}
                            type="file"
                            accept={AI_DRAWING_FILE_ACCEPT}
                            onChange={handleScheduleFileChange}
                            className="text-xs text-gray-300 flex-1 min-w-0"
                        />
                        {/* この断面リストが「どの階の断面か」。柱リストは階ごとに断面が違う */}
                        <select
                            value={scheduleFloorScope}
                            onChange={(e) => setScheduleFloorScope(e.target.value)}
                            title="この断面リストが適用される階（共通＝階の断面が無いときのフォールバック）"
                            className="px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded max-w-[9rem]"
                        >
                            <option value="">階: 共通</option>
                            {(currentProject?.floors ?? []).map(f => (
                                <option key={f.id} value={f.name}>階: {f.name}</option>
                            ))}
                        </select>
                        <input
                            type="number" min={1}
                            value={schedulePage}
                            onChange={(e) => setSchedulePage(Math.max(1, parseInt(e.target.value) || 1))}
                            title="読み取るページ番号"
                            className="w-14 px-1 py-1 text-xs bg-gray-800 border border-gray-600 rounded"
                        />
                        <button
                            onClick={handleImportSchedule}
                            disabled={changingSchedule || !scheduleFile || aiStatus.blocked || scheduleRange.editing}
                            className="px-2 py-1 text-xs rounded bg-amber-700 hover:bg-amber-600 disabled:opacity-40"
                        >
                            {scheduleBusy ? '読取中…' : '読み込む'}
                        </button>
                    </div>
                    <div className="text-[10px] text-gray-500">
                        対応形式: {AI_DRAWING_FORMATS_LABEL}
                        {scheduleFile && <span className="block text-amber-200">選択中: {scheduleFile.name}</span>}
                    </div>
                    {scheduleRange.editor}
                    {schedulePreview.length > 0 && (
                        // 階の列を出す（同じ符号が複数階ぶん並ぶため、階が見えないと読めない）
                        <div className="max-h-32 overflow-y-auto">
                            <table className="w-full text-xs text-gray-300">
                                <thead className="text-gray-500">
                                    <tr className="text-left">
                                        <th className="font-normal pr-2">階</th>
                                        <th className="font-normal pr-2">符号</th>
                                        <th className="font-normal pr-2">断面 b×D（m）</th>
                                        <th className="font-normal w-16"></th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {schedulePreview.map((s, i) => (
                                        <tr key={s.id ?? `${s.floor_scope ?? ''}-${s.symbol}-${i}`}>
                                            <td className="pr-2 text-amber-300 whitespace-nowrap">{s.floor_scope ?? '共通'}</td>
                                            <td className="pr-2 whitespace-nowrap">{s.symbol}</td>
                                            <td className="pr-2 whitespace-nowrap">
                                                {s.member_type === 'STL'
                                                    ? <span className="text-gray-500">鉄骨（型枠の対象外）</span>
                                                    : <>{s.width ? Number(s.width.toFixed(3)) : '?'}×{s.depth ? Number(s.depth.toFixed(3)) : '−'}</>}
                                            </td>
                                            <td className="text-right whitespace-nowrap">
                                                <button type="button" disabled={changingSchedule}
                                                    aria-label={`${s.floor_scope} ${s.symbol} の断面を編集`}
                                                    className="px-1 text-sky-300 hover:underline disabled:opacity-40"
                                                    onClick={() => setEditingRow(s)}>編集</button>
                                                <button
                                                    type="button"
                                                    aria-label={`${s.floor_scope} ${s.symbol} の断面を削除`}
                                                    disabled={changingSchedule}
                                                    onClick={() => handleDeleteSchedule(s)}
                                                    title="この行を断面リスト（符号表）から削除（階を間違えて読ませた行を消す）"
                                                    className="px-1 text-gray-500 hover:text-red-400"
                                                >
                                                    ×
                                                </button>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}

                    {editingRow && currentProject && <ScheduleRowEditor
                        projectId={currentProject.id} row={editingRow}
                        onClose={reload => { setEditingRow(null); if (reload) void refreshSchedules(); }} />}

                    {/* S8: 手動一括追加（AI読取を経由しない案件でも符号表を作れる）。
                        実案件で符号16件がUIから投入不能でスクリプト直挿しになった教訓 */}
                    <button
                        type="button"
                        onClick={() => setIsSchedulePasteOpen(!isSchedulePasteOpen)}
                        className="text-xs text-emerald-400 hover:text-emerald-300"
                    >
                        {isSchedulePasteOpen ? '× 貼り付けを閉じる' : '📋 表から貼り付けて一括追加'}
                    </button>
                    {isSchedulePasteOpen && (
                        <div className="space-y-1">
                            <textarea
                                value={schedulePasteText}
                                onChange={(e) => setSchedulePasteText(e.target.value)}
                                placeholder={'1行1符号: 符号 種別 幅mm せいmm 高さmm\n例:\nC1\t柱\t900\t1,000\nb8\t小梁\t450\t900\nW15\t壁\t150'}
                                className="w-full h-24 px-2 py-1 text-xs font-mono bg-gray-800 border border-gray-600 rounded"
                            />
                            <div className="text-[10px] text-gray-500">
                                種別は 柱/大梁/小梁/壁/スラブ/地中梁/基礎/その他/鉄骨（または COL 等のコード）。
                                鉄骨にした符号は、型枠の対象外として伏図から部材にしません。
                                壁・スラブの厚さは幅の欄に入力してください。適用階は上の「階」欄に従います（空欄＝共通）
                            </div>
                            <button
                                type="button"
                                onClick={handleSchedulePaste}
                                disabled={changingSchedule || schedulePasteText.trim() === ''}
                                className="w-full px-2 py-1 text-xs rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40"
                            >
                                {schedulePasteBusy ? '追加中…' : '一括追加（1件でも重複なら全件中止）'}
                            </button>
                        </div>
                    )}
                </div>

                {currentProject && <ScheduleReviewPanel key={currentProject.id} projectId={currentProject.id}
                    disabled={changingSchedule || importInProgress || loading} />}

                <div className="text-sm font-bold text-indigo-300">② 伏図（配置図）</div>

                {/* 保管済み図面の選択（大容量PDFの再送回避・2026-07-28 フェーズ1-3） */}
                {drawings.length > 0 && (
                    <div className="p-2 rounded border border-gray-700 bg-gray-800/60 space-y-2">
                        <select
                            value={selectedDrawingId ?? ''}
                            disabled={loading || storingDrawing}
                            onChange={(e) => {
                                const drawingId = e.target.value || null;
                                fileSelectionVersion.current += 1;
                                setSelectedDrawingId(drawingId);
                                setFile(null);
                                setPageCount(null);
                                setPage(1);
                                if (fileInputRef.current) fileInputRef.current.value = '';
                            }}
                            className="w-full px-2 py-1.5 text-xs bg-gray-800 border border-gray-600 rounded"
                        >
                            <option value="">（都度ファイルをアップロードする）</option>
                            {drawings.map(d => (
                                <option key={d.id} value={d.id}>
                                    📁 {d.filename}（全{d.page_count}頁・{(d.size_bytes / 1024 / 1024).toFixed(1)}MB）
                                </option>
                            ))}
                        </select>
                        {selectedDrawing && currentProject && (
                            <div className="flex gap-2 items-start">
                                {/* eslint-disable-next-line @next/next/no-img-element */}
                                <img
                                    src={`/api/projects/${currentProject.id}/drawings/${selectedDrawing.id}/pages/${page}/thumbnail`}
                                    alt={`${page}ページ目のプレビュー`}
                                    className="w-28 border border-gray-600 rounded bg-white"
                                />
                                <div className="space-y-1.5 text-xs text-gray-300">
                                    <div>ページ {page} / {selectedDrawing.page_count}</div>
                                    <div className="flex gap-1">
                                        <button onClick={() => setPage(p => Math.max(1, p - 1))}
                                            disabled={page <= 1}
                                            className="px-2 py-0.5 rounded bg-secondary hover:bg-border disabled:opacity-30">◀ 前</button>
                                        <button onClick={() => setPage(p => Math.min(selectedDrawing.page_count, p + 1))}
                                            disabled={page >= selectedDrawing.page_count}
                                            className="px-2 py-0.5 rounded bg-secondary hover:bg-border disabled:opacity-30">次 ▶</button>
                                        <input
                                            type="number" min={1} max={selectedDrawing.page_count}
                                            value={page}
                                            onChange={(e) => setPage(Math.min(selectedDrawing.page_count, Math.max(1, parseInt(e.target.value) || 1)))}
                                            className="w-14 px-1 py-0.5 bg-gray-800 border border-gray-600 rounded"
                                        />
                                    </div>
                                    <div className="text-gray-500">このページを解析対象にします</div>
                                </div>
                            </div>
                        )}
                    </div>
                )}

                {/* File Drop Area */}
                <div
                    className={`
                        border-2 border-dashed rounded-lg p-6 text-center cursor-pointer transition-colors
                        ${draggingFile
                            ? 'border-indigo-400 bg-indigo-900/30'
                            : file
                                ? 'border-emerald-500 bg-emerald-900/10'
                                : 'border-gray-600 hover:border-indigo-400 hover:bg-gray-800'}
                    `}
                    onClick={() => {
                        if (!loading && !storingDrawing) fileInputRef.current?.click();
                    }}
                    onDragEnter={(e) => { e.preventDefault(); setDraggingFile(true); }}
                    onDragOver={(e) => { e.preventDefault(); setDraggingFile(true); }}
                    onDragLeave={(e) => {
                        e.preventDefault();
                        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDraggingFile(false);
                    }}
                    onDrop={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        setDraggingFile(false);
                        const dropped = e.dataTransfer.files[0];
                        if (dropped && !loading && !storingDrawing) void selectLocalFile(dropped);
                    }}
                >
                    <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleFileChange}
                        disabled={loading || storingDrawing}
                        className="hidden"
                        accept={DRAWING_FILE_ACCEPT}
                    />
                    {file ? (
                        <div>
                            <div className="text-2xl mb-2">📄</div>
                            <div className="font-bold text-emerald-400">{file.name}</div>
                            <div className="text-xs text-gray-400 mt-1">
                                {(file.size / 1024 / 1024).toFixed(2)} MB
                            </div>
                        </div>
                    ) : (
                        <div>
                            <div className="text-2xl mb-2">📤</div>
                            <div className="text-sm font-medium">クリックまたはドラッグ＆ドロップ</div>
                            <div className="text-xs text-gray-500 mt-1">{DRAWING_FORMATS_LABEL}（最大{Math.floor(MAX_DRAWING_FILE_BYTES / 1024 / 1024)}MB）</div>
                            <div className="text-xs text-gray-500">JWWは原本のままAI読取。DXFは現在の階へ直接取込</div>
                        </div>
                    )}
                </div>

                {/* 複数ページ形式のページ選択（大容量図面も指定ページだけ解析） */}
                {pageCount !== null && pageCount > 1 && (
                    <div className="flex items-center gap-2 p-2 bg-gray-800 rounded border border-gray-700">
                        <label htmlFor="pdfPage" className="text-sm text-gray-300 select-none">
                            📑 解析ページ
                        </label>
                        <input
                            type="number"
                            id="pdfPage"
                            min={1}
                            max={pageCount}
                            value={page}
                            onChange={(e) => {
                                const v = parseInt(e.target.value, 10);
                                if (!Number.isNaN(v)) setPage(Math.min(Math.max(v, 1), pageCount));
                            }}
                            className="w-20 px-2 py-1 bg-gray-700 border border-gray-600 rounded text-sm text-white"
                        />
                        <span className="text-xs text-gray-500">/ 全{pageCount}ページ（伏図のページを指定）</span>
                    </div>
                )}

                {!storingDrawing && planRange.editor}
                <div className="mt-4 p-2 rounded bg-gray-800/70 border border-gray-700 space-y-1.5">
                    <div className="text-xs text-gray-400">取り込み方法</div>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'replace'}
                            onChange={() => setImportMode('replace')} className="mt-1" />
                        <span>
                            置き換え
                            <span className="block text-xs text-gray-300">
                                同じ図面・階・頁・範囲の未確認の候補を更新します。別の図や手修正・確認・ロック済みの部材を保持し、直前の状態を自動保存します。
                            </span>
                        </span>
                    </label>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'append'}
                            onChange={() => setImportMode('append')} className="mt-1" />
                        <span>
                            追記
                            <span className="block text-xs text-gray-500">
                                新しい図を追加します。同じ図の再読時は、自動保存して未確認の候補を更新します。
                            </span>
                        </span>
                    </label>
                </div>

                {/* Mock Mode Toggle */}
                {mockImportEnabled && (
                    <div className="flex items-center gap-2 mt-4">
                        <input
                            type="checkbox"
                            id="useMock"
                            checked={useMock}
                            disabled={planRange.editing || !!planRange.selection || storingDrawing}
                            onChange={(e) => setUseMock(e.target.checked)}
                            className="w-4 h-4 text-indigo-600 rounded focus:ring-indigo-500 bg-gray-700 border-gray-600"
                        />
                        <label htmlFor="useMock" className="text-sm text-gray-300 select-none cursor-pointer">
                            🧪 デモ用モックモードを使用 (API Key不要)
                        </label>
                    </div>
                )}

                {/* Action Buttons */}
                {file && (planRange.editing || planRange.selection) && (
                    <p className="text-xs text-amber-200">保管した図面を使う場合は、先に保管し、その図面で範囲を選んでください。</p>
                )}
                {file && drawingFileKind(file.name) === 'ai' && !planRange.editing && !planRange.selection && (
                    <button
                        onClick={handleStoreDrawing}
                        disabled={storingDrawing || loading}
                        className="w-full px-3 py-1.5 text-xs rounded border border-dashed border-gray-500 text-gray-300 hover:bg-gray-800 disabled:opacity-40"
                    >
                        {storingDrawing ? '保管中…' : '☁ この図面を保管して再利用する（大容量・複数ページはこちら）'}
                    </button>
                )}

                <button
                    onClick={handleImport}
                    disabled={loading || storingDrawing || importInProgress || planRange.editing || (!file && !useMock && !selectedDrawingId)
                        || (aiStatus.blocked && !useMock && !(file && drawingFileKind(file.name) === 'dxf'))}
                    className={`w-full py-3 rounded font-bold text-sm shadow-lg flex items-center justify-center gap-2 transition-all
                        ${loading || importInProgress
                            ? 'bg-gray-600 cursor-not-allowed'
                            : 'bg-indigo-600 hover:bg-indigo-500 hover:shadow-indigo-500/20 hover:-translate-y-0.5'
                        }
                    `}
                >
                    {loading ? (
                        <>
                            <span className="animate-spin h-4 w-4 border-2 border-white border-t-transparent rounded-full"></span>
                            <span>{file && drawingFileKind(file.name) === 'dxf' ? 'DXF取込中…' : '解析中…'}</span>
                        </>
                    ) : (
                        <>
                            <span>🚀</span>
                            <span>{file && drawingFileKind(file.name) === 'dxf' ? 'DXFを現在の階へ取り込む' : 'AI解析を開始'}</span>
                        </>
                    )}
                </button>
                {importInProgress && (
                    <p className="text-xs text-amber-300">
                        進行中の取込が完了してから、次の図面を取り込めます。
                    </p>
                )}
            </div>

            <div className="mt-4 pt-3 border-t border-gray-700 text-xs text-gray-500 flex justify-between">
                <span>Phase 6: Vision Integration</span>
                <span>高精度AI図面解析</span>
            </div>
        </div>
    );
};
