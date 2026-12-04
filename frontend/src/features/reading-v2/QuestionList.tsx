import { useEffect, useRef, useState } from 'react';
import type { Question, Summary } from './readingV2ViewApi';
import styles from './ReadingV2View.module.css';

export const stageLabel = (stage: string) => stage.replace(/^S(\d+)$/, '第 $1 段');
const COLLAPSE_FROM = 6;
type Group = {
    key: string; stage: string; text: string; total: number; questions: Question[];
};

export function groupQuestions(summary: Summary): Group[] {
    const groups = new Map<string, Group>();
    function groupFor(stage: string, text: string) {
        const key = JSON.stringify([stage, text]);
        let group = groups.get(key);
        if (!group) {
            group = { key, stage, text, total: 0, questions: [] };
            groups.set(key, group);
        }
        return group;
    }
    for (const count of summary.数.問いの文ごとの件数 ?? []) {
        groupFor(count.段, count.問いの文).total = count.件数;
    }
    for (const question of summary.問い) {
        const group = groupFor(question.段, question.問いの文);
        group.questions.push(question);
        group.total = Math.max(group.total, group.questions.length);
    }
    return Array.from(groups.values()).sort((a, b) => a.stage.localeCompare(b.stage, 'ja', { numeric: true }));
}

type SelectionProps = {
    selectedId?: string; linkedId?: string; onSelect: (id: string) => void;
};

function QuestionGroup({ group, selectedId, linkedId, onSelect }: SelectionProps & { group: Group }) {
    const { stage, text, total, questions } = group;
    const [expanded, setExpanded] = useState(() =>
        total < COLLAPSE_FROM || questions.some(q => q.番号 === linkedId));
    const linkedButton = useRef<HTMLButtonElement>(null);
    // 行から質問一覧へ移った時は、一覧の下方にある問いも画面内に出す。
    useEffect(() => { linkedButton.current?.focus(); }, []);
    const title = `${stageLabel(stage)}　${text}`;
    const countLabel = `${title}　${total.toLocaleString('ja-JP')} 件（うち ${questions.length.toLocaleString('ja-JP')} 件を表示）`;
    function questionButton(q: Question, label: string) {
        return <button type="button" ref={linkedId === q.番号 ? linkedButton : undefined}
            aria-pressed={selectedId === q.番号} onClick={() => onSelect(q.番号)}>
            {label}　{q.状態}
        </button>;
    }
    if (!questions.length) return <li>{countLabel}</li>;
    if (total === 1) return <li>{questionButton(questions[0], title)}</li>;
    return <li>
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <span aria-hidden="true">{expanded ? '▾' : '▸'} </span>{countLabel}
        </button>
        {expanded && <ol aria-label={title}>{questions.map((q, i) =>
            <li key={q.番号}>{questionButton(q, `${i + 1} 番目${q.見せる図?.頁 != null ? `　${q.見せる図.頁} 頁` : ''}`)}</li>
        )}</ol>}
    </li>;
}

export function QuestionList({ groups, ...selection }: SelectionProps & { groups: Group[] }) {
    return <ol aria-label="問いの種類" className={styles.questionList}>{groups.map(group =>
        <QuestionGroup key={group.key} group={group} {...selection} />
    )}</ol>;
}
