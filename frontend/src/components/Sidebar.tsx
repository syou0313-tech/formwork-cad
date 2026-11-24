/**
 * 左サイドバー
 * 部材一覧 + 階切替
 */
'use client';

import { notifyApiError, taskFailureMessage } from '@/constants/errorMessages';
import { useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { useProjectStore } from '@/store/useProjectStore';
import { CalculationResult } from '@/types';

import { useState } from 'react';
import { toast } from 'sonner';  // react-hot-toast は Toaster 未マウントで全通知が不可視だった
import { CalculationModal } from './CalculationModal';
import { MemberGroup } from './MemberGroup';
import { AIAnalysisPanel } from '../features/editor/components/AIAnalysisPanel';
import { MLITExportPanel } from './MLITExportPanel';
import { AccuracyCheckModal } from './AccuracyCheckModal';
import { DimensionOracleModal } from './DimensionOracleModal';
import { ApprovalModal } from './ApprovalModal';
import { CalculationDetailPanel } from './CalculationDetailPanel';
import { MemberEditor } from './MemberEditor';
import { WarningList } from './WarningList';
import { AIVisionImportPanel } from './AIVisionImportPanel';
import { ImportWizard } from '@/features/import-wizard/ImportWizard';
import { confirmReadinessGate } from '@/features/readiness/ReadinessChips';
import { NextActionGuide } from '@/features/readiness/NextActionGuide';
import { GridEditor } from './GridEditor';

// 確認が続けて失敗したら通信断を画面に出す（2 秒間隔なので 10 秒ほど）
const CALCULATION_STATUS_FAILURES_TO_SHOW = 5;
// 積算の進捗（状態・進み具合・文・実況）がこの時間変わらなければ「止まっている可能性」を出す。
// 取込の見張り（importTaskWatcher の STALL_MS）と同じ 5 分。積算の途中は、処理担当が 30 秒ごとに
// 経過（result.ai_note）を書くので、動いている間は変わり続ける。打ち切りはしない（止めるのは人）
const CALCULATION_STALL_MS = 5 * 60 * 1000;
// 状況の確認がこの時間ずっと失敗し続けたら、待つのをやめて案内する（積算はサーバーで続いている可能性がある。
// 中止は送らない）。打ち切りをやめた後も、つながらないまま画面が「実行中」で固まらないようにする
const CALCULATION_UNREACHABLE_MS = 10 * 60 * 1000;

function calculationWarningMessage(result: unknown): string | null {
    if (!result || typeof result !== 'object') return null;

    const taskResult = result as { status?: unknown; message?: unknown };
    if (taskResult.status !== 'warning') return null;

    return typeof taskResult.message === 'string' && taskResult.message.trim()
        ? taskResult.message
        : '積算は警告付きで完了しました。結果を確認して再計算してください。';
}

export default function Sidebar() {
    // ハイドレーションガード: SSR/CSR不一致によるinsertBeforeエラーを防止
    const [isHydrated, setIsHydrated] = useState(false);
    useEffect(() => { setIsHydrated(true); }, []);

    // モバイル開閉状態
    const [isMobileOpen, setIsMobileOpen] = useState(false);

    const [isAIAnalysisPanelOpen, setIsAIAnalysisPanelOpen] = useState(false);
    const [isCalculationModalOpen, setIsCalculationModalOpen] = useState(false);
    const [isMLITExportPanelOpen, setIsMLITExportPanelOpen] = useState(false);
    const [isAccuracyOpen, setIsAccuracyOpen] = useState(false);
    const [isDimensionOracleOpen, setIsDimensionOracleOpen] = useState(false);
    const [isApprovalOpen, setIsApprovalOpen] = useState(false);
    const [isVisionImportPanelOpen, setIsVisionImportPanelOpen] = useState(false);
    const [isCalcDetailPanelOpen, setIsCalcDetailPanelOpen] = useState(false);
    const [calculationResult, setCalculationResult] = useState<CalculationResult | null>(null);
    const [isCalculating, setIsCalculating] = useState(false);
    // S10: 実行中の積算タスクID（中止ボタンの到達先）
    const [calculatingTaskId, setCalculatingTaskId] = useState<string | null>(null);
    // U1: 積算の完了・失敗後に「次の一手」を再取得させる合図（値の変化だけに意味がある）
    const [readinessRefreshKey, setReadinessRefreshKey] = useState(0);
    const {
        currentProject,
        currentFloorId,
        setCurrentFloor,
        selectedMemberIds,
        showAllFloors,
        toggleShowAllFloors,
        importWizardOpen,
        importWizardDrawingId,
        openImportWizard,
        closeImportWizard,
    } = useProjectStore();


    // UX: Check if any member on the current floor has dirty geometry
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const hasDirtyMembers = currentFloor?.members.some(m => m.isDirty) ?? false;

    // Calculation progress state
    const [calculationProgress, setCalculationProgress] = useState(0);
    const [calculationMessage, setCalculationMessage] = useState('');

    const progressBarRef = useRef<HTMLDivElement>(null);

    // 階の追加・複製フォーム（2026-07-28 フェーズ1-1: RC多層階の入力）
    // storyHeight は階高（m）＝支保工が受け持つ高さ（2026-08-03 段階3-2）。
    // **空欄のまま作れる**。空欄は「未入力」で保存され、内訳書が「階高未設定」と警告する。
    // ここで既定値を入れてしまうと、根拠の無い階高区分の単価が黙って当たる
    const [floorForm, setFloorForm] = useState<
        { mode: 'add' | 'dup'; name: string; elevation: string; storyHeight: string } | null>(null);
    const [floorBusy, setFloorBusy] = useState(false);

    const _nextFloorDefaults = () => {
        const floors = currentProject?.floors ?? [];
        const maxElev = floors.length ? Math.max(...floors.map(f => f.elevation)) : 0;
        // 階高は既定値を入れない（elevation の差から推測しない・空欄＝未入力）
        return { name: `${floors.length + 1}F`, elevation: String(maxElev + 3), storyHeight: '' };
    };
    const openAddFloor = () => setFloorForm({ mode: 'add', ..._nextFloorDefaults() });
    const openDupFloor = () => {
        if (!currentFloorId) return;
        // 複製元の階高だけは引き継ぐ（基準階の展開では階高も同じことが多い）。
        // 未入力なら未入力のまま
        setFloorForm({
            mode: 'dup', ..._nextFloorDefaults(),
            storyHeight: currentFloor?.story_height != null ? String(currentFloor.story_height) : '',
        });
    };

    const submitFloorForm = async () => {
        if (!currentProject || !floorForm) return;
        const elevation = parseFloat(floorForm.elevation);
        const name = floorForm.name.trim();
        if (!name || Number.isNaN(elevation)) {
            toast.error('階名と高さ（m）を入力してください');
            return;
        }
        // 空欄は null（未入力）。数値として読めない文字列は 0 に丸めず弾く
        const rawHeight = floorForm.storyHeight.trim();
        const story_height = rawHeight === '' ? null : parseFloat(rawHeight);
        if (story_height !== null && !(story_height > 0)) {
            toast.error('階高（m）は正の数で入力してください（未入力にする場合は空欄）');
            return;
        }
        setFloorBusy(true);
        try {
            const { floorsApi } = await import('@/services/api');
            const created = floorForm.mode === 'add'
                ? await floorsApi.create(currentProject.id, { name, elevation, story_height })
                : await floorsApi.duplicate(currentFloorId!, { name, elevation, story_height });
            await useProjectStore.getState().fetchProject(currentProject.id);
            setCurrentFloor(created.id);
            setFloorForm(null);
            toast.success(floorForm.mode === 'add'
                ? `階「${created.name}」を追加しました`
                : `階「${created.name}」を作成しました（部材 ${created.member_count} 件を複製）`);
        } catch (e: any) {
            notifyApiError(e, { fallback: '階の操作に失敗しました' });
        } finally {
            setFloorBusy(false);
        }
    };

    const renameFloor = async () => {
        if (!currentProject || !currentFloorId || !currentFloor) return;
        const name = window.prompt('新しい階名を入力してください', currentFloor.name);
        if (!name || name.trim() === currentFloor.name) return;
        try {
            const { floorsApi } = await import('@/services/api');
            await floorsApi.update(currentFloorId, { name: name.trim() });
            await useProjectStore.getState().fetchProject(currentProject.id);
            toast.success(`階名を「${name.trim()}」に変更しました`);
        } catch (e: any) {
            notifyApiError(e, { fallback: '階名の変更に失敗しました' });
        }
    };

    // 階高の変更（2026-08-03 段階3-2）。
    // 入力せずに OK（空欄）を押せば **未入力に戻す**。これができないと
    // 間違って入れた階高のまま階高区分の単価が当たり続ける
    const editStoryHeight = async () => {
        if (!currentProject || !currentFloorId || !currentFloor) return;
        const current = currentFloor.story_height != null ? String(currentFloor.story_height) : '';
        const input = window.prompt(
            `「${currentFloor.name}」の階高（m）を入力してください。\n`
            + '支保工の階高区分の単価に使います（空欄で保存すると「未設定」に戻ります）。\n'
            + '※ 区分の刻みは暫定です。いま効いている刻みは内訳書プレビューの見出しに出ます',
            current);
        if (input === null) return;   // キャンセル
        const raw = input.trim();
        const story_height = raw === '' ? null : parseFloat(raw);
        if (story_height !== null && !(story_height > 0)) {
            toast.error('階高（m）は正の数で入力してください（未設定に戻すなら空欄）');
            return;
        }
        try {
            const { floorsApi } = await import('@/services/api');
            await floorsApi.update(currentFloorId, { story_height });
            await useProjectStore.getState().fetchProject(currentProject.id);
            toast.success(story_height === null
                ? `「${currentFloor.name}」の階高を未設定に戻しました`
                : `「${currentFloor.name}」の階高を ${story_height} m にしました`);
        } catch (e: any) {
            notifyApiError(e, { fallback: '階高の変更に失敗しました' });
        }
    };

    const deleteFloor = async () => {
        if (!currentProject || !currentFloorId || !currentFloor) return;
        const memberCount = currentFloor.members?.length ?? 0;
        if (!window.confirm(`階「${currentFloor.name}」を削除しますか？\n所属する部材 ${memberCount} 件も削除されます。`)) return;
        try {
            const { floorsApi } = await import('@/services/api');
            await floorsApi.remove(currentFloorId);
            await useProjectStore.getState().fetchProject(currentProject.id);
            const remaining = useProjectStore.getState().currentProject?.floors ?? [];
            if (remaining.length > 0) setCurrentFloor(remaining[0].id);
            toast.success(`階「${currentFloor.name}」を削除しました`);
        } catch (e: any) {
            notifyApiError(e, { fallback: '階の削除に失敗しました' });
        }
    };

    useEffect(() => {
        if (progressBarRef.current) {
            progressBarRef.current.style.width = `${calculationProgress}%`;
        }
    }, [calculationProgress]);

    // Phase 9: 承認状態
    //
    // 2026-08-03 段階4 是正: 旧実装はここで
    //   projectsApi.approve(id, { safety_factor: 1.0, comment: '最終確認完了' })
    // を即実行していた。安全率がコードに固定されていて画面から指定できず、
    // 失敗しても `toast.error('承認に失敗しました')` で理由を捨てていた。
    // 承認取消にいたっては UI が存在せず（api.ts の revokeApproval は
    // どこからも呼ばれていなかった）、**承認すると画面からは二度と
    // 編集可能状態に戻せなかった**。承認・取消・状態表示をモーダルに集約する。
    const isApproved = currentProject?.settings?.status === 'approved';

    const handleCalculate = async () => {
        if (!currentProject) return;
        // WS-F: 積算前ゲート — error（部材0件等）は実行不可・warning は確認の上で実行可
        if (!(await confirmReadinessGate(currentProject.id))) return;
        setIsCalculating(true);
        setCalculationProgress(0);
        setCalculationMessage('計算ジョブを初期化中...');

        // toast.promise は resolve を常に green success として描画するため、
        // COMPLETED + result.status=warning を区別できない。loading の同じIDを
        // success / warning / error の正しい色へ明示的に更新する。
        const calculationToastId = toast.loading('厳密積算を開始しました...');
        // 今の段と経過は、進捗の欄と、この通知の両方に出す（2026-11-11）。進捗の欄はサイドバーの下にあり、
        // 階や要確認の多い案件では画面の外へ押し出される（6 階の案件・1366×900 で実測。34 分の積算の間、
        // 見えていたのは「厳密積算を開始しました...」だけだった）。通知はいつも見える位置に出る
        let shownProgress = '';
        const showProgress = (text: string) => {
            setCalculationMessage(text);
            if (text === shownProgress) return;
            shownProgress = text;
            toast.loading(text, { id: calculationToastId });
        };

        // header 系統（/calculation/recalc = Celery で B幾何→A積算式が併走・スナップショット取得込み）に一本化。
        // 旧 Sidebar 独自経路は書込Aを実行せず特殊型枠が古い値のまま残り、SSE も localhost:8000 直結で
        // リモート利用時に必ず失敗していた（2026-07-28 監査 0-2）。
        const promise = (async () => {
            // axios 経由（素の fetch は 401→refresh→再送の自動リフレッシュ契約を迂回する）
            const { apiErrorStatus, calculationApi, spatialCalcApi } = await import('@/services/api');

            const startRes = await calculationApi.recalc(currentProject.id);
            const taskId = startRes.data?.task_id;
            if (!taskId) throw new Error('タスクIDが取得できませんでした');
            setCalculatingTaskId(taskId);

            showProgress('積算を実行中...');
            const startedAt = Date.now();
            // 画面側では打ち切らない（2026-11-11）。それまでは 35 分で中止していた（サーバの上限 30 分に
            // 合わせた値）。実務の構造図は 2 階ぶん 904 部材で 18 分 47 秒かかり、6 階ぶんは収まらない。
            // サーバの上限は実質なし（CALCULATION_TASK_TIME_LIMIT_SECONDS）にしたので、進んでいる限り待つ。
            // 進捗が変わらなくなった時だけ知らせる（CALCULATION_STALL_MS）。止めるのは「積算を中止」。
            let lastSignature = '';
            let lastChangeAt = Date.now();
            let completedTaskResult: unknown;
            let statusFailures = 0;
            let failingSince: number | null = null;
            for (;;) {
                await new Promise(resolve => setTimeout(resolve, 2000));
                let statusData;
                try {
                    statusData = await spatialCalcApi.getTaskStatus(taskId);
                    statusFailures = 0;
                    failingSince = null;
                } catch (e) {
                    // タスクが無くなった時は待っても戻らない
                    if (apiErrorStatus(e) === 404) throw new Error('積算の状況を確認できなくなりました。画面を更新して結果を確認してください');
                    // 一時的な通信断はリトライ。積算はサーバーで続いている。つながらない状態が長く続いたら、
                    // 画面を「実行中」のまま固めずに案内して終える（中止は送らない）
                    statusFailures += 1;
                    failingSince ??= Date.now();
                    if (Date.now() - failingSince > CALCULATION_UNREACHABLE_MS) {
                        throw new Error('積算の状況を確認できない状態が続いています。積算はサーバーで続いている可能性があります。接続を確かめてから、画面を更新して結果を確認してください');
                    }
                    if (statusFailures >= CALCULATION_STATUS_FAILURES_TO_SHOW) {
                        showProgress('サーバーに接続できません。接続が戻り次第、続きを確認します');
                    }
                    continue;
                }
                if (statusData.status === 'COMPLETED') {
                    completedTaskResult = statusData.result;
                    break;
                }
                if (statusData.status === 'FAILED') {
                    // S10: 人が中止した場合は失敗でなく中止として伝える
                    if (statusData.result?.status === 'cancelled') {
                        throw new Error('積算を中止しました');
                    }
                    throw new Error(taskFailureMessage(statusData, '積算に失敗しました'));
                }
                // 多階案件は数分〜数十分かかる。今どの段かと経過を出さないと「固まった」と誤解される
                const progress = (statusData.result ?? {}) as {
                    progress?: unknown; phase?: unknown; message?: unknown; ai_note?: unknown;
                };
                const signature = JSON.stringify([
                    statusData.status, progress.progress, progress.phase, progress.message, progress.ai_note]);
                if (signature !== lastSignature) {
                    lastSignature = signature;
                    lastChangeAt = Date.now();
                }
                const elapsedMin = Math.floor((Date.now() - startedAt) / 60000);
                const unchangedMs = Date.now() - lastChangeAt;
                if (unchangedMs > CALCULATION_STALL_MS) {
                    showProgress(
                        `進捗が ${Math.floor(unchangedMs / 60000)} 分間変わっていません。処理が止まっている可能性があります`
                        + '（このまま待つか、「積算を中止」で止められます）');
                } else {
                    const stage = typeof progress.message === 'string' && progress.message.trim()
                        ? progress.message : '積算を実行中...';
                    showProgress(elapsedMin >= 1 ? `${stage}（経過 ${elapsedMin} 分）` : stage);
                }
                const reported = typeof progress.progress === 'number' && Number.isFinite(progress.progress)
                    ? progress.progress : null;
                setCalculationProgress(prev => reported === null
                    ? Math.min(90, (prev || 0) + 5)
                    : Math.max(prev || 0, Math.min(99, reported)));
            }

            const warning = calculationWarningMessage(completedTaskResult);
            setCalculationMessage(warning ? '確認が必要です' : '完了');
            setCalculationProgress(100);

            // 完了タスクのwarningは、帳票GETの成否とは別の事実。帳票の再取得が
            // 一時的に失敗しても、警告本文を消したり案件再取得を省略したりしない。
            let reportError: unknown = null;
            try {
                const report = await calculationApi.get(currentProject.id);
                setCalculationResult(report.data);
            } catch (error) {
                reportError = error;
            }
            try {
                await useProjectStore.getState().fetchProject(currentProject.id);
            } catch (error) {
                // 成功完了では更新失敗を呼び出し側へ返す。warning完了では
                // warning通知を優先し、次回表示時の再取得へ委ねる。
                if (!reportError) reportError = error;
            }
            if (reportError && !warning) throw reportError;

            // warning は「積算成功」と同じ自動モーダルを開かない。B系統だけの
            // 数字を確定結果に見せず、toast の要再計算メッセージを先に読ませる。
            if (!warning) {
                setTimeout(() => setIsCalculationModalOpen(true), 500);
            }
            return completedTaskResult;
        })();

        try {
            const taskResult = await promise;
            const message = calculationWarningMessage(taskResult);
            if (message) {
                toast.warning(message, { id: calculationToastId });
            } else {
                toast.success('積算が完了しました', { id: calculationToastId });
            }
        } catch (error) {
            notifyApiError(error, { prefix: 'エラーが発生しました: ', fallback: '積算を完了できませんでした', id: calculationToastId });
        } finally {
            setIsCalculating(false);
            setCalculatingTaskId(null);
            setCalculationProgress(0);
            setCalculationMessage('');
            // U1: 次の一手（要再計算→積算実行 など）を最新状態へ
            setReadinessRefreshKey(k => k + 1);
        }
    };

    if (!currentProject) {
        return (
            <aside role="complementary" aria-label="サイドバー" className="sidebar w-64 border-r flex flex-col shrink-0">
                <div className="p-4 text-gray-400">
                    プロジェクトを選択してください
                </div>
            </aside>
        );
    }

    return (
        <>
            {/* モバイル用ハンバーガーボタン（md以上では非表示） */}
            <button
                onClick={() => setIsMobileOpen(prev => !prev)}
                aria-label={isMobileOpen ? 'サイドバーを閉じる' : 'サイドバーを開く'}
                aria-expanded={isMobileOpen}
                aria-controls="main-sidebar"
                className="md:hidden fixed top-14 left-2 z-40 p-2 bg-gray-800 border border-gray-700 rounded shadow-lg text-white"
            >
                {isMobileOpen ? (
                    <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
                ) : (
                    <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
                )}
            </button>

            {/* モバイル時オーバーレイ */}
            {isMobileOpen && (
                <div
                    className="md:hidden fixed inset-0 z-30 bg-black/50"
                    onClick={() => setIsMobileOpen(false)}
                    aria-hidden="true"
                />
            )}

        <aside
            id="main-sidebar"
            role="complementary"
            aria-label="プロジェクトナビゲーション"
            className={`sidebar border-r flex flex-col h-full shrink-0
                w-64
                md:relative md:translate-x-0 md:flex
                fixed top-0 left-0 z-40 transition-transform duration-300
                ${isMobileOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}
            `}
        >
            {/* プロジェクト名 */}
            <div className="p-4 border-b border-border">
                <h2 className="font-semibold truncate">{currentProject.name}</h2>
            </div>

            {/* U1: 次の一手ガイド（2026-08-10 操作簡素化）。
                「今なにをすべきか」を1つだけ大きく出す。判定はサーバ（readiness）。
                既存のヘッダーチップとは併存＝熟練者の直接操作を奪わない */}
            <NextActionGuide
                onRunCalculation={handleCalculate}
                onOpenImportWizard={openImportWizard}
                isCalculating={isCalculating}
                refreshKey={readinessRefreshKey}
            />

            {/* 階切替 */}
            <nav aria-label="階切替" className="p-2 border-b border-border">
                <div className="text-xs text-gray-400 mb-2">階</div>
                <div className="flex flex-wrap gap-1">
                    {currentProject.floors.map((floor) => (
                        <button
                            key={floor.id}
                            onClick={() => setCurrentFloor(floor.id)}
                            aria-label={`${floor.name}に切替`}
                            aria-current={floor.id === currentFloorId ? 'page' : undefined}
                            className={`px-3 py-1 text-sm rounded ${floor.id === currentFloorId
                                ? 'bg-primary text-white'
                                : 'bg-secondary hover:bg-border'
                                }`}
                        >
                            {floor.name}
                        </button>
                    ))}
                    <button
                        onClick={openAddFloor}
                        aria-label="階を追加"
                        title="階を追加"
                        className="px-3 py-1 text-sm rounded border border-dashed border-gray-500 text-gray-300 hover:bg-border"
                    >
                        ＋
                    </button>
                </div>
                <div className="flex gap-1 mt-1">
                    <button onClick={openDupFloor} title="表示中の階を複製して新しい階を作る"
                        className="flex-1 px-2 py-1 text-xs rounded bg-secondary hover:bg-border text-gray-300">
                        この階を複製
                    </button>
                    <button onClick={renameFloor} title="階名を変更"
                        className="px-2 py-1 text-xs rounded bg-secondary hover:bg-border text-gray-300">
                        ✎
                    </button>
                    <button onClick={editStoryHeight} title="階高（支保工の単価区分に使う）を変更"
                        className="px-2 py-1 text-xs rounded bg-secondary hover:bg-border text-gray-300">
                        階高
                    </button>
                    <button onClick={deleteFloor} title="表示中の階を削除"
                        className="px-2 py-1 text-xs rounded bg-secondary hover:bg-red-900 text-gray-300">
                        🗑
                    </button>
                </div>
                {/* 表示中の階の階高（2026-08-03 段階3-2）。
                    未設定なら黄色で出す＝内訳書を開くまで気づかない状態を作らない */}
                {currentFloor && (
                    <div className="mt-1 text-xs">
                        {currentFloor.story_height != null ? (
                            <span className="text-gray-400">
                                階高 {currentFloor.story_height} m
                            </span>
                        ) : (
                            <button
                                onClick={editStoryHeight}
                                title="階高を入力すると支保工の階高区分の単価が使えます"
                                className="text-amber-400 hover:text-amber-300 underline decoration-dotted"
                            >
                                階高未設定（支保工の区分が単価に効きません）
                            </button>
                        )}
                    </div>
                )}
                {floorForm && (
                    <div className="mt-2 p-2 rounded bg-secondary/60 border border-border space-y-1.5">
                        <div className="text-xs text-gray-300">
                            {floorForm.mode === 'add' ? '階を追加' : `「${currentFloor?.name}」を複製`}
                        </div>
                        <div className="flex gap-1">
                            <input
                                value={floorForm.name}
                                onChange={(e) => setFloorForm({ ...floorForm, name: e.target.value })}
                                placeholder="階名（例: 2F）"
                                className="w-20 px-2 py-1 text-xs bg-gray-800 border border-gray-600 rounded"
                            />
                            <input
                                value={floorForm.elevation}
                                onChange={(e) => setFloorForm({ ...floorForm, elevation: e.target.value })}
                                placeholder="高さm"
                                inputMode="decimal"
                                aria-label="階の基準高さ（m）"
                                className="w-16 px-2 py-1 text-xs bg-gray-800 border border-gray-600 rounded"
                            />
                            <span className="text-xs text-gray-500 self-center">m</span>
                        </div>
                        {/* 階高（支保工の階高区分・2026-08-03 段階3-2）。空欄可＝未入力のまま保存する */}
                        <div className="flex gap-1 items-center">
                            <span className="text-xs text-gray-400 w-10">階高</span>
                            <input
                                value={floorForm.storyHeight}
                                onChange={(e) => setFloorForm({ ...floorForm, storyHeight: e.target.value })}
                                placeholder="未入力可"
                                inputMode="decimal"
                                aria-label="階高（m）"
                                className="w-16 px-2 py-1 text-xs bg-gray-800 border border-gray-600 rounded"
                            />
                            <span className="text-xs text-gray-500 self-center">m</span>
                        </div>
                        <p className="text-[10px] leading-tight text-gray-400">
                            階高は支保工の単価区分（刻みは仮）に使います。
                            未入力のままでも作成できますが、内訳書に「階高未設定」と出ます
                            （標高の差から推測はしません）。
                        </p>
                        <div className="flex gap-1">
                            <button onClick={submitFloorForm} disabled={floorBusy}
                                className="flex-1 px-2 py-1 text-xs rounded bg-primary text-white disabled:opacity-50">
                                {floorBusy ? '作成中…' : '作成'}
                            </button>
                            <button onClick={() => setFloorForm(null)}
                                className="px-2 py-1 text-xs rounded bg-secondary hover:bg-border">
                                キャンセル
                            </button>
                        </div>
                    </div>
                )}
                <div className="mt-2 pt-2 border-t border-gray-700/50">
                    <button
                        onClick={toggleShowAllFloors}
                        aria-pressed={showAllFloors}
                        aria-label="全階層表示を切替"
                        className={`w-full px-3 py-1.5 text-xs font-medium rounded flex items-center justify-center gap-2 transition-colors ${showAllFloors
                            ? 'bg-cyan-600 text-white shadow-lg shadow-cyan-900/20'
                            : 'bg-secondary hover:bg-gray-700 text-gray-400'
                            }`}
                    >
                        <span>🏢</span> 全階層表示 (Global View)
                    </button>
                </div>
            </nav>

            {/* Phase 9: 警告リスト */}
            <div className="border-b border-zinc-700">
                <WarningList />
            </div>

            {/* 数値編集エディタ (Single Selection Only) */}
            {selectedMemberIds.length === 1 && (
                <MemberEditor memberId={selectedMemberIds[0]} />
            )}

            {/* 部材を追加（AIの拾い漏れを人間が補う経路）
                旧「Ghost Creation」(setCalculationMode を呼ぶだけのデッドボタン) と
                旧「Revive パネル」(DBに存在しない IGNORED 状態を待ち続ける死に機能・
                発動しても部分PUTで部材を原点へ飛ばす破壊バグ持ち) を撤去して置換 */}
            <div className="p-2 border-b border-gray-700">
                <div className="flex gap-1">
                    <select
                        id="add-member-type"
                        defaultValue="COL"
                        title="追加する部材の種別"
                        className="flex-1 bg-zinc-800 border border-zinc-600 rounded px-1 py-1.5 text-xs"
                    >
                        <option value="COL">柱</option>
                        <option value="GIR">大梁</option>
                        <option value="BEM">小梁</option>
                        <option value="WAL">壁</option>
                        <option value="SLB">スラブ</option>
                        <option value="FND">基礎</option>
                        <option value="FGB">地中梁</option>
                        {/* S8: 実案件（階段・ピット・土間等）で必要になった形状特異型。
                            バックエンドは対応済みでUIの選択肢だけが無かった */}
                        <option value="STR">階段</option>
                        <option value="PIT">ピット</option>
                        <option value="RWL">擁壁</option>
                        <option value="PAR">パラペット</option>
                        <option value="DOM">土間</option>
                        <option value="EVE">庇</option>
                        <option value="HRW">腰壁</option>
                        <option value="MIZ">溝型枠</option>
                        <option value="KMB">釜場型枠</option>
                        <option value="JTK">人通孔型枠</option>
                        <option value="YDS">床段差型枠</option>
                        <option value="LAS">ラス型枠</option>
                        <option value="UCH">打継止め型枠</option>
                        <option value="SUC">スラブ打継型枠</option>
                    </select>
                    <button
                        onClick={async () => {
                            if (!currentFloorId || !currentProject) {
                                toast.error('階を選択してください');
                                return;
                            }
                            const typeSel = document.getElementById('add-member-type') as HTMLSelectElement | null;
                            const type = typeSel?.value || 'COL';
                            try {
                                const { membersApi } = await import('@/services/api');
                                const count = (currentFloor?.members.filter(m => m.type === type).length || 0) + 1;
                                const res = await membersApi.create(currentFloorId, {
                                    type,
                                    name: `${type}-追加${count}`,
                                    pos_x: 0, pos_y: 0, pos_z: 0,
                                });
                                const created = res?.data;
                                await useProjectStore.getState().fetchProject(currentProject.id);
                                if (created?.id) {
                                    useProjectStore.getState().clearSelection();
                                    useProjectStore.getState().selectMember(created.id);
                                }
                                toast.success('部材を追加しました。一覧表で寸法・位置を入力してください');
                            } catch (e: unknown) {
                                notifyApiError(e, { fallback: '追加に失敗しました' });
                            }
                        }}
                        className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs font-bold transition-colors shadow-lg"
                        title="選択した種別の部材を追加し、一覧表で寸法・位置を入力する"
                    >
                        ＋追加
                    </button>
                </div>
            </div>

            {/* 通り芯エディタ */}
            {currentFloorId && <GridEditor />}

            {/* 部材一覧（min-h: 空きが無い時も見出し1行分は必ず確保＝半欠け表示を作らない。
                一覧はこのゾーン内でスクロールする＝パネル内スクロール原則） */}
            <div className="flex-1 min-h-10 overflow-y-auto p-2">
                <div className="text-xs text-gray-400 mb-2">
                    部材 ({currentFloor?.members.length || 0})
                </div>
                <div className="space-y-1">
                    {Object.entries(
                        currentFloor?.members.reduce((acc, member) => {
                            const type = member.type;
                            if (!acc[type]) acc[type] = [];
                            acc[type].push(member);
                            return acc;
                        }, {} as Record<string, typeof currentFloor.members>) || {}
                    ).sort(([typeA], [typeB]) => {
                        const order = ['COL', 'GIR', 'BEM', 'WAL', 'SLB', 'STR', 'FND', 'FGB', 'RWL', 'PAR', 'PIT', 'OTH'];
                        return order.indexOf(typeA) - order.indexOf(typeB);
                    }).map(([type, members]) => (
                        <MemberGroup
                            key={type}
                            type={type}
                            members={members}
                            selectedMemberIds={selectedMemberIds}
                        />
                    ))}
                </div>
            </div>

            {/* ショートカットヘルプ（U3: 1行化。縦3行が部材見出しの表示域を食っていた） */}
            <div className="px-2 py-1 border-t border-border text-[10px] text-gray-500 whitespace-nowrap overflow-hidden">
                1-9: 階切替 ／ Space: 2D/3D ／ M: 計測
            </div>

            {/* Calculation Progress Display - Professional UI */}
            <div className="p-2 border-t border-border flex flex-col gap-2">
                {isCalculating && (
                    <div className="bg-secondary/50 rounded-md p-3 border border-border animate-fade-in">
                        <div className="flex items-center justify-between text-xs text-gray-300 mb-2">
                            <span className="font-medium animate-pulse">{calculationMessage}</span>
                            <span className="font-mono">{calculationProgress}%</span>
                        </div>
                        <div className="w-full bg-gray-700 rounded-full h-1.5 overflow-hidden">
                            <div
                                ref={progressBarRef}
                                className="bg-primary h-full rounded-full transition-all duration-300 ease-out"
                            />
                        </div>
                        {/* S10: 走行中の積算を人が止められる出口（取込の中止と同じ cancelTask） */}
                        {calculatingTaskId && (
                            <button
                                onClick={async () => {
                                    const { spatialCalcApi } = await import('@/services/api');
                                    try {
                                        await spatialCalcApi.cancelTask(calculatingTaskId);
                                        // 終了検知はポーリング側が拾う（cancelled → 中止トースト）
                                    } catch (e) {
                                        notifyApiError(e, { fallback: '中止リクエストに失敗しました' });
                                    }
                                }}
                                className="mt-2 w-full text-xs py-1 rounded bg-rose-900/60 hover:bg-rose-800 text-rose-200 border border-rose-800"
                                aria-label="実行中の積算を中止"
                            >
                                ✕ 積算を中止
                            </button>
                        )}
                    </div>
                )}

                <button
                    onClick={handleCalculate}
                    disabled={isCalculating}
                    aria-label={isCalculating ? '積算を実行中' : hasDirtyMembers ? '厳密積算を再実行' : '厳密積算を実行'}
                    aria-busy={isCalculating}
                    className={`
                        w-full py-3 text-white rounded-md text-sm font-bold flex items-center justify-center gap-2
                        transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5
                        disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none disabled:shadow-none
                        ${hasDirtyMembers
                            ? 'bg-amber-600 hover:bg-amber-700 shadow-amber-900/20'
                            : 'bg-emerald-600 hover:bg-emerald-700 shadow-emerald-900/20'
                        }
                    `}
                >
                    {isCalculating ? (
                        <span className="animate-spin h-4 w-4 border-2 border-white border-t-transparent rounded-full"></span>
                    ) : (
                        <span className="text-lg">📐</span>
                    )}
                    <span>
                        {isCalculating ? '積算を実行中...' : hasDirtyMembers ? '厳密積算を実行 (再計算)' : '厳密積算を実行'}
                    </span>
                </button>

                {/* 機能ボタングリッド */}
                <div className="grid grid-cols-2 gap-2 mt-2">
                    <button
                        onClick={() => setIsAIAnalysisPanelOpen(true)}
                        aria-label="AI窓口を開く"
                        className="py-2 px-3 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-indigo-900/20"
                    >
                        <span>🤖</span> AI窓口
                    </button>
                    <button
                        onClick={() => setIsCalcDetailPanelOpen(true)}
                        aria-label="計算詳細を開く"
                        className="py-2 px-3 bg-purple-600 hover:bg-purple-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-purple-900/20"
                    >
                        <span>📊</span> 計算詳細
                    </button>
                    <button
                        onClick={() => openImportWizard()}
                        aria-label="図面ファイル取込を開く（JWW・PDF・画像・DXF）"
                        className="col-span-2 py-2 px-3 bg-emerald-600 hover:bg-emerald-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-emerald-900/20 font-bold"
                    >
                        <span>📚</span> 図面ファイル取込（JWW・PDF・画像・DXF）
                    </button>
                    <button
                        onClick={() => setIsApprovalOpen(true)}
                        aria-label={isApproved
                            ? '承認済み（取り消して編集できるようにする）'
                            : 'プロジェクトを承認して確定する'}
                        title={isApproved
                            ? '確定済みです。編集するには承認を取り消してください'
                            : '安全率を指定して確定します'}
                        className={`col-span-2 py-2 px-3 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg ${isApproved
                            ? 'bg-amber-600 hover:bg-amber-500 shadow-amber-900/20'
                            : 'bg-green-600 hover:bg-green-500 shadow-green-900/20'
                            }`}
                    >
                        <span>{isApproved ? '🔒' : '📋'}</span>
                        {isApproved ? '承認済み（取消）' : '承認して確定'}
                    </button>
                </div>

                {/* U3（2026-08-10）: たまの操作は「詳細」へ畳む（admin 🤖AIタブと同じ流儀）。
                    日常（取込・積算・AI窓口・計算詳細・承認）を前面に残し、
                    従来方式・照合・官公庁は展開しないと見えない＝誤操作と情報過多を減らす。
                    誤操作ガード自体（確認ダイアログ・承認凍結・監査）は一切変えない */}
                <details
                    className="mt-1 mb-1 group"
                    onToggle={(e) => {
                        // summary が最下端にあると、展開してもパネルが viewport 外に出て
                        // 「押したのに何も起きない」ように見える（視覚検証 2026-08-10 指摘#2）
                        const el = e.currentTarget;
                        if (el.open) requestAnimationFrame(() =>
                            el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
                    }}
                >
                    <summary className="cursor-pointer list-none text-xs text-gray-500 hover:text-gray-300 py-1 px-1 flex items-center gap-1.5 transition-colors">
                        <span aria-hidden="true" className="inline-block transition-transform group-open:rotate-90">▸</span>
                        <span aria-hidden="true">⚙</span> 詳細な操作（従来方式・照合・官公庁）
                    </summary>
                    <div className="grid grid-cols-2 gap-2 mt-1">
                        <button
                            onClick={() => setIsVisionImportPanelOpen(true)}
                            aria-label="AI Vision Import（1頁ずつ）を開く"
                            className="col-span-2 py-1.5 px-3 bg-secondary hover:bg-accent border border-input text-secondary-foreground rounded text-xs flex items-center justify-center gap-1.5 transition-colors"
                        >
                            <span>👁️</span> 1頁ずつ取り込む（従来方式）
                        </button>
                        <button
                            onClick={() => setIsMLITExportPanelOpen(true)}
                            aria-label="官公庁帳票パネルを開く"
                            className="py-2 px-3 bg-secondary hover:bg-border text-gray-200 rounded text-xs flex items-center justify-center gap-1.5 transition-colors border border-input"
                        >
                            <span>🏛️</span> 官公庁帳票
                        </button>
                        <button
                            onClick={() => setIsAccuracyOpen(true)}
                            aria-label="実績と照合（±3%判定）"
                            title="過去の拾い実績と比べて ±3% 判定"
                            className="py-2 px-3 bg-secondary hover:bg-border text-gray-200 rounded text-xs flex items-center justify-center gap-1.5 transition-colors border border-input"
                        >
                            <span>📐</span> 実績照合
                        </button>
                        <button
                            onClick={() => setIsDimensionOracleOpen(true)}
                            aria-label="CAD原図と寸法照合（誤読候補の検出）"
                            title="CAD原図（JWW/DXF）の寸法文字と入力済み通り芯を突き合わせ、読み違いの候補を挙げる"
                            className="col-span-2 py-2 px-3 bg-secondary hover:bg-border text-gray-200 rounded text-xs flex items-center justify-center gap-1.5 transition-colors border border-input"
                        >
                            <span>📏</span> 寸法照合
                        </button>
                    </div>
                </details>
            </div>

            {/* モーダル群: ハイドレーション後のみ描画。
                body へ portal で出す: aside 自身が transform（モバイル開閉の
                translate-x）を持つため、ここに直接置くと fixed の基準が
                ビューポートでなく aside になり、全モーダルがサイドバー幅
                （約220px）の左上に潰れて表示される（2026-08-06 視覚検証で実測） */}
            {isHydrated && createPortal(
                <>
                    {isAIAnalysisPanelOpen && (
                        <AIAnalysisPanel
                            onClose={() => setIsAIAnalysisPanelOpen(false)}
                        />
                    )}

                    {isAccuracyOpen && (
                        <AccuracyCheckModal onClose={() => setIsAccuracyOpen(false)} />
                    )}

                    {isDimensionOracleOpen && (
                        <DimensionOracleModal onClose={() => setIsDimensionOracleOpen(false)} />
                    )}

                    {isApprovalOpen && (
                        <ApprovalModal onClose={() => setIsApprovalOpen(false)} />
                    )}
                    {isMLITExportPanelOpen && (
                        <MLITExportPanel
                            onClose={() => setIsMLITExportPanelOpen(false)}
                        />
                    )}

                    {isCalcDetailPanelOpen && (
                        <CalculationDetailPanel
                            onClose={() => setIsCalcDetailPanelOpen(false)}
                        />
                    )}

                    {isVisionImportPanelOpen && (
                        <AIVisionImportPanel
                            onClose={() => setIsVisionImportPanelOpen(false)}
                        />
                    )}

                    {importWizardOpen && (
                        <ImportWizard
                            initialDrawingId={importWizardDrawingId}
                            onClose={closeImportWizard}
                        />
                    )}

                    <CalculationModal
                        isOpen={isCalculationModalOpen}
                        onClose={() => setIsCalculationModalOpen(false)}
                        result={calculationResult}
                        isLoading={isCalculating}
                        progress={isCalculating ? {
                            current: Math.round((calculationProgress / 100) * (currentFloor?.members.length || 0)),
                            total: currentFloor?.members.length || 0,
                            percent: calculationProgress,
                            memberName: calculationMessage,
                        } : null}
                    />
                </>,
                document.body,
            )}
        </aside>
        </>
    );
}
