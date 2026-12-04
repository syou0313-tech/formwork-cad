import { useState } from 'react';
import type { Question } from './readingV2ViewApi';

function recordLines(value: unknown, path = ''): string[] {
    const line = (text: string) => [path ? `${path}: ${text}` : text];
    if (value == null) return line('未記録');
    if (typeof value !== 'object') return line(String(value) || '空欄');

    const entries = Object.entries(value);
    if (!entries.length) return line('項目なし');
    return entries.flatMap(([key, item]) => {
        const name = Array.isArray(value) ? String(Number(key) + 1) : key;
        const label = name === '文字' ? '入力した文字' : name === '指した' ? '図で指した範囲' : name;
        const field = path ? `${path} / ${label}` : label;
        if (key === '指した' && Array.isArray(item) && item.every(mark =>
            Array.isArray(mark) && [2, 4].includes(mark.length) && mark.every(Number.isFinite))) {
            return [`${field}: ${item.length} か所`];
        }
        return recordLines(item, field);
    });
}

function RecordValues({ value }: { value: unknown }) {
    return <>{recordLines(value).map((line, i) => <p key={i}>{line}</p>)}</>;
}

export function QuestionDetails({ question, onSave, busy }: {
    question: Question; onSave: (answer: string) => void; busy: boolean;
}) {
    const [choice, setChoice] = useState('');
    const [text, setText] = useState('');
    const free = choice === 'どれでもない（入力する）' || choice === 'どれでもない';
    const answer = free ? text.trim() : choice;
    const choices = question.候補.filter((value): value is string => typeof value === 'string');
    const open = ['開いている', '直す待ち', '人の確認待ち'].includes(question.状態);
    const connected = question.入力の型 === 'I3' && choices.length > 0 && choices.length === question.候補.length;
    return <section><h4>{question.問いの文}</h4><p>{question.理由}</p>
        <p>答えると決まる行 {question.答えると決まる行.length} 件</p>
        {!open ? <>
            <p>{question.状態}</p>
            {question.答え != null && <RecordValues value={question.答え} />}
        </> : !connected ? <>
            <p>{question.入力の型 === 'I3' ? 'この候補の入力は未接続です' : `この入力の型は未接続です（${question.入力の型}）`}</p>
            {question.候補.length > 0 && <dl>{question.候補.map((candidate, i) =>
                <div key={i}><dt>候補 {i + 1}</dt><dd><RecordValues value={candidate} /></dd></div>)}</dl>}
        </> : <form onSubmit={e => { e.preventDefault(); if (answer && !busy) onSave(answer); }}>
            <fieldset disabled={busy}><legend>回答を選ぶ</legend>
                {choices.map(option => <button key={option} type="button" aria-pressed={choice === option}
                    onClick={() => setChoice(option)}>{option}</button>)}
                {free && <label>回答の内容<textarea maxLength={2000} value={text} onChange={e => setText(e.target.value)} /></label>}
                <button type="submit" disabled={!answer || busy}>回答を保存</button>
            </fieldset>
        </form>}
    </section>;
}
