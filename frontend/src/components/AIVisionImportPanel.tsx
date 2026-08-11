
/**
 * AI Vision Import Panel
 * Phase 6: PDF/Image Upload & Pipeline Trigger
 */
'use client';

import React, { useState, useRef, useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { projectsApi } from '@/services/api';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface AIVisionImportPanelProps {
    onClose: () => void;
}

export const AIVisionImportPanel: React.FC<AIVisionImportPanelProps> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject, currentFloorId } = useProjectStore();
    const [file, setFile] = useState<File | null>(null);
    const [loading, setLoading] = useState(false);
    const [useMock, setUseMock] = useState(false);
    // 取込モード: replace=未確定部材を置き換え（自動スナップショット付き） / append=既存を残して追記
    const [importMode, setImportMode] = useState<'replace' | 'append'>('replace');
    // 多ページPDF対応: inspect API でページ数を取得し、解析ページを選択する
    const [pageCount, setPageCount] = useState<number | null>(null);
    const [page, setPage] = useState(1);
    const fileInputRef = useRef<HTMLInputElement>(null);
    // WS-C: ポーリングは importTaskWatcher（コンポーネント外シングルトン）が担う。
    // パネルを閉じても追跡が続くため、旧 cancelledRef 方式は廃止
    const activeImportTask = useProjectStore(s => s.activeImportTask);

    // ① 寸法表（断面リスト）の読み込み状態（2026-07-28 フェーズ1-2）
    const [scheduleFile, setScheduleFile] = useState<File | null>(null);
    const [schedulePage, setSchedulePage] = useState(1);
    const [scheduleBusy, setScheduleBusy] = useState(false);
    const [scheduleTotal, setScheduleTotal] = useState(0);
    // 階別断面（段階2-3）: 同一符号C1でも階ごとに断面が違う（9F=900×900 / 2F=900×1000）。
    // どの階の断面リストを読ませているかを人が指定する。空＝共通（全階のフォールバック）
    const [scheduleFloorScope, setScheduleFloorScope] = useState<string>('');
    const [schedulePreview, setSchedulePreview] = useState<Array<{
        id: string; symbol: string; floor_scope?: string;
        width: number | null; depth: number | null;
    }>>([]);

    // S8: 符号表の貼り付け一括追加
    const [isSchedulePasteOpen, setIsSchedulePasteOpen] = useState(false);
    const [schedulePasteText, setSchedulePasteText] = useState('');
    const [schedulePasteBusy, setSchedulePasteBusy] = useState(false);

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
            const { schedulesApi } = await import('@/services/api');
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
            toast.error(e.response?.data?.error?.message
                || e.response?.data?.detail || '符号の一括追加に失敗しました');
        } finally {
            setSchedulePasteBusy(false);
        }
    };

    const refreshSchedules = async () => {
        if (!currentProject) return;
        try {
            const { schedulesApi } = await import('@/services/api');
            const data = await schedulesApi.list(currentProject.id);
            setScheduleTotal(data.total ?? 0);
            // 全件を出す（表示だけ枠内スクロール）。階を間違えて読ませた行は
            // 読み直しても上書きされずに残り、その階の断面として最優先で採用される。
            // 一覧に出ない行は人が消せない＝数量が黙って狂ったまま直せない（段階2-3 是正）
            setSchedulePreview(data.schedules ?? []);
        } catch { /* 一覧取得失敗は致命的でない */ }
    };

    // 誤った階へ保存された符号表行の削除（人が消せる出口）
    const handleDeleteSchedule = async (row: { id: string; symbol: string; floor_scope?: string }) => {
        if (!currentProject) return;
        const scope = row.floor_scope ?? '共通';
        if (!window.confirm(`断面リスト（符号表）から「階 ${scope} / ${row.symbol}」を削除します。よろしいですか？`)) return;
        try {
            const { schedulesApi } = await import('@/services/api');
            await schedulesApi.remove(currentProject.id, row.id);
            toast.success(`削除しました: 階 ${scope} / ${row.symbol}`);
            await refreshSchedules();
        } catch (e: any) {
            toast.error(e.response?.data?.detail || '符号の削除に失敗しました');
        }
    };
    useEffect(() => { refreshSchedules(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    // 保管済み図面（2026-07-28 フェーズ1-3: 大容量PDFの再送回避）
    type DrawingRow = { id: string; filename: string; page_count: number; size_bytes: number };
    const [drawings, setDrawings] = useState<DrawingRow[]>([]);
    const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
    const [storingDrawing, setStoringDrawing] = useState(false);
    const selectedDrawing = drawings.find(d => d.id === selectedDrawingId) ?? null;

    const refreshDrawings = async () => {
        if (!currentProject) return;
        try {
            const { drawingsApi } = await import('@/services/api');
            const data = await drawingsApi.list(currentProject.id);
            setDrawings(data.drawings ?? []);
        } catch { /* 一覧取得失敗は致命的でない */ }
    };
    useEffect(() => { refreshDrawings(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    const handleStoreDrawing = async () => {
        if (!currentProject || !file) return;
        setStoringDrawing(true);
        const toastId = toast.loading(`図面を保管中…（${(file.size / 1024 / 1024).toFixed(1)}MB）`);
        try {
            const { drawingsApi } = await import('@/services/api');
            const res = await drawingsApi.upload(currentProject.id, file);
            await refreshDrawings();
            setSelectedDrawingId(res.id);
            setFile(null);
            setPage(1);
            toast.success(res.message, { id: toastId });
        } catch (e: any) {
            toast.error(e.response?.data?.detail || '図面の保管に失敗しました', { id: toastId });
        } finally {
            setStoringDrawing(false);
        }
    };

    const handleImportSchedule = async () => {
        if (!currentProject || !scheduleFile) return;
        setScheduleBusy(true);
        const toastId = toast.loading('寸法表を読み取り中…（数十秒かかります）');
        try {
            const { schedulesApi } = await import('@/services/api');
            const res = await schedulesApi.importSchedule(
                currentProject.id, scheduleFile, schedulePage, scheduleFloorScope || null);
            setScheduleTotal(res.total ?? 0);
            setSchedulePreview(res.schedules ?? []);
            const skipped = res.skipped_manual > 0 ? `（手修正済み ${res.skipped_manual} 件は保護）` : '';
            toast.success(
                `寸法表を読み取りました: ${res.saved} 件 / 階 ${res.floor_scope ?? '共通'}${skipped}`,
                { id: toastId });
        } catch (e: any) {
            toast.error(e.response?.data?.detail || '寸法表の読み取りに失敗しました', { id: toastId });
        } finally {
            setScheduleBusy(false);
        }
    };

    const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
        if (e.target.files && e.target.files[0]) {
            const selected = e.target.files[0];
            setFile(selected);
            setPage(1);
            setPageCount(null);

            // PDF ならページ数を取得（失敗しても取込自体は可能なので黙ってスキップ）
            if (currentProject && currentFloorId && selected.name.toLowerCase().endsWith('.pdf')) {
                try {
                    const info = await projectsApi.inspectImportFile(
                        currentProject.id, currentFloorId, selected
                    );
                    if (info.is_pdf) setPageCount(info.page_count);
                } catch {
                    // inspect 失敗は致命的でない（page=1 のまま取込可能）
                }
            }
        }
    };

    const handleImport = async () => {
        if (!currentProject || !currentFloorId) {
            toast.error('プロジェクトまたは階が選択されていません');
            return;
        }
        if (!file && !selectedDrawingId && !useMock) {
            toast.error('ファイルを選択するか、保管済み図面を選んでください');
            return;
        }

        setLoading(true);
        const toastId = toast.loading('AI解析を実行中... (これには時間がかかります)');

        try {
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
                selectedDrawingId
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
                // 同期フォールバック経路（celery なし）: 即時結果が返る
                await useProjectStore.getState().fetchProject(currentProject.id);
                toast.success(`インポート完了: ${result.extracted_count ?? 0} 部材`, { id: toastId });
                onClose();
            }

        } catch (error: any) {
            console.error(error);
            toast.error(`インポート失敗: ${error.response?.data?.detail || error.message}`, { id: toastId });
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="absolute top-16 left-64 w-[400px] bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-5 text-white z-50 animate-fade-in-up">
            {/* Header */}
            <div className="flex justify-between items-center mb-5">
                <div className="flex items-center gap-2">
                    <span className="text-2xl">👁️</span>
                    <h2 className="text-lg font-bold">AI Vision Import</h2>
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
                {/* 実行中タスクの進捗（WS-C。パネルを開き直した時もここに出る） */}
                {activeImportTask && <ImportProgressCard />}
                <div className="p-3 bg-indigo-900/30 border border-indigo-500/50 rounded text-sm text-indigo-200">
                    実際の構造図は「①寸法表（断面リスト）→②伏図（配置図）」の順で読み込むと、
                    伏図の符号（C1・G1 等）に寸法が自動で入ります。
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
                            type="file"
                            accept=".pdf,.png,.jpg,.jpeg"
                            onChange={(e) => setScheduleFile(e.target.files?.[0] ?? null)}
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
                            disabled={scheduleBusy || !scheduleFile}
                            className="px-2 py-1 text-xs rounded bg-amber-700 hover:bg-amber-600 disabled:opacity-40"
                        >
                            {scheduleBusy ? '読取中…' : '読み込む'}
                        </button>
                    </div>
                    {schedulePreview.length > 0 && (
                        // 階の列を出す（同じ符号が複数階ぶん並ぶため、階が見えないと読めない）
                        <div className="max-h-32 overflow-y-auto">
                            <table className="w-full text-xs text-gray-300">
                                <thead className="text-gray-500">
                                    <tr className="text-left">
                                        <th className="font-normal pr-2">階</th>
                                        <th className="font-normal pr-2">符号</th>
                                        <th className="font-normal pr-2">断面 b×D（m）</th>
                                        <th className="font-normal w-6"></th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {schedulePreview.map((s, i) => (
                                        <tr key={s.id ?? `${s.floor_scope ?? ''}-${s.symbol}-${i}`}>
                                            <td className="pr-2 text-amber-300 whitespace-nowrap">{s.floor_scope ?? '共通'}</td>
                                            <td className="pr-2 whitespace-nowrap">{s.symbol}</td>
                                            <td className="pr-2 whitespace-nowrap">
                                                {s.width ? Number(s.width.toFixed(3)) : '?'}×{s.depth ? Number(s.depth.toFixed(3)) : '−'}
                                            </td>
                                            <td className="text-right">
                                                <button
                                                    type="button"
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
                                placeholder={'1行1符号: 符号 種別 幅mm せいmm 高さmm\n例:\nC1\t柱\t900\t1,000\nb8\t小梁\t450\t900\nW15\t壁\t\t\t150'}
                                className="w-full h-24 px-2 py-1 text-xs font-mono bg-gray-800 border border-gray-600 rounded"
                            />
                            <div className="text-[10px] text-gray-500">
                                種別は 柱/大梁/小梁/壁/スラブ/地中梁/基礎/その他（または COL 等のコード）。
                                適用階は上の「階」欄に従います（空欄＝共通）
                            </div>
                            <button
                                type="button"
                                onClick={handleSchedulePaste}
                                disabled={schedulePasteBusy || schedulePasteText.trim() === ''}
                                className="w-full px-2 py-1 text-xs rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40"
                            >
                                {schedulePasteBusy ? '追加中…' : '一括追加（1件でも重複なら全件中止）'}
                            </button>
                        </div>
                    )}
                </div>

                <div className="text-sm font-bold text-indigo-300">② 伏図（配置図）</div>

                {/* 保管済み図面の選択（大容量PDFの再送回避・2026-07-28 フェーズ1-3） */}
                {drawings.length > 0 && (
                    <div className="p-2 rounded border border-gray-700 bg-gray-800/60 space-y-2">
                        <select
                            value={selectedDrawingId ?? ''}
                            onChange={(e) => { setSelectedDrawingId(e.target.value || null); setPage(1); }}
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
                        ${file ? 'border-emerald-500 bg-emerald-900/10' : 'border-gray-600 hover:border-indigo-400 hover:bg-gray-800'}
                    `}
                    onClick={() => fileInputRef.current?.click()}
                >
                    <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleFileChange}
                        className="hidden"
                        accept=".pdf,.png,.jpg,.jpeg"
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
                            <div className="text-sm font-medium">クリックしてファイルを選択</div>
                            <div className="text-xs text-gray-500 mt-1">PDF, PNG, JPG（最大300MB・大きな図面は下の「保管」推奨）</div>
                            <div className="text-xs text-gray-500">※ドラッグ&ドロップは未対応</div>
                        </div>
                    )}
                </div>

                {/* PDF ページ選択（多ページ PDF のみ表示・202頁級も指定ページだけ解析） */}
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

                {/* 取込モード（2026-07-28 フェーズ1-4: 無警告の置き換えを廃止） */}
                <div className="mt-4 p-2 rounded bg-gray-800/70 border border-gray-700 space-y-1.5">
                    <div className="text-xs text-gray-400">取り込み方法</div>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'replace'}
                            onChange={() => setImportMode('replace')} className="mt-1" />
                        <span>
                            置き換え
                            {(() => {
                                const floor = currentProject?.floors.find(f => f.id === currentFloorId);
                                const unconfirmed = floor?.members.filter(
                                    m => !m.is_deleted && !m.is_locked && !m.is_confirmed).length ?? 0;
                                return unconfirmed > 0 ? (
                                    <span className="block text-xs text-amber-400">
                                        ⚠ この階の未確定部材 {unconfirmed} 件が置き換えられます
                                        （確定済み・ロック済みは保持。直前の状態は自動保存され復元できます）
                                    </span>
                                ) : (
                                    <span className="block text-xs text-gray-500">この階に読み取り結果を新規配置します</span>
                                );
                            })()}
                        </span>
                    </label>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'append'}
                            onChange={() => setImportMode('append')} className="mt-1" />
                        <span>
                            追記
                            <span className="block text-xs text-gray-500">
                                既存の部材を残したまま追加します（複数ページから1つの階を組み立てる時）
                            </span>
                        </span>
                    </label>
                </div>

                {/* Mock Mode Toggle */}
                <div className="flex items-center gap-2 mt-4">
                    <input
                        type="checkbox"
                        id="useMock"
                        checked={useMock}
                        onChange={(e) => setUseMock(e.target.checked)}
                        className="w-4 h-4 text-indigo-600 rounded focus:ring-indigo-500 bg-gray-700 border-gray-600"
                    />
                    <label htmlFor="useMock" className="text-sm text-gray-300 select-none cursor-pointer">
                        🧪 デモ用モックモードを使用 (API Key不要)
                    </label>
                </div>

                {/* Action Buttons */}
                {file && !selectedDrawingId && (
                    <button
                        onClick={handleStoreDrawing}
                        disabled={storingDrawing}
                        className="w-full px-3 py-1.5 text-xs rounded border border-dashed border-gray-500 text-gray-300 hover:bg-gray-800 disabled:opacity-40"
                    >
                        {storingDrawing ? '保管中…' : '☁ この図面を保管して再利用する（202頁級のPDFはこちら）'}
                    </button>
                )}

                <button
                    onClick={handleImport}
                    disabled={loading || (!file && !useMock && !selectedDrawingId)}
                    className={`w-full py-3 rounded font-bold text-sm shadow-lg flex items-center justify-center gap-2 transition-all
                        ${loading
                            ? 'bg-gray-600 cursor-not-allowed'
                            : 'bg-indigo-600 hover:bg-indigo-500 hover:shadow-indigo-500/20 hover:-translate-y-0.5'
                        }
                    `}
                >
                    {loading ? (
                        <>
                            <span className="animate-spin h-4 w-4 border-2 border-white border-t-transparent rounded-full"></span>
                            <span>解析中...</span>
                        </>
                    ) : (
                        <>
                            <span>🚀</span>
                            <span>解析開始 (Run Pipeline)</span>
                        </>
                    )}
                </button>
            </div>

            <div className="mt-4 pt-3 border-t border-gray-700 text-xs text-gray-500 flex justify-between">
                <span>Phase 6: Vision Integration</span>
                <span>Gemini 1.5 Pro</span>
            </div>
        </div>
    );
};
