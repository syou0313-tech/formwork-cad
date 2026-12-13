import { useMemo, useState } from 'react';
import { stageLabel } from './QuestionList';
import { rowHasLocation, rowLocation } from './RowDetails';
import type { Question, ReadingDiagnosis, ReadingDiagnosisLocation, ResultRow, Summary } from './readingV2ViewApi';
import styles from './ReadingV2View.module.css';

type DiagnosisGroup = ReadingDiagnosis & {
    key: string; count: number; rows: ResultRow[]; questions: Set<string>;
    locations: Map<string, ReadingDiagnosisLocation>;
};

const number = (n: number) => n.toLocaleString('ja-JP');
const PAGE_SIZE = 20;

function collectDiagnoses(summary: Summary) {
    const unlisted = new Map<string, DiagnosisGroup>();
    const listed = new Map<string, DiagnosisGroup>();

    function groupFor(groups: Map<string, DiagnosisGroup>, source: 'unlisted' | 'rows', diagnosis: ReadingDiagnosis) {
        const key = JSON.stringify([source, diagnosis.項目, diagnosis.段, diagnosis.理由, diagnosis.次の操作]);
        let group = groups.get(key);
        if (!group) {
            group = { ...diagnosis, key, count: 0, rows: [], questions: new Set(), locations: new Map() };
            groups.set(key, group);
        }
        return group;
    }

    for (const diagnosis of summary.数.行のない読取診断 ?? []) {
        const group = groupFor(unlisted, 'unlisted', diagnosis);
        group.count += diagnosis.件数;
        if (diagnosis.問いの番号) group.questions.add(diagnosis.問いの番号);
        for (const location of diagnosis.対応箇所の例 ?? []) {
            group.locations.set(JSON.stringify([location.頁, location.符号]), location);
        }
    }
    for (const row of summary.行) {
        for (const diagnosis of row.読取診断 ?? []) {
            const group = groupFor(listed, 'rows', diagnosis);
            if (group.rows.at(-1) === row) continue;
            group.rows.push(row);
            group.count += 1;
        }
    }

    const priority = (group: DiagnosisGroup) => group.段 === 'S2' && group.項目 === '通り芯の確認' ? 0 : 1;
    const byCount = (a: DiagnosisGroup, b: DiagnosisGroup) => priority(a) - priority(b) || b.count - a.count;
    return { unlisted: [...unlisted.values()].sort(byCount), listed: [...listed.values()].sort(byCount) };
}

function GroupList({ groups, selected, onSelect, unit }: {
    groups: DiagnosisGroup[]; selected?: string; onSelect: (key: string) => void; unit: string;
}) {
    return <ul className={styles.diagnosisGroups}>{groups.map(group => <li key={group.key}>
        <button type="button" aria-pressed={selected === group.key} onClick={() => onSelect(group.key)}>
            <span>{group.項目}</span>
            <span>{group.段 && `${stageLabel(group.段)} · `}{number(group.count)} {unit}</span>
        </button>
    </li>)}</ul>;
}

function DiagnosisRows({ rows, onRow }: { rows: ResultRow[]; onRow: (id: string) => void }) {
    const [limit, setLimit] = useState(PAGE_SIZE);
    return <>
        <h4>該当する結果行</h4>
        <ul className={styles.diagnosisRows}>{rows.slice(0, limit).map(row => {
            const name = row.符号 || row.区分;
            const place = rowLocation(row);
            const action = rowHasLocation(row) ? '結果と原図を見る' : '結果を見る';
            return <li key={row.番号}>
                <span><strong>{name}</strong>　{place}</span>
                <button type="button" aria-label={`${action} ${name} ${place}`} onClick={() => onRow(row.番号)}>{action}</button>
            </li>;
        })}</ul>
        {limit < rows.length && <button type="button" onClick={() => setLimit(n => n + PAGE_SIZE)}>
            次の {Math.min(PAGE_SIZE, rows.length - limit)} 行を表示（{number(limit)} / {number(rows.length)} 行）
        </button>}
    </>;
}

function DiagnosisQuestionGroup({ questions, onQuestion }: { questions: Question[]; onQuestion: (id: string) => void }) {
    const [lead, ...rest] = questions;
    const [limit, setLimit] = useState(PAGE_SIZE);
    return <li>
        <button type="button" onClick={() => onQuestion(lead.番号)}>
            質問を開く　{lead.問いの文}{lead.状態 === '回答済み' && '（回答済み）'}
        </button>
        {rest.length > 0 && <details className={styles.diagnosisRelated}>
            <summary>同じ質問がほかに {number(rest.length)} 件</summary>
            <ol start={2}>{rest.slice(0, limit).map((question, index) => <li key={question.番号}>
                <button type="button" onClick={() => onQuestion(question.番号)}>
                    {index + 2} 件目を開く{question.見せる図?.頁 != null && `（${question.見せる図.頁}頁）`}
                </button>
            </li>)}</ol>
            {limit < rest.length && <button type="button" onClick={() => setLimit(n => n + PAGE_SIZE)}>次の質問を表示</button>}
        </details>}
    </li>;
}

function DiagnosisQuestions({ questions, onQuestion }: { questions: Question[]; onQuestion: (id: string) => void }) {
    const groups = new Map<string, Question[]>();
    for (const question of questions) {
        const key = JSON.stringify([question.段, question.問いの文]);
        const group = groups.get(key);
        if (group) group.push(question);
        else groups.set(key, [question]);
    }
    return <ul className={styles.diagnosisQuestions}>{[...groups].map(([key, group]) =>
        <DiagnosisQuestionGroup key={key} questions={group} onQuestion={onQuestion} />
    )}</ul>;
}

function RecordedCounts({ counts }: { counts: Summary['数'] }) {
    const ai = Object.entries(counts.AI判定の内訳 ?? {}).filter(([, items]) => Object.keys(items).length);
    const member = Object.entries(counts.部材ごとの未確認項目の件数 ?? {});
    const discarded = counts.行にしなかった記録;
    return <>
        {ai.length > 0 && <details className={styles.diagnosisCounts}>
            <summary>AI判定の内訳</summary>
            {ai.map(([stage, items]) => <section key={stage}>
                <h4>{stageLabel(stage)}</h4>
                <ul>{Object.entries(items).map(([reason, count]) => <li key={reason}>{reason}　{number(count)} 件</li>)}</ul>
            </section>)}
        </details>}
        {member.length > 0 && <details className={styles.diagnosisCounts}>
            <summary>数量候補の未確認項目の内訳</summary>
            <p>結果の行にならなかった候補も含みます。同じ候補に複数の未確認項目がある場合は、項目ごとに数えます。</p>
            <ul>{member.map(([item, count]) => <li key={item}>{item}　{number(count)} 件</li>)}</ul>
        </details>}
        {discarded.length > 0 && <details className={styles.diagnosisCounts}>
            <summary>行にしなかった記録（{number(discarded.reduce((n, item) => n + item.件数, 0))} 件）</summary>
            <ul>{discarded.map(item => <li key={item.理由}>{item.理由}　{number(item.件数)} 件</li>)}</ul>
        </details>}
    </>;
}

export function ReadingDiagnostics({ summary, selectedKey, onSelect, onRow, onQuestion }: {
    summary: Summary; selectedKey?: string; onSelect: (key: string) => void;
    onRow: (id: string) => void; onQuestion: (id: string) => void;
}) {
    const { unlisted, listed } = useMemo(() => collectDiagnoses(summary), [summary]);
    const selected = unlisted.find(group => group.key === selectedKey) ?? listed.find(group => group.key === selectedKey)
        ?? unlisted[0] ?? listed[0];
    const questionIds = selected?.questions;
    const questions = questionIds?.size ? summary.問い.filter(question => questionIds.has(question.番号)) : [];
    const affectedRows = summary.数.読取診断のある行;
    return <div className={styles.diagnosisPanes}>
        <div className={styles.diagnosisIndex}>
            {!!unlisted.length && <section aria-label="結果の行になる前の確認">
                <h3>結果の行になる前の確認</h3>
                <GroupList groups={unlisted} selected={selected?.key} onSelect={onSelect} unit="件" />
            </section>}
            {!!listed.length && <section aria-label="結果行の未確認項目">
                <h3>結果行の未確認項目{affectedRows != null && <small>（{number(affectedRows)} 行）</small>}</h3>
                <GroupList groups={listed} selected={selected?.key} onSelect={onSelect} unit="行" />
            </section>}
            <RecordedCounts counts={summary.数} />
        </div>
        <section aria-label="読取の確認内容" className={styles.diagnosisDetail}>
            {selected ? <>
                <h3>{selected.項目} <small>（{number(selected.count)} {selected.rows.length ? '行' : '件'}）</small></h3>
                <dl>
                    <div><dt>決まらない理由</dt><dd>{selected.理由}</dd></div>
                    <div><dt>次に確認すること</dt><dd>{selected.次の操作}</dd></div>
                </dl>
                {selected.rows.length > 0 && <DiagnosisRows key={selected.key} rows={selected.rows} onRow={onRow} />}
                {questions.length > 0 && <DiagnosisQuestions key={selected.key} questions={questions} onQuestion={onQuestion} />}
                {selected.locations.size > 0 && <section aria-label="質問が掲載されていない箇所の例" className={styles.diagnosisLocations}>
                    <h4>質問が掲載されていない箇所の例</h4>
                    <ul>{[...selected.locations].map(([key, location]) => <li key={key}>
                        {location.頁}頁{location.符号 && `　符号 ${location.符号}`}
                    </li>)}</ul>
                </section>}
            </> : <p>{summary.数.読取診断のある行 == null && summary.数.行のない読取診断 == null
                ? 'この版には箇所ごとの読取診断がありません。結果の行や質問の一覧から確認できます。'
                : 'この版に開ける読取診断はありません。'}</p>}
        </section>
    </div>;
}
