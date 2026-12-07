import { useState } from 'react';
import type { AnswerPayload, Question } from './readingV2ViewApi';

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

const FREE_CHOICES = ['どれでもない（入力する）', 'どれでもない'];
const REVIEW_CHOICES = ['直す', 'このままでよい'];

/** 保存できなかった時は理由の文を返す（問いは開いたまま、入力も残す）。保存できたら null。 */
export type SaveAnswer = (payload: AnswerPayload) => Promise<string | null> | void;

function payloadOf(form: string, choice: string, text: string): AnswerPayload | null {
    const typed = text.trim();
    if (form === 'I6') return choice && typed ? { fields: { 選んだ: choice, 理由: typed } } : null;
    if (FREE_CHOICES.includes(choice)) return typed ? { fields: { 選んだ: choice, 文字: typed } } : null;
    return choice ? { answer: choice } : null;
}

export function QuestionDetails({ question, onSave, busy }: {
    question: Question; onSave: SaveAnswer; busy: boolean;
}) {
    const [choice, setChoice] = useState('');
    const [text, setText] = useState('');
    const [refused, setRefused] = useState('');
    const form = question.入力の型;
    const review = form === 'I6';
    const free = FREE_CHOICES.includes(choice);
    const payload = payloadOf(form, choice, text);
    const choices = question.候補.filter((value): value is string => typeof value === 'string');
    const open = ['開いている', '直す待ち', '人の確認待ち'].includes(question.状態);
    const allStrings = choices.length > 0 && choices.length === question.候補.length;
    const connected = (form === 'I3' && allStrings)
        || (review && allStrings && choices.every(option => REVIEW_CHOICES.includes(option)));
    const submit = async () => {
        if (!payload || busy) return;
        setRefused('');
        const reason = await onSave(payload);
        if (reason) setRefused(reason);
    };
    return <section><h4>{question.問いの文}</h4><p>{question.理由}</p>
        <p>答えると決まる行 {question.答えると決まる行.length} 件</p>
        {!open ? <>
            <p>{question.状態}</p>
            {question.答え != null && <RecordValues value={question.答え} />}
        </> : question.宛て === '管理' ? <>
            <p>{question.状態}</p>
            <p role="status">管理者の確認待ち（この問いは管理者宛てのため、ここでは答えられません）</p>
        </> : !connected ? <>
            <p>{form === 'I3' ? 'この候補の入力は未接続です' : `この入力の型は未接続です（${form}）`}</p>
            {question.候補.length > 0 && <dl>{question.候補.map((candidate, i) =>
                <div key={i}><dt>候補 {i + 1}</dt><dd><RecordValues value={candidate} /></dd></div>)}</dl>}
        </> : <form onSubmit={e => { e.preventDefault(); void submit(); }}>
            <fieldset disabled={busy}><legend>{review ? '指摘を確かめて選ぶ' : '回答を選ぶ'}</legend>
                {choices.map(option => <button key={option} type="button" aria-pressed={choice === option}
                    onClick={() => setChoice(option)}>{option}</button>)}
                {review && <label>理由（直す時は、どこを直すか）
                    <textarea maxLength={2000} required value={text} onChange={e => setText(e.target.value)} /></label>}
                {!review && free && <label>図面の原文（文字）
                    <textarea maxLength={2000} value={text} onChange={e => setText(e.target.value)} /></label>}
                {refused && <p role="alert">保存できませんでした。{refused}</p>}
                <button type="submit" disabled={!payload || busy}>回答を保存</button>
            </fieldset>
        </form>}
    </section>;
}
