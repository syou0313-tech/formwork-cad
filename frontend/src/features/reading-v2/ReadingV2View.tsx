'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { apiErrorStatus } from '@/services/api';
import { readingV2ViewApi, type AnswerPayload, type Summary, type ResultRow } from './readingV2ViewApi';
import { QuestionDetails } from './QuestionDetails';
import { groupQuestions, QuestionList, stageLabel } from './QuestionList';
import { ReadingDiagnostics } from './ReadingDiagnostics';
import { RerunPanel } from './RerunPanel';
import { RowDetails, rowHasLocation, rowLocation } from './RowDetails';
import { SavedReadingReports } from './SavedReadingReports';
import styles from './ReadingV2View.module.css';

type Selection = { kind: 'rows' | 'questions'; id?: string | null };
type View = Selection | { kind: 'diagnoses'; id?: never };

function Crop({ projectId, kind, id, summary }: Selection & { projectId: string; summary: Summary }) {
    const [url, setUrl] = useState('');
    const [failed, setFailed] = useState(false);
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        let active = true;
        let objectUrl = '';
        setFailed(false);
        readingV2ViewApi.getCrop(projectId, kind, id, summary.原本の指紋, summary.版).then(blob => {
            if (active) {
                objectUrl = URL.createObjectURL(blob);
                setUrl(objectUrl);
            }
        }).catch(() => { if (active) setFailed(true); });
        return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
    }, [projectId, kind, id, summary.原本の指紋, summary.版, attempt]);
    return <figure className={styles.crop}>
        <figcaption>原図の切り出し <small>赤枠が選択した対象</small></figcaption>
        {url ? <img src={url} alt={`原図の切り出し　${id}`} /> : failed
            ? <p role="alert">根拠の画像を表示できません。 <button onClick={() => setAttempt(n => n + 1)}>再試行</button></p>
            : <p role="status">原図を読み込み中</p>}
    </figure>;
}

// 「多すぎる」の内訳を、読める文にする（生の記録のまま出さない）。形が想定と違う時は件数を言わずに知らせだけ出す
function tooManyText(value: unknown, omitted: unknown): string {
    const record = (v: unknown): Record<string, unknown> => (v && typeof v === 'object' ? v as Record<string, unknown> : {});
    const total = record(value).問い;
    const stages = Object.entries(record(record(value).段ごとの件数))
        .map(([stage, n]) => [stage, Number(record(n).問い ?? 0)] as const)
        .filter(([, n]) => n > 0).sort((x, y) => y[1] - x[1]).slice(0, 4)
        .map(([stage, n]) => `${stageLabel(stage)} ${n.toLocaleString()} 件`);
    const kept = record(omitted).残した件数;
    return [
        typeof total === 'number' ? `問いが全部で ${total.toLocaleString()} 件あり、人が答えられる数を超えています。` : '問いが多すぎて、人が答えられる数を超えています。',
        typeof kept === 'number' ? `この一覧には、上流の段の問いと、行が「先に答える問い」として指す問いの ${kept.toLocaleString()} 件だけを出しています。` : '',
        stages.length ? `多い段: ${stages.join('・')}。` : '',
    ].join('');
}

function Progress({ summary }: { summary: Summary }) {
    const counts = summary.数;
    const reasons = Object.entries(counts.候補の理由ごとの件数 ?? {});
    const candidateLabel = `人に聞く物ではない候補 ${counts.人に聞く物ではない候補?.toLocaleString('ja-JP')} 件`;
    return <header className={styles.progress}>
        <div>{summary.進み.map(stage => <span key={stage.段}>
            <strong>{stageLabel(stage.段)}</strong> {stage.門}（{stage.決まった}/{stage.全部}）
        </span>)}</div>
        <div>{Object.entries(counts.状態ごとの行).map(([name, count]) => <span key={name}>{name} <strong>{count}</strong> 行</span>)}
            <span>仮の面積 <strong>{counts.面積.仮 ?? '未集計'}</strong>{counts.面積.仮 != null && ' ㎡'}</span>
            <span>回答待ち {counts.開いている問い.toLocaleString()} 件</span>
            {counts.今答えられる問い != null && <span>今答えられる {counts.今答えられる問い.toLocaleString('ja-JP')} 件</span>}
            {counts.上流の答え待ち != null && <span>上流の答え待ち {counts.上流の答え待ち.toLocaleString('ja-JP')} 件</span>}
            {counts.人に聞く物ではない候補 != null && (reasons.length ? <details>
                <summary>{candidateLabel}</summary>
                {reasons.map(([reason, count]) => <p key={reason}>{reason}　{count.toLocaleString('ja-JP')} 件</p>)}
            </details> : <span>{candidateLabel}</span>)}
        </div>
        {counts.多すぎる != null && <p role="alert">{tooManyText(counts.多すぎる, (counts as Record<string, unknown>).確認用に抜いた問い)}</p>}
    </header>;
}

type RowFilters = { 区分: string; 状態: string };

function matchesFilters(row: ResultRow, filters: RowFilters) {
    return (!filters.区分 || row.区分 === filters.区分) && (!filters.状態 || row.状態 === filters.状態);
}

function FilterSelect({ name, value, names, rows, onChange }: {
    name: keyof RowFilters; value: string; names: string[]; rows: ResultRow[]; onChange: (value: string) => void;
}) {
    const counts = new Map(names.map(option => [option, 0]));
    for (const row of rows) counts.set(row[name], (counts.get(row[name]) ?? 0) + 1);
    return <label>{name}
        <select aria-label={name} value={value} onChange={event => onChange(event.target.value)}>
            <option value="">全部（{rows.length.toLocaleString()}）</option>
            {Array.from(counts, ([option, count]) => <option key={option} value={option}>
                {option}（{count.toLocaleString()}）
            </option>)}
        </select>
    </label>;
}

type ReadingViewProps = {
    projectId: string; initialView?: View['kind']; initialSummary?: Summary; savedDrawingId?: string; readOnly?: boolean;
};

function Workspace({ projectId, initialView = 'rows', initialSummary, savedDrawingId, readOnly }: ReadingViewProps) {
    const [summary, setSummary] = useState<Summary | null>(initialSummary ?? null);
    const [selection, setSelection] = useState<View>({ kind: initialView });
    const [filters, setFilters] = useState<RowFilters>({ 区分: '', 状態: '' });
    const [diagnosisKey, setDiagnosisKey] = useState<string>();
    const [linkedRowId, setLinkedRowId] = useState<string>();
    const linkedRow = useRef<HTMLButtonElement>(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const [stale, setStale] = useState(false);
    const [reload, setReload] = useState(0);
    const [refreshing, setRefreshing] = useState(false);
    const [rerunning, setRerunning] = useState(false);
    const originalFingerprint = initialSummary?.原本の指紋;
    useEffect(() => {
        if (initialSummary && reload === 0) return;
        let active = true;
        readingV2ViewApi.getSummary(projectId).then(value => {
            if (!active) return;
            if (savedDrawingId && (value.原図?.図面の番号 !== savedDrawingId || value.原本の指紋 !== originalFingerprint)) {
                setSummary(null);
                setError('接続した図面と読取結果を照合できませんでした。');
                return;
            }
            setSummary(value);
            setError('');
            setStale(false);
        }).catch(e => {
            if (active) {
                setError(formatApiError(e, '表示用のまとめを読めませんでした'));
                if (savedDrawingId) setStale(true);
            }
        }).finally(() => { if (active) setRefreshing(false); });
        return () => { active = false; };
    }, [projectId, reload, initialSummary, savedDrawingId, originalFingerprint]);
    useEffect(() => { linkedRow.current?.focus(); }, [linkedRowId]);
    const refreshSummary = () => { setRefreshing(true); setReload(n => n + 1); };
    const markStale = () => { setStale(true); setError('読取結果が更新されました。画面を読み直してください。'); };
    const operationsBlocked = busy || stale || refreshing || rerunning;

    const groups = useMemo(() => summary ? groupQuestions(summary) : [], [summary]);
    const questions = summary?.問い ?? [];
    const rows = summary?.行 ?? [];
    const filteredRows = rows.filter(r => matchesFilters(r, filters));
    const row = selection.id === undefined ? filteredRows[0] : filteredRows.find(r => r.番号 === selection.id);
    const changeFilter = (name: keyof RowFilters, value: string) => {
        const next = { ...filters, [name]: value };
        setFilters(next);
        if (row) setSelection({ kind: 'rows', id: matchesFilters(row, next) ? row.番号 : null });
    };
    const question = questions.find(q => q.番号 === selection.id) ?? groups.find(g => g.questions.length)?.questions[0];
    const isResults = selection.kind === 'rows';
    const isDiagnoses = selection.kind === 'diagnoses';
    const selected = isResults ? row : question;
    const missingQuestionPlace = !isResults && (question?.見せる図?.頁 == null || question?.見せる図?.範囲_紙pt == null);
    const missingRowPlace = isResults && row != null && !rowHasLocation(row);
    const jumpToRow = (id: string) => {
        setFilters({ 区分: '', 状態: '' });
        setLinkedRowId(id);
        setSelection({ kind: 'rows', id });
    };
    const jumpToQuestion = (id: string) => setSelection({ kind: 'questions', id });
    // 図の上で指す問いの切り出し（画素を紙の pt に直す材料つき）。問い・版が変わった時だけ読み直す。
    const questionNumber = question?.番号;
    const fingerprint = summary?.原本の指紋;
    const revision = summary?.版;
    const hasPlace = question?.見せる図?.頁 != null && question?.見せる図?.範囲_紙pt != null;
    const loadCrop = useMemo(() => (questionNumber && fingerprint && revision != null && hasPlace
        ? () => readingV2ViewApi.getCropWithFrame(projectId, questionNumber, fingerprint, revision) : undefined),
    [projectId, questionNumber, fingerprint, revision, hasPlace]);
    const save = async (payload: AnswerPayload): Promise<string | null> => {
        if (!summary || !question || readOnly || operationsBlocked) return null;
        setBusy(true);
        setError('');
        try {
            const result = await readingV2ViewApi.saveAnswer(projectId, question.番号,
                { fingerprint: summary.原本の指紋, revision: summary.版, ...payload });
            if (savedDrawingId && (result.原図?.図面の番号 !== savedDrawingId || result.原本の指紋 !== originalFingerprint)) {
                setSummary(null);
                setError('回答を保存した結果と接続した図面を照合できませんでした。');
            } else setSummary(result);
            return null;
        } catch (e) {
            // 通しが受けない形（422）は、理由を問いの欄に出して問いを開いたままにする。
            if (apiErrorStatus(e) === 422) return formatApiError(e, '回答を保存できませんでした');
            setStale(apiErrorStatus(e) === 409);
            setError(formatApiError(e, '回答を保存できませんでした'));
            return null;
        } finally { setBusy(false); }
    };
    return <section aria-label="読み取りの結果と質問" className={styles.view}>
        {error && <p role="alert">{error} <button onClick={() => { setSummary(null); setError(''); refreshSummary(); }}>読み直す</button></p>}
        {!summary && !error && <p role="status">表示用のまとめを読み込み中</p>}
        {summary && <>
            <RerunPanel projectId={projectId} onDone={refreshSummary} onRunning={setRerunning} onStale={markStale}
                disabled={readOnly || operationsBlocked}
                version={savedDrawingId ? { fingerprint: summary.原本の指紋, revision: summary.版 } : undefined} />
            {savedDrawingId && <SavedReadingReports projectId={projectId}
                version={{ fingerprint: summary.原本の指紋, revision: summary.版 }} report={summary.社内帳票}
                blocked={operationsBlocked} onStale={markStale} />}
            <Progress summary={summary} />
            <nav aria-label="表示の切り替え">
                <button aria-pressed={isResults} onClick={() => setSelection({ kind: 'rows' })}>結果の行（{rows.length}）</button>
                <button aria-pressed={selection.kind === 'questions'} onClick={() => setSelection({ kind: 'questions' })}>質問の一覧（{questions.length}）</button>
                <button aria-pressed={isDiagnoses} onClick={() => {
                    setLinkedRowId(undefined);
                    setSelection({ kind: 'diagnoses' });
                }}>読取の確認</button>
            </nav>
            {isDiagnoses ? <ReadingDiagnostics summary={summary} selectedKey={diagnosisKey} onSelect={setDiagnosisKey}
                onRow={jumpToRow} onQuestion={jumpToQuestion} /> : <div className={styles.panes}>
                <div className={styles.list}>{isResults ? <>
                    <div className={styles.filters}>
                        <FilterSelect name="区分" value={filters.区分} names={Object.keys(summary.数.区分ごとの行)}
                            rows={rows.filter(r => !filters.状態 || r.状態 === filters.状態)} onChange={v => changeFilter('区分', v)} />
                        <FilterSelect name="状態" value={filters.状態} names={Object.keys(summary.数.状態ごとの行)}
                            rows={rows.filter(r => !filters.区分 || r.区分 === filters.区分)} onChange={v => changeFilter('状態', v)} />
                    </div>
                    <table><thead><tr>
                    {['区分', '符号', '場所', '面積（㎡）', '体積（m³）', '状態'].map(name => <th key={name}>{name}</th>)}
                </tr></thead><tbody>{filteredRows.map(r => <tr key={r.番号} data-selected={row?.番号 === r.番号}>
                    <td>{r.区分}</td><td><button ref={r.番号 === linkedRowId ? linkedRow : undefined}
                        aria-pressed={row?.番号 === r.番号} onClick={() => setSelection({ kind: 'rows', id: r.番号 })}>
                        {r.符号 || r.番号}</button></td><td>{rowLocation(r)}</td><td>{r.数式?.面積?.値}</td><td>{r.数式?.体積?.値}</td><td>{r.状態}</td>
                </tr>)}</tbody></table></> : <QuestionList groups={groups} selectedId={question?.番号}
                    linkedId={selection.id} onSelect={id => setSelection({ kind: 'questions', id })} />}</div>
                {selected ? <>
                    {missingQuestionPlace || missingRowPlace ? <figure className={styles.crop}>
                        <figcaption>原図の切り出し</figcaption>
                        <p>{isResults ? 'この行には図の場所の記録がありません' : 'この問いには図の場所の記録がありません'}</p>
                    </figure> : <Crop key={JSON.stringify([selection.kind, selected.番号, summary.版, summary.原本の指紋])}
                        projectId={projectId} kind={selection.kind} id={selected.番号} summary={summary} />}
                    <div className={styles.details}>{isResults
                        ? <RowDetails row={row} questions={questions} onQuestion={jumpToQuestion} />
                        : <QuestionDetails key={JSON.stringify([question.番号, summary.版])} question={question} onSave={save} busy={readOnly || operationsBlocked}
                            loadCrop={loadCrop} />}
                    </div>
                </> : <p>{!isResults ? '質問はありません' : !rows.length ? '結果の行はありません'
                    : filteredRows.length ? '一覧から行を選んでください' : '条件に合う行はありません'}</p>}
            </div>}
        </>}
    </section>;
}

export function ReadingV2View(props: ReadingViewProps) {
    return <Workspace key={props.projectId} {...props} />;
}
