/**
 * 質問の一覧（C4・2026-11-22・優先表「質問の一覧が上流順に出る」）
 *
 * 今ある検査（積算準備・確定前の確認・見張り・壁の質問・頁の確かめ）の結果を、聞く順の 7 段
 * （建物の条件 → 通り芯 → 図面の割り当て → 部材リスト → 伏図の読取確認 → 積算と要確認 → 承認と帳票）で 1 本に並べる。
 * - 表は `GET /api/projects/{id}/questions`（読むだけ。新しい判定はしない）。ここでは答えない
 * - 案件内の入力画面から戻ったら、行と絞り込みを保ってサーバーの結果を読み直す
 * - 推奨の答えが無い問いは「推奨なし」と出す（推奨を作るのは後の段）
 *
 * ヘッダーと「その他」から開く。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { questionListApi, type QuestionList, type QuestionRow } from '@/services/api';
import { useProjectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { useProjectStore, type QuestionVisit } from '@/store/useProjectStore';
import { ApprovalModal } from '@/components/ApprovalModal';
import { FloorHeightQuestion, ReadinessQuestion } from './QuestionTasks';
import { ReadingV2Confirmation } from './ReadingV2Confirmation';
import { ReadingV2View } from '@/features/reading-v2/ReadingV2View';
import { SavedReadingPanel } from '@/features/reading-v2/SavedReadingPanel';
import { readingV2ViewApi, type Summary } from '@/features/reading-v2/readingV2ViewApi';
import {
    FILTER_LABELS, OPEN_LABELS, STATE_LABELS, amountText, groupByStage, isOpen,
    type QuestionFilter,
} from './questionListModel';

export const QuestionListDialog: React.FC<{ onRunCalculation?: () => void }> = ({ onRunCalculation }) => {
    const projectId = useProjectStore(s => s.currentProject?.id);
    // 入力画面を開いている間も、この案件の戻り先だけを保持する。
    return projectId ? <QuestionFlow key={projectId} projectId={projectId} onRunCalculation={onRunCalculation} /> : null;
};

type FlowProps = { projectId: string; onRunCalculation?: () => void };

function QuestionFlow({ projectId, onRunCalculation }: FlowProps) {
    const open = useProjectStore(s => s.questionListOpen);
    const setOpen = useProjectStore(s => s.setQuestionListOpen);
    const visit = useProjectStore(s => s.questionVisit);
    const watchOpen = useProjectStore(s => s.watchOpen);
    const close = useCallback(() => {
        if (useProjectStore.getState().currentProject?.id === projectId) setOpen(false, null);
    }, [projectId, setOpen]);
    const resume = useCallback(() => {
        if (useProjectStore.getState().currentProject?.id === projectId) setOpen(true);
    }, [projectId, setOpen]);

    const go = (row: QuestionRow, filter: QuestionFilter) => {
        const state = useProjectStore.getState();
        if (state.currentProject?.id !== projectId) return;
        // 読取確認は別ページ。同じ案件に戻ったら一覧と絞り込みを再開する。
        if (row.target === 'reading_review') return setOpen(true, { row, filter });
        if (row.target === 'calculate') { onRunCalculation?.(); close(); return; }
        if (row.target === 'work_zone') state.setWorkZoneOpen(true);
        if (row.target === 'calculation_settings') state.setCalculationSettingsOpen(true);
        if (row.target === 'watch') state.setWatchOpen(true, row.target_key);
        if (row.target === 'wall_questions') state.setWallQuestionsOpen(true);
        if (row.target === 'import_wizard') {
            if (state.currentProject.settings?.status === 'approved') return;
            const next = state.nextStep?.projectId === projectId ? state.nextStep.action : null;
            state.openImportWizard(next?.target === 'import_wizard' ? next.drawing_id : null);
        }
        setOpen(false, { row, filter });
    };

    if (watchOpen) return null;
    if (open) return <QuestionListBody projectId={projectId} onRunCalculation={onRunCalculation}
        resume={visit} close={close} onGo={go} />;
    if (!visit || visit.inWorkspace) return null;
    const { row } = visit;
    switch (row.target) {
        case 'approval':
            return <ApprovalModal onClose={resume} focusIssue={row.source === 'scope' ? row.key : undefined} fromQuestions />;
        case 'drawing_coverage':
            return <ApprovalModal onClose={resume} fromQuestions pagesOnly />;
        case 'floor_settings':
            return <FloorHeightQuestion projectId={projectId} onBack={resume} />;
        case 'readiness':
            return <ReadinessQuestion projectId={projectId} itemKey={row.target_key ?? row.key} onBack={resume}
                onWorkspace={() => setOpen(false, { ...visit, inWorkspace: true })}
                onCalculate={onRunCalculation && (() => { onRunCalculation(); close(); })}
                onImport={() => go({ ...row, target: 'import_wizard' }, visit.filter)} />;
        default:
            return <ReturnAfterDialog onBack={resume} />;
    }
}

// 取込・設定などは既存の画面を使う。見落とし→壁の質問と続いた時も、最後の画面で戻す。
function ReturnAfterDialog({ onBack }: { onBack: () => void }) {
    const active = useProjectStore(s => s.importWizardOpen || s.calculationSettingsOpen
        || s.watchOpen || s.wallQuestionsOpen || s.workZoneOpen);
    useEffect(() => { if (!active) onBack(); }, [active, onBack]);
    return null;
}

type SummaryLookup =
    | { status: 'loading' | 'absent' }
    | { status: 'present'; summary: Summary }
    | { status: 'error'; message: string };

const STATE_CLASS: Record<QuestionRow['state'], string> = {
    open: 'border-amber-600 bg-amber-950/50 text-amber-200',
    default: 'border-sky-700 bg-sky-950/50 text-sky-200',
    done: 'border-emerald-800 bg-emerald-950/40 text-emerald-300',
    info: 'border-gray-600 bg-gray-800 text-gray-300',
};

function QuestionListBody({ projectId, onRunCalculation, resume, close, onGo }: FlowProps & {
    resume: QuestionVisit | null; close: () => void; onGo: (row: QuestionRow, filter: QuestionFilter) => void;
}) {
    const { restriction } = useProjectEditRestriction();
    const approved = useProjectStore(s => s.currentProject?.settings?.status === 'approved');
    const readingV2Pilot = useProjectStore(s => s.currentProject?.reading_v2_pilot);
    const readingV2Saved = useProjectStore(s => s.currentProject?.reading_v2_saved);
    const startsWithPilot = useProjectStore(s => s.questionListStartsWithPilot);
    const [data, setData] = useState<QuestionList | null>(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [filter, setFilter] = useState<QuestionFilter>(resume?.filter ?? 'open');
    const requestSequence = useRef(0);
    useEscapeToClose(close, true);
    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);
    const titleId = useId();
    // 開発用に指定した案件で、新しい読み取りの表示用のまとめがある時だけ、結果の表示（行→図面・読んだ値・拾い方・数式）へ切り替えられる。
    // まとめが無い案件・通常の案件では、今までの一覧のまま（何も増えない）
    const [v2Summary, setV2Summary] = useState<SummaryLookup>({ status: 'loading' });
    const [v2Open, setV2Open] = useState(!resume && !(readingV2Saved && startsWithPilot));
    const [attempt, setAttempt] = useState(0);
    const reloadSummary = () => {
        setV2Summary({ status: 'loading' });
        setAttempt(n => n + 1);
    };
    useEffect(() => {
        if (!readingV2Pilot || readingV2Saved) return;
        let active = true;
        readingV2ViewApi.getSummary(projectId)
            .then(summary => { if (active) setV2Summary({ status: 'present', summary }); })
            .catch(e => {
                if (!active) return;
                if (e?.response?.data?.error?.code === 'READING_SUMMARY_NOT_READY') {
                    setV2Summary({ status: 'absent' });
                } else {
                    setV2Summary({ status: 'error', message: formatApiError(e, '時間をおいて再試行してください。') });
                }
            });
        return () => { active = false; };
    }, [projectId, readingV2Pilot, readingV2Saved, attempt]);
    const showSaved = readingV2Saved && v2Open;
    const showV2 = !readingV2Saved && readingV2Pilot && v2Summary.status === 'present' && v2Open;
    const showReading = showSaved || showV2;

    const load = useCallback(async () => {
        const request = ++requestSequence.current;
        setLoading(true);
        try {
            const result = await questionListApi.get(projectId);
            if (request === requestSequence.current) { setData(result); setError(null); }
        } catch (e) {
            if (request === requestSequence.current) setError(formatApiError(e, '質問の一覧を読めませんでした'));
        } finally {
            if (request === requestSequence.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => {
        if (showSaved) return;
        void load();
        return () => { requestSequence.current += 1; };
    }, [load, showSaved]);

    const groups = useMemo(
        () => (data ? groupByStage(data.stages, data.questions, filter) : []), [data, filter]);

    // 中止・未解決なら同じ行へ。済になった場合は上流から次の未解決へ移る。
    const original = data?.questions.find(q => resume?.reviewKey
        ? q.target === 'watch' && q.target_key === resume.reviewKey : q.id === resume?.row.id);
    const current = original && (isOpen(original) || original.state === resume?.row.state)
        ? original : data?.questions.find(isOpen);
    const focusCurrent = useCallback(() => {
        const row = dialogRef.current?.querySelector<HTMLElement>('[aria-current="step"]');
        if (!row) return;
        (row.querySelector<HTMLElement>('a, button:not(:disabled)') ?? row).focus({ preventScroll: true });
        row.scrollIntoView?.({ block: 'nearest' });
    }, []);
    const restored = useRef(false);
    // 一覧が再表示された時点で、操作した行へフォーカスを戻しておく。
    useLayoutEffect(() => {
        if (!resume || !data || restored.current) return;
        restored.current = true;
        focusCurrent();
    }, [resume, data, focusCurrent]);

    const summary = data?.summary;
    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                tabIndex={-1}
                data-testid="question-list-dialog"
                className={`flex w-full ${showReading ? 'h-[95vh] max-w-[1880px]' : 'h-[90vh] max-w-6xl'} flex-col rounded-lg border border-gray-700 bg-gray-900 text-sm text-gray-100 shadow-2xl outline-none`}
            >
                <header className="relative flex flex-wrap items-start gap-x-3 gap-y-2 border-b border-gray-700 py-3 pl-5 pr-12 sm:flex-nowrap sm:pr-5">
                    <div className="min-w-0 flex-1 basis-full sm:basis-auto">
                        <h2 id={titleId} className="text-base font-bold">
                            {showSaved ? '保存した読取結果と質問（開発用）'
                                : showV2 ? '新しい読み取りの結果と質問（開発用）' : '質問の一覧（聞く順）'}
                        </h2>
                        {restriction && <p role="note" className="text-amber-200">{restriction}</p>}
                        {showReading ? (
                            <p className="mt-0.5 leading-relaxed text-gray-300">
                                結果の行で、原図・読んだ値・拾い方・数式を確認できます。
                                「読取の確認」には、行になる前に止まった候補と部材の未確認項目が並びます。
                            </p>
                        ) : (
                            <p className="mt-0.5 leading-relaxed text-gray-300">
                                各行のボタンから確認します。入力画面を閉じると、質問の一覧を読み直します。
                            </p>
                        )}
                    </div>
                    {(readingV2Saved || (readingV2Pilot && v2Summary.status === 'present')) && (
                        <button type="button" onClick={() => {
                            if (!readingV2Saved && !v2Open) reloadSummary();
                            setV2Open(!v2Open);
                        }} aria-pressed={v2Open}
                            data-testid="reading-v2-view-toggle"
                            className="rounded border border-sky-600 px-2 py-1 text-sky-200 hover:bg-sky-900/50">
                            {v2Open ? '今までの質問の一覧を見る' : readingV2Saved ? '保存した読取結果を見る' : '新しい読み取りの結果を見る'}
                        </button>
                    )}
                    {!showReading && (
                        <button type="button" onClick={() => {
                            void load();
                            if (!readingV2Saved && readingV2Pilot && v2Summary.status === 'absent') reloadSummary();
                        }} disabled={loading}
                            className="rounded border border-gray-600 px-2 py-1 text-gray-200 hover:bg-gray-800 disabled:opacity-40">
                            読み直す
                        </button>
                    )}
                    <button type="button" onClick={close} aria-label="質問の一覧を閉じる"
                        className="absolute right-4 top-3 px-1 text-gray-400 hover:text-gray-100 sm:static">✕</button>
                </header>
                {showV2 && (
                    <div className="min-h-0 flex-1 overflow-hidden rounded-b-lg bg-[#fbfaf6]" data-testid="reading-v2-view">
                        <ReadingV2View projectId={projectId} initialSummary={v2Summary.summary} />
                    </div>
                )}
                {showSaved && <SavedReadingPanel projectId={projectId} readOnly={!!restriction || approved} onOpenImport={() => {
                    close();
                    useProjectStore.getState().openImportWizard();
                }} />}
                {!showReading && summary && (
                    <div className="border-b border-gray-800 px-5 py-2 leading-relaxed" data-testid="question-list-summary">
                        <p>
                            答えが要る問い {summary.open}（うち推奨なし {summary.open_without_recommended}）・全部で {summary.total}
                            {summary.first_open_stage != null && (
                                <span className="text-gray-400">（最初に答える段: {summary.first_open_stage}）</span>
                            )}
                        </p>
                        {(data?.failed_sources ?? []).length > 0 && (
                            <p className="text-amber-200" data-testid="question-list-failed">
                                読めなかった確かめ: {(data?.failed_sources ?? []).map(f => f.label_ja).join('・')}
                                。この確かめの問いは一覧に出ていません（ほかの問いは出しています）。
                            </p>
                        )}
                        {(data?.unmapped_kinds ?? []).length > 0 && (
                            <p className="text-gray-400">
                                段の決まっていない見張りの種類（段 5「そのほか」に置きました）: {(data?.unmapped_kinds ?? []).join('・')}
                            </p>
                        )}
                    </div>
                )}
                <div className={`${showReading ? 'hidden' : 'flex'} items-center gap-2 border-b border-gray-800 px-5 py-2`}>
                    {current && <button type="button" onClick={focusCurrent}
                        className="rounded bg-sky-700 px-3 py-1.5 font-semibold text-white hover:bg-sky-600">
                        {resume && original === current ? '元の問いへ' : '次に答える問いへ'}
                    </button>}
                    <div role="group" aria-label="絞り込み" className="flex gap-1">
                        {(Object.keys(FILTER_LABELS) as QuestionFilter[]).map(key => (
                            <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}
                                className={`rounded border px-2 py-1 ${filter === key
                                    ? 'border-sky-500 bg-sky-900/60 text-sky-100'
                                    : 'border-gray-600 text-gray-300 hover:bg-gray-800'}`}>
                                {FILTER_LABELS[key]}
                            </button>
                        ))}
                    </div>
                </div>
                <div className={`min-h-0 flex-1 overflow-y-auto px-5 py-3 ${showReading ? 'hidden' : ''}`}>
                    {!readingV2Saved && readingV2Pilot && v2Summary.status === 'loading' && <p role="status">読み取り結果を確認しています…</p>}
                    {!readingV2Saved && readingV2Pilot && v2Summary.status === 'error' && <p role="alert" className="mb-3 text-red-300">
                        読み取り結果の確認に失敗しました。{v2Summary.message}{' '}
                        <button type="button" onClick={reloadSummary} className="rounded border border-gray-600 px-2 py-1">
                            読み取り結果を再試行
                        </button>
                    </p>}
                    {!showReading && readingV2Pilot && (readingV2Saved || v2Summary.status === 'absent') && <ReadingV2Confirmation projectId={projectId} />}
                    {loading && !data && <p className="text-gray-400">読み込み中…（大きな案件では数秒かかります）</p>}
                    {error && <p role="alert" className="text-red-300">{error}</p>}
                    {groups.map(group => (
                        <section key={group.stage} className="mb-3" aria-label={`段 ${group.stage} ${group.title}`}
                            data-testid={`question-stage-${group.stage}`}>
                            <h3 className="mb-1 flex items-baseline gap-2 border-b border-gray-800 pb-1 font-bold">
                                <span className="text-gray-400">段 {group.stage}</span>
                                <span>{group.title}</span>
                                <span className={group.open ? 'text-amber-300' : 'text-emerald-300'}>
                                    {group.open ? `要確認 ${group.open}` : '答えが要る問いなし'}
                                </span>
                            </h3>
                            {group.rows.length === 0 ? (
                                <p className="pl-2 text-gray-500">
                                    {filter === 'open' ? 'この段で残っている問いはありません' : 'この段の問いはありません'}
                                </p>
                            ) : (
                                <ul className="flex flex-col gap-1">
                                    {group.rows.map(row => (
                                        <QuestionItem key={row.id} row={row} projectId={projectId} onGo={() => onGo(row, filter)}
                                            current={row === current} approved={approved} restricted={!!restriction} canCalculate={!!onRunCalculation} />
                                    ))}
                                </ul>
                            )}
                        </section>
                    ))}
                </div>
            </div>
        </div>
    );
}

function QuestionItem({ row, projectId, onGo, canCalculate, current, approved, restricted }: {
    row: QuestionRow; projectId: string; onGo: () => void; canCalculate: boolean; current: boolean; approved: boolean; restricted: boolean;
}) {
    const amount = amountText(row);
    const frozen = (approved || restricted) && (row.target === 'import_wizard' || row.target === 'floor_settings' || row.target === 'calculate');
    const reviewFloor = row.source === 'scope' && row.key === 'MISSING_REQUIRED_DIMENSIONS' ? row.target_key : null;
    return (
        <li tabIndex={-1} aria-current={current ? 'step' : undefined} data-testid={`question-${row.id}`}
            className={`flex flex-wrap items-start gap-3 rounded border px-3 py-2 ${current ? 'border-sky-600 bg-sky-950/40' : 'border-gray-800'}`}>
            <span className={`mt-0.5 shrink-0 rounded border px-1.5 text-[12px] ${STATE_CLASS[row.state]}`}>
                {STATE_LABELS[row.state]}
            </span>
            <div className="min-w-0 flex-1 basis-64">
                <p className="font-medium">
                    {row.member_title && <span className="mr-1 text-gray-400">［{row.member_title}］</span>}
                    {row.title}
                    {row.count != null && <span className="ml-1 text-gray-400">（{row.count}{reviewFloor && '部材'}）</span>}
                    {amount && <span className="ml-2 text-amber-200">{amount}</span>}
                </p>
                {row.detail && <p className="mt-0.5 leading-relaxed text-gray-300">{row.detail}</p>}
                {isOpen(row) && (
                    <p className={`mt-0.5 ${row.recommended ? 'text-sky-200' : 'text-gray-500'}`}>
                        {row.recommended ? `推奨: ${row.recommended}` : '推奨なし'}
                    </p>
                )}
            </div>
            <div className="w-56 shrink-0 text-right">
                {row.target === 'reading_review' ? (
                    <Link href={`/projects/${projectId}/review${reviewFloor ? `?floor=${encodeURIComponent(reviewFloor)}` : ''}`}
                        prefetch={false} onNavigate={onGo}
                        aria-label={reviewFloor ? `${row.title}を読取確認で開く` : undefined}
                        className="inline-block rounded border border-emerald-700 px-2 py-1 text-emerald-200 hover:bg-emerald-900/50">
                        {reviewFloor ? 'この階の読取確認へ' : OPEN_LABELS.reading_review}
                    </Link>
                ) : frozen ? (
                    <span className="text-amber-200">{approved ? '承認済みのため変更できません' : '閲覧のみ'}</span>
                ) : row.target && OPEN_LABELS[row.target] && (row.target !== 'calculate' || canCalculate) ? (
                    <button type="button" onClick={onGo}
                        className="rounded border border-sky-700 px-3 py-2 text-sky-200 hover:bg-sky-900/50">
                        {OPEN_LABELS[row.target]}
                    </button>
                ) : null}
            </div>
        </li>
    );
}
