/**
 * プロジェクト詳細ページ
 * 左サイドバー + 中央キャンバス + 右プロパティパネル
 */
'use client';

import { notifyApiError } from '@/constants/errorMessages';
import { use, useState, useEffect, useRef } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { Canvas2D } from '@/components/Canvas2D';
import { Canvas3D } from '@/components/Canvas3D';
import Sidebar from '@/components/Sidebar';
import { PropertyPanel } from '@/components/PropertyPanel';
import { SpreadsheetPanel } from '@/components/SpreadsheetPanel';
import { MLITExportPanel } from '@/components/MLITExportPanel';
import { ErrorModal } from '@/components/ErrorModal';
import { CalculationModal } from '@/components/CalculationModal';
import { HistoryControl } from '@/components/HistoryControl';
import { useProjectStore } from '@/store/useProjectStore';
import { useAuthStore } from '@/store/useAuthStore';
import { projectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ReadinessChips } from '@/features/readiness/ReadinessChips';
import { EmptyProjectGuide } from '@/features/readiness/EmptyProjectGuide';
import { CalculationSettingsDialog } from '@/features/calculation-settings/CalculationSettingsDialog';
import { WatchDialog } from '@/features/watch/WatchDialog';
import { integrityMessage } from '@/features/watch/integrity';
import { WallQuestionsDialog } from '@/features/wall-questions/WallQuestionsDialog';
import { QuestionListDialog } from '@/features/question-list/QuestionListDialog';
import { WorkZoneDialog } from '@/features/work-zone/WorkZoneDialog';
import { useUndoRedo, useUnsavedGuard } from '@/hooks/useUndoRedo';
import { SaveStatusIndicator } from '@/components/SaveStatusIndicator';
import { MemberConflictDialog } from '@/components/MemberConflictDialog';
import { useProjectLoading } from '@/hooks/useProjectLoading';
import { useCalculation } from '@/hooks/useCalculation';
import { membersApi, spatialCalcApi } from '@/services/api';

interface ProjectPageProps {
    params: Promise<{ id: string }>;
}

export default function ProjectPage({ params }: ProjectPageProps) {
    const { id: projectId } = use(params);
    const [isHydrated, setIsHydrated] = useState(false);
    useEffect(() => { setIsHydrated(true); }, []);

    // WS-C: リロード後もAI取込タスクの追跡を復帰する。
    // S10: sessionStorage が空でも（別タブ・別ブラウザ）サーバの走行中タスクから復帰
    useEffect(() => { void importTaskWatcher.resume(projectId); }, [projectId]);
    const activeImportTask = useProjectStore(s => s.activeImportTask);
    const isTableFocused = useProjectStore(s => s.isTableFocused);

    // 「その他」メニュー（2026-08-12）。外側クリックと Esc で閉じる。
    // <details> は既定だと押した項目の実行後も開いたままで、画面を覆い続ける
    const toolsMenuRef = useRef<HTMLDetailsElement | null>(null);
    useEffect(() => {
        const close = () => { if (toolsMenuRef.current) toolsMenuRef.current.open = false; };
        const onDown = (e: MouseEvent) => {
            const el = toolsMenuRef.current;
            if (el?.open && !el.contains(e.target as Node)) close();
        };
        const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
        };
    }, []);

    const [isCalculationModalOpen, setCalculationModalOpen] = useState(false);
    const [exportProjectId, setExportProjectId] = useState<string | null>(null);

    const {
        currentProject, currentFloorId, viewMode, isMeasurementMode, drawMode, setDrawMode,
        toggleViewMode, setMeasurementMode, setFloorMembers,
    } = useProjectStore();
    const setCalculationSettingsOpen = useProjectStore(s => s.setCalculationSettingsOpen);
    const setWallQuestionsOpen = useProjectStore(s => s.setWallQuestionsOpen);
    const setQuestionListOpen = useProjectStore(s => s.setQuestionListOpen);
    const setWorkZoneOpen = useProjectStore(s => s.setWorkZoneOpen);
    const setWatchOpen = useProjectStore(s => s.setWatchOpen);
    const { logout, user, isLoading: authLoading } = useAuthStore();
    const restriction = projectEditRestriction(user?.role, authLoading);
    const calculationBlock = restriction ?? (currentProject?.settings?.status === 'approved'
        ? '承認済みのため再計算できません。' : null);
    const projectReady = currentProject?.id === projectId;
    const next = useProjectStore(s => s.nextStep?.projectId === projectId ? s.nextStep.action : null);
    // 積算準備の「出力できる」は承認の判定ではない。帳票の確認先だけを案内する。
    const guidance = restriction ?? (currentProject?.settings?.status === 'approved'
        ? '承認済みの案件と帳票を確認する'
        : next?.target === 'export'
            ? currentProject?.calculation_stale_at ? null : '帳票の内容を確認する'
            : next?.label_ja);

    const openCalculationSettings = () => {
        if (toolsMenuRef.current) toolsMenuRef.current.open = false;
        setCalculationSettingsOpen(true);
    };
    const openWallQuestions = () => {
        if (toolsMenuRef.current) toolsMenuRef.current.open = false;
        setWallQuestionsOpen(true);
    };
    const openQuestionList = () => {
        if (!projectReady) return;
        if (toolsMenuRef.current) toolsMenuRef.current.open = false;
        setQuestionListOpen(true);
    };
    const openWorkZone = () => {
        if (toolsMenuRef.current) toolsMenuRef.current.open = false;
        setWorkZoneOpen(true);
    };

    // データ読み込み（プロジェクト + 部材）
    useProjectLoading({ projectId });
    // キーボードショートカット (Ctrl+Z/Y)
    useUndoRedo();
    // 未送信の入力がある間にタブを閉じたら警告する
    useUnsavedGuard();
    // 積算ロジック（SSE + フォールバック）
    const {
        isCalculating, calculationResult, calculationProgress,
        calculationMode, handleCalculate, handleModeChange,
    } = useCalculation({ projectId: currentProject?.id });

    const calculationDisabled = !projectReady || isCalculating || !!calculationBlock;
    const onCalculateClick = async () => {
        if (calculationDisabled) return;
        setCalculationModalOpen(true);
        await handleCalculate();
    };

    const handleNudge = async () => {
        if (!currentProject) return;
        if (!window.confirm('通り芯から10mm以内の部材を吸着させますか？\nこの操作は元に戻せません。')) return;
        const toastId = toast.loading('補正中...');
        try {
            const res = await spatialCalcApi.applyNudge(currentProject.id);
            toast.dismiss(toastId);
            toast.success(`補正完了: ${res.snapped_count}個の部材をスナップしました`);
            if (currentFloorId) {
                const membersRes = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, membersRes.data.members);
            }
        } catch (e) {
            notifyApiError(e, { fallback: '補正に失敗しました', id: toastId });
        }
    };

    const handleValidate = async () => {
        if (!currentProject) return;
        const toastId = toast.loading('整合性検証中...');
        try {
            const res = await spatialCalcApi.validate(currentProject.id);
            toast.dismiss(toastId);
            // 見張りの結果を読む（2026-11-28・決定 15 の ④）。流せなかった見張りがあれば「正常」と言わない
            const result = integrityMessage(res);
            toast[result.level](result.message, result.showWatch
                ? { action: { label: '見張りで見る', onClick: () => setWatchOpen(true) }, duration: 12000 }
                : undefined);
            if (currentFloorId) {
                const membersRes = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, membersRes.data.members);
            }
        } catch (e) {
            notifyApiError(e, { fallback: '検証に失敗しました', id: toastId });
        }
    };

    return (
        <div className="h-screen flex flex-col">
            {/* WS-C: AI取込の進捗（右下浮遊・パネルを閉じても追跡が見える） */}
            {activeImportTask && <ImportProgressCard floating />}
            <MemberConflictDialog />
            <header className="h-12 bg-card border-b border-border flex items-center px-2 gap-2 2xl:px-4 2xl:gap-4">
                <Link href="/projects" className="hover:opacity-80 transition-opacity">
                    <h1 className="whitespace-nowrap font-semibold text-lg tracking-tight">
                        <span className="text-blue-500">型枠</span>積算CAD
                    </h1>
                </Link>

                <div className="h-6 w-px bg-border mx-1 2xl:mx-2" />
                <HistoryControl />

                <div className="flex min-w-0 flex-1 items-center gap-2 2xl:gap-3">
                    <div className="flex min-w-0 flex-1 items-center gap-2 text-sm text-muted-foreground">
                        <div className="min-w-0">
                            <div className="truncate" title={projectReady ? currentProject.name : undefined}>{projectReady ? currentProject.name : '読込中…'}</div>
                            {projectReady && guidance && (
                                <div className="hidden truncate text-xs text-sky-200 xl:block" title={guidance}>
                                    {!restriction && <span className="sr-only 2xl:not-sr-only">次にすること　</span>}{guidance}
                                </div>
                            )}
                        </div>
                        {/* 拾いの基準（2026-08-10 P0）。この画面の数量がどちらの図面由来かを常時明示。
                            ヘッダーは 1440px で満杯（4-6 の実測）のため最小の文字数に留める */}
                        {projectReady && (
                            <span
                                title={currentProject.quantity_basis === 'shop'
                                    ? '施工図から拾う現場（職人への指示用の数量）'
                                    : '設計図（構造寸法）から拾う現場（組への見積用の数量）'}
                                className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-medium border ${currentProject.quantity_basis === 'shop'
                                    ? 'bg-amber-900/60 text-amber-300 border-amber-700'
                                    : 'bg-secondary text-muted-foreground border-border'}`}
                            >
                                {currentProject.quantity_basis === 'shop' ? '施工図拾い' : '設計図拾い'}
                            </span>
                        )}
                    </div>
                    {/* WS-F: 積算準備チェック（足りない物を常時可視化） */}
                    {projectReady && <ReadinessChips />}
                    <Link href={`/projects/${projectId}/review`}
                        className="shrink-0 rounded border border-emerald-700 bg-emerald-950/60 px-2 py-1 text-xs text-emerald-200 hover:bg-emerald-900/60">
                        読取確認
                    </Link>
                    {/* 4-6「要再計算」バッジはここ（ヘッダー）に置かない。
                        1440px でも既にチップと右側の操作ボタン群で埋まっており、
                        足すと重なって読めなくなることを視覚検証で実測した。
                        バッジは **数量が表示されている場所の隣**（型枠総面積の右・
                        components/spreadsheet/CalculationSummaryPanel）に置く。
                        古いのはその数字であり、出力ボタンもそこに並んでいる。
                        ヘッダー側は積算準備チェックの警告1件として出る */}
                </div>

                <div className="flex shrink-0 items-center gap-2 2xl:gap-3">
                    {/* よく使う質問・積算・出力・自動保存は一列に保つ。補助操作は「その他」へ。 */}
                    {projectReady && (
                        <button type="button" onClick={openQuestionList}
                            className="shrink-0 rounded border border-sky-600 px-3 py-1.5 text-sm text-sky-100 hover:bg-sky-900">
                            {currentProject.reading_v2_pilot || currentProject.reading_v2_saved ? '開発用の確認事項' : '質問の一覧'}
                        </button>
                    )}
                    <button onClick={onCalculateClick} disabled={calculationDisabled}
                        title={calculationBlock ?? (isCalculating
                            ? '積算を実行中です'
                            : '公共建築数量積算基準に基づく型枠積算を実行')}
                        aria-label={isCalculating ? '積算中' : '積算を実行'}
                        aria-disabled={calculationDisabled}
                        className={`px-4 py-1.5 text-sm font-medium rounded shadow-sm flex items-center gap-2 transition-all active:scale-95
                            ${calculationDisabled
                                ? 'bg-gray-400 cursor-not-allowed opacity-50'
                                : 'bg-green-600 hover:bg-green-500 text-white'}`}>
                        <span aria-hidden="true">📊</span> {isCalculating ? '積算中' : '積算実行'}
                    </button>

                    <button type="button" onClick={() => setExportProjectId(projectId)} disabled={!projectReady || isCalculating}
                        title={isCalculating ? '積算が終わってから出力できます' : '数量表Excel・計算根拠書PDF・社内内訳書・官公庁様式'}
                        aria-label="帳票を出力" aria-haspopup="dialog"
                        className="px-3 py-1.5 text-sm font-medium bg-indigo-600 hover:bg-indigo-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95 disabled:opacity-50">
                        <span aria-hidden="true">↓</span> 出力
                    </button>

                    {/* 編集はセル/パネル単位で即時にサーバ保存される（旧「保存」ボタンは
                        onClick が無い死にボタンだったため、誤解を生まない状態表示に置換） */}
                    <SaveStatusIndicator />

                    <div className="h-6 w-px bg-border mx-1" />

                    {/* たまに使う操作。<details> は Sidebar の「詳細な操作」と同じ流儀 */}
                    <details className="relative group" ref={toolsMenuRef}>
                        {/* 開いている間の配色を明示する（2026-08-12 視覚検証で実測）。
                            hover:bg-accent（琥珀）が開状態でも残り、文字色は据え置きのため
                            コントラストが 6.47:1 → 1.19:1 に落ちてラベルが読めなくなっていた。
                            開いた時は文字を暗くして琥珀の上でも読めるようにする */}
                        <summary className="list-none cursor-pointer px-3 py-1.5 text-xs font-medium
                                            bg-secondary border border-input text-secondary-foreground rounded
                                            hover:bg-accent hover:text-white
                                            group-open:bg-accent group-open:text-zinc-900 group-open:font-bold
                                            transition-colors flex items-center gap-1.5"
                                 aria-label="その他の操作">
                            <span aria-hidden="true">⋯</span> その他
                        </summary>
                        <div className="absolute right-0 top-full mt-1 z-50 w-56 p-2 rounded border border-border
                                        bg-card shadow-xl flex flex-col gap-1">
                            <button onClick={toggleViewMode}
                                title={viewMode === '2d' ? '3Dビューに切り替え' : '2Dビューに切り替え'}
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                {viewMode === '2d' ? '🧊 3D表示に切り替える' : '🗺 2D表示に切り替える'}
                            </button>

                            <div className="h-px bg-border my-1" />
                            <div className="px-2 text-[10px] text-muted-foreground">この案件の数え方</div>
                            {/* 質問の一覧（C4・2026-11-22）。今ある確かめの結果を聞く順（建物の条件 → … → 承認と帳票）に並べる */}
                            <button onClick={openQuestionList} disabled={!projectReady}
                                title="建物の条件・通り芯・図面の割り当て・部材リスト・伏図・積算・承認の順に、答えが要る問いを並べる"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                📋 質問の一覧（聞く順）
                            </button>
                            {/* 工区（板 T-K0・2026-11-29）。施工業者が分かれる現場で、拾う範囲（工区）と境の通り芯を決める */}
                            <button onClick={openWorkZone}
                                title="施工業者が分かれる現場で、境の通り芯と拾う工区（どちらか・両方）を決める"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                🗂 拾う工区（施工の範囲）
                            </button>
                            {/* 積算の設定（2026-11-11）。既定は基準どおり。建物の条件で変わる扱いだけ選ぶ */}
                            <button onClick={openCalculationSettings}
                                title="構造の種類・同じ種類の部材が交わる所・基礎梁と柱の取り合い・別の階の部材との重なりを選ぶ"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                ⚙ 積算の設定を変える
                            </button>
                            {/* 壁の質問（C4・2026-11-21）。区間ごとに壁の種類と腰壁・垂壁の高さを答える */}
                            <button onClick={openWallQuestions}
                                title="壁の区間ごとに、全高・腰壁・垂壁と高さを答える（軸組図の下書きを推奨として添える）"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                🧱 壁の質問に答える（区間ごと）
                            </button>

                            <div className="h-px bg-border my-1" />
                            <div className="px-2 text-[10px] text-muted-foreground">図面をさわる</div>

                            <button onClick={handleNudge} title="通り芯に吸着 (10mm以内の部材を自動補正)"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                🧲 通り芯にぴったり合わせる（吸着）
                            </button>
                            <button onClick={handleValidate} title="梁の両端の支え・柱の上下・大梁と基礎梁の架かり方を見張りで確かめる"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors">
                                🛡️ 支えの過不足をしらべる（整合性の検証）
                            </button>
                            <button onClick={() => setMeasurementMode(!isMeasurementMode)}
                                aria-pressed={isMeasurementMode}
                                title={isMeasurementMode ? '計測モードを終了' : '2点間の距離を計測'}
                                className={`w-full text-left px-2 py-1.5 text-xs rounded transition-colors
                                    ${isMeasurementMode ? 'bg-blue-600 text-white' : 'hover:bg-accent'}`}>
                                📏 長さをはかる{isMeasurementMode ? '（終了する）' : ''}
                            </button>
                            <div className={`flex items-center gap-1 px-2 py-1.5 rounded transition-colors
                                ${drawMode ? 'bg-blue-600/20' : ''}`}>
                                <button onClick={() => setDrawMode(drawMode ? null : 'WAL')}
                                    aria-pressed={!!drawMode}
                                    title={drawMode ? '作図モードを終了' : 'キャンバス上のドラッグで部材を作成'}
                                    className="text-xs flex-1 text-left">
                                    ✏️ 図面に部材をかき足す{drawMode ? '（終了する）' : ''}
                                </button>
                                {drawMode && (
                                    <select
                                        value={drawMode}
                                        onChange={(e) => setDrawMode(e.target.value)}
                                        title="作図する部材の種類"
                                        className="text-xs bg-gray-800 border border-gray-600 rounded px-1 py-0.5"
                                    >
                                        <option value="WAL">壁</option>
                                        <option value="COL">柱</option>
                                        <option value="GIR">大梁</option>
                                        <option value="BEM">小梁</option>
                                        <option value="SLB">スラブ</option>
                                        <option value="FND">基礎</option>
                                    </select>
                                )}
                            </div>

                            <div className="h-px bg-border my-1" />
                            <div className="px-2 text-[10px] text-muted-foreground truncate" title={user?.email}>
                                {user?.email}
                            </div>
                            <button onClick={() => logout()} title="アカウントからログアウト"
                                className="w-full text-left px-2 py-1.5 text-xs rounded hover:bg-accent transition-colors text-rose-300">
                                🚪 ログアウト
                            </button>
                        </div>
                    </details>
                </div>
            </header>

            <div className="flex-1 flex overflow-hidden">
                <Sidebar />

                <main className="flex-1 min-w-0 relative bg-background/50 flex flex-col">
                    {/* 図面（2D/3D）。表を主役にしている間は隠す（2026-08-12 UX検査）。
                        実案件は 49〜785 部材あり、画面下部の帯で3〜4行ずつ見る形は
                        Excel と紙に慣れた利用者の検算作業に耐えない。
                        アンマウントせず hidden にする＝ズーム位置や選択状態を失わずに戻れる */}
                    <div className={`flex-1 relative ${isTableFocused ? 'hidden' : ''}`}>
                        {viewMode === '2d' && <Canvas2D />}
                        {viewMode === '3d' && <Canvas3D />}

                        {isHydrated && <EmptyProjectGuide />}

                        {isMeasurementMode && (
                            <div className="absolute top-4 left-4 bg-black/70 text-white px-3 py-1 rounded text-sm pointer-events-none">
                                計測モード: 始点と終点をクリック
                            </div>
                        )}
                        {drawMode && (
                            <div className="absolute top-4 left-4 bg-black/70 text-white px-3 py-1 rounded text-sm pointer-events-none">
                                作図モード: ドラッグした範囲に部材を作成します
                            </div>
                        )}
                    </div>

                    <div className={`border-t border-border ${isTableFocused
                        ? 'flex-1 min-h-0'                       // 表が主役: 残り全部を使う
                        // 28px は操作の帯を常に 3 段で描く分（選択で段数を変えないため）。表の本体を縮めない
                        : 'min-h-[188px] h-[calc(28%+28px)] md:h-[calc(35%+28px)]'}`}>
                        {/* 表を広げている間のプロパティ欄は表の横（操作の帯の下）に置く。
                            ここで幅を占めると帯が折り返して表が動き、別の部材へ保存された（2026-11-06） */}
                        <SpreadsheetPanel sidePanel={isTableFocused ? <PropertyPanel /> : null} />
                    </div>

                    {isHydrated && projectReady && exportProjectId === projectId && (
                        <MLITExportPanel onClose={() => setExportProjectId(null)} />
                    )}
                </main>

                {!isTableFocused && <PropertyPanel />}
            </div>

            {isHydrated && (
                <CalculationModal
                    isOpen={isCalculationModalOpen}
                    onClose={() => setCalculationModalOpen(false)}
                    result={calculationResult}
                    isLoading={isCalculating}
                    progress={calculationProgress}
                    currentMode={calculationMode}
                    onModeChange={handleModeChange}
                />
            )}

            {/* 積算の設定（ヘッダーの「その他」・積算準備・次の一手から開く。開閉はストア） */}
            {isHydrated && <CalculationSettingsDialog />}
            {isHydrated && projectReady && <WatchDialog />}
            {isHydrated && <WallQuestionsDialog />}
            {isHydrated && projectReady && <QuestionListDialog onRunCalculation={() => { void onCalculateClick(); }} />}
            {isHydrated && <WorkZoneDialog />}

            {/* エラーモーダル（ストアの error state を監視） */}
            <ErrorModal />
        </div>
    );
}
