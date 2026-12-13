import { useState, type ReactNode } from 'react';
import type { AnswerField, AnswerFields, AnswerPayload, ManualKey, Question } from './readingV2ViewApi';
import { GapPick, OutlinePick, PointPick, type LoadCrop } from './PickForms';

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

/** 回答の欄を囲む form。保存できなかった理由は欄の下に出し、入力は残す。 */
function SaveForm({ legend, payload, onSave, busy, children }: {
    legend: string; payload: AnswerPayload | null; onSave: SaveAnswer; busy: boolean; children: ReactNode;
}) {
    const [refused, setRefused] = useState('');
    const submit = async () => {
        if (!payload || busy) return;
        setRefused('');
        const reason = await onSave(payload);
        if (reason) setRefused(reason);
    };
    return <form onSubmit={e => { e.preventDefault(); void submit(); }}>
        <fieldset disabled={busy}><legend>{legend}</legend>
            {children}
            {refused && <p role="alert">保存できませんでした。{refused}</p>}
            <button type="submit" disabled={!payload || busy}>回答を保存</button>
        </fieldset>
    </form>;
}

type FormProps<K extends AnswerField['種類']> = {
    field: Extract<AnswerField, { 種類: K }>; onSave: SaveAnswer; busy: boolean;
};

/** I1。縮尺は分母、高さ・厚さは mm の一欄。単位を欄の横に示す。 */
function NumberForm({ field, onSave, busy }: FormProps<'縮尺' | '高さ' | '厚さ'>) {
    const [value, setValue] = useState('');
    const scale = field.種類 === '縮尺';
    const typed = value.trim();
    const label = scale ? '縮尺の分母' : `${field.対象 ?? ''}の${field.種類}`;
    return <SaveForm legend="数値を入力する" payload={typed ? { answer: typed } : null} onSave={onSave} busy={busy}>
        <label>{label}{scale && ' 1/'}
            <input inputMode={scale ? 'numeric' : 'decimal'} maxLength={40} value={value}
                onChange={e => setValue(e.target.value)} />{scale ? '' : ` ${field.単位}`}</label>
        <p>{field.決まり}</p>
    </SaveForm>;
}

function GridForm({ field, onSave, busy }: FormProps<'通り芯'>) {
    const [choice, setChoice] = useState('');
    const [name, setName] = useState('');
    const usingLine = choice === field.使う;
    const typed = name.trim();
    const payload: AnswerPayload | null = usingLine && typed ? { fields: { 選んだ: choice, 文字: typed } }
        : choice === field.使わない ? { fields: { 選んだ: choice } } : null;
    return <SaveForm legend="通り芯に使うか選ぶ" payload={payload} onSave={onSave} busy={busy}>
        {[field.使う, field.使わない].map(option => <button key={option} type="button" aria-pressed={choice === option}
            onClick={() => setChoice(option)}>{option}</button>)}
        {usingLine && <label>通り芯の名前
            <input type="text" placeholder="例 X1" maxLength={2000} value={name} onChange={e => setName(e.target.value)} />
        </label>}
    </SaveForm>;
}

function CandidateForm({ field, onSave, busy }: FormProps<'候補から選ぶ'>) {
    const [choice, setChoice] = useState('');
    return <SaveForm legend="原図で確かめた候補を選ぶ" payload={choice ? { fields: { 選んだ: choice } } : null}
        onSave={onSave} busy={busy}>
        <p>{field.案内}</p>
        {field.候補.map(option => <button key={option} type="button" aria-pressed={choice === option}
            onClick={() => setChoice(option)}>{option}</button>)}
    </SaveForm>;
}

const MANUAL_LABELS: Record<ManualKey, string> = {
    数量: '数量', 単位: '単位', 図番: '図番', 計算式: '計算式（数と＋－×÷・括弧）',
    通り: '通り（記録に無いので入力）', 切り出し: '切り出し（図面上の場所を示す参照。記録に無いので入力）',
};

/** 第11段の手拾い（I7）。数量・単位・図番・計算式と、記録に無い時だけ通り・切り出し。 */
function ManualForm({ field, onSave, busy }: FormProps<'手拾い'>) {
    const [values, setValues] = useState<Partial<Record<ManualKey, string>>>(
        { 単位: field.単位[0] ?? '', 図番: field.図番 ?? '' });
    const filled = Object.fromEntries(field.要る欄
        .map(key => [key, (values[key] ?? '').trim()] as const).filter(([, v]) => v)) as AnswerFields;
    const complete = field.要る欄.every(key => filled[key]);
    const set = (key: ManualKey) => (e: { target: { value: string } }) => setValues({ ...values, [key]: e.target.value });
    return <SaveForm legend="手拾いした数量と根拠" payload={complete ? { fields: filled } : null} onSave={onSave} busy={busy}>
        {field.要る欄.map(key => key === '単位'
            ? <label key={key}>単位<select value={values.単位 ?? ''} onChange={set('単位')}>
                {field.単位.map(unit => <option key={unit} value={unit}>
                    {unit}{unit === '㎡' ? '（型枠）' : unit === 'm³' ? '（コンクリート）' : ''}</option>)}
            </select></label>
            : <label key={key}>{MANUAL_LABELS[key]}
                <input maxLength={2000} inputMode={key === '数量' ? 'decimal' : undefined}
                    value={values[key] ?? ''} onChange={set(key)} />
                {key === '数量' && ` ${values.単位 ?? ''}`}</label>)}
        <p>{field.決まり}</p>
    </SaveForm>;
}

/** 第8段の線の対の行き先。部材は照合済みの候補から選び、対象外は理由を文字で送る。 */
function LineForm({ field, onSave, busy }: FormProps<'線の行き先'>) {
    const [choice, setChoice] = useState('');
    const [member, setMember] = useState('');
    const [text, setText] = useState('');
    const candidates = field.部材の候補 ?? [];
    const payload: AnswerPayload | null = choice === field.部材
        ? member ? { fields: { 選んだ: choice, 部材の番号: member } } : null
        : choice === field.対象外 && text.trim() ? { fields: { 選んだ: choice, 文字: text.trim() } } : null;
    return <SaveForm legend="線の対の行き先を選ぶ" payload={payload} onSave={onSave} busy={busy}>
        {[field.部材, field.対象外].map(option => <button key={option} type="button" aria-pressed={choice === option}
            onClick={() => setChoice(option)}>{option}</button>)}
        {choice === field.部材 && (candidates.length ? <label>行き先の部材
            <select value={member} onChange={e => setMember(e.target.value)}>
                <option value="">選んでください</option>
                {candidates.map(c => <option key={c.番号} value={c.番号}>
                    {[c.番号, c.符号, c.区分, c.階].filter(Boolean).join(' ・ ')}</option>)}
            </select></label>
            : <p role="status">同じ線・棟・階で照合できた部材の候補がありません（対象外にするか、流し直し後に答えてください）</p>)}
        {choice === field.対象外 && <label>対象外にする理由
            <textarea maxLength={2000} value={text} onChange={e => setText(e.target.value)} /></label>}
    </SaveForm>;
}

/** I6 の審査。「直す／このままでよい」と理由（訂正値が要る問いは「このままでよい」だけ）。 */
function ReviewForm({ field, onSave, busy }: FormProps<'審査'>) {
    const [choice, setChoice] = useState('');
    const [text, setText] = useState('');
    const payload = choice && text.trim() ? { fields: { 選んだ: choice, 理由: text.trim() } } : null;
    return <SaveForm legend="指摘を確かめて選ぶ" payload={payload} onSave={onSave} busy={busy}>
        {field.候補.map(option => <button key={option} type="button" aria-pressed={choice === option}
            onClick={() => setChoice(option)}>{option}</button>)}
        <label>理由（直す時は、どこを直すか）
            <textarea maxLength={2000} required value={text} onChange={e => setText(e.target.value)} /></label>
    </SaveForm>;
}

/** 第2段の複数階の高さ。階ごとに 1 階の床を 0 とした mm の整数を入れ、全部そろえて送る。 */
function FloorsForm({ field, onSave, busy }: FormProps<'階ごとの高さ'>) {
    const [values, setValues] = useState<Record<string, string>>({});
    const typed = Object.fromEntries(field.階.map(name => [name, (values[name] ?? '').trim()]));
    const complete = field.階.every(name => typed[name]);
    const known = Object.entries(field.ほかの階);
    return <SaveForm legend="各階の床の高さ" payload={complete ? { fields: { 階ごと: typed } } : null} onSave={onSave} busy={busy}>
        {field.階.map(name => <label key={name}>{name} の高さ
            <input inputMode="numeric" maxLength={40} value={values[name] ?? ''}
                onChange={e => setValues({ ...values, [name]: e.target.value })} /> {field.単位}</label>)}
        {known.length > 0 && <p>決まっている階: {known.map(([name, value]) => `${name} ${value} mm`).join('・')}</p>}
        <p>{field.決まり}</p>
    </SaveForm>;
}

const point = (p: number[]) => `(${p.map(v => Math.round(v)).join(', ')})`;

/** 第9段の小口と接する辺。辺を選び、小口・部材に接する（部材を選ぶ）・地盤に接するのどれかを選ぶ。 */
function EndsForm({ field, onSave, busy }: FormProps<'小口の辺'>) {
    const [edge, setEdge] = useState(field.辺.length === 1 ? field.辺[0].番号 : '');
    const [choice, setChoice] = useState('');
    const [member, setMember] = useState('');
    const selected = field.辺.find(item => item.番号 === edge);
    const contact = choice === '部材に接する';
    const payload: AnswerPayload | null = selected && choice && (!contact || member)
        ? { fields: { 選んだ: choice, 辺: edge, ...(contact ? { 接する部材: member } : {}) } } : null;
    return <SaveForm legend="小口と接する辺を選ぶ" payload={payload} onSave={onSave} busy={busy}>
        <label>確かめる辺<select value={edge} onChange={e => { setEdge(e.target.value); setMember(''); }}>
            <option value="">選んでください</option>
            {field.辺.map(item => <option key={item.番号} value={item.番号}>
                {`辺 ${item.番号} ${item.辺.map(point).join(' → ')}（今: ${item.接する物 ?? '未記録'}）`}</option>)}
        </select></label>
        {field.候補.map(option => <button key={option} type="button" aria-pressed={choice === option}
            onClick={() => setChoice(option)}>{option}</button>)}
        {contact && selected && (selected.接する部材の候補.length ? <label>接する部材
            <select value={member} onChange={e => setMember(e.target.value)}>
                <option value="">選んでください</option>
                {selected.接する部材の候補.map(n => <option key={n} value={n}>{n}</option>)}
            </select></label>
            : <p role="status">この辺に接する部材の候補がありません</p>)}
    </SaveForm>;
}

/** 第9段の読み直した所の値。記録された候補そのものを選ぶ（候補に無い値は受けない）。 */
function RereadForm({ field, onSave, busy }: FormProps<'読み直しの値'>) {
    const [choice, setChoice] = useState('');
    return <SaveForm legend="読み直した値を選ぶ" payload={choice ? { fields: { 候補の番号: choice } } : null}
        onSave={onSave} busy={busy}>
        {field.候補.map(option => <div key={option.番号}>
            <button type="button" aria-pressed={choice === option.番号} onClick={() => setChoice(option.番号)}>
                候補 {option.番号}</button>
            <RecordValues value={option.値} />
        </div>)}
    </SaveForm>;
}

function FieldForm({ field, onSave, busy, loadCrop }: {
    field: AnswerField; onSave: SaveAnswer; busy: boolean; loadCrop?: LoadCrop;
}) {
    switch (field.種類) {
        case '図の点': case '足りない線': case '外周':
            if (!loadCrop) return <p>この問いは図の上で指して答えます（図を読み込めません）</p>;
            if (field.種類 === '図の点') return <PointPick material={field.材料} loadCrop={loadCrop} onSave={onSave} busy={busy} />;
            if (field.種類 === '足りない線') return <GapPick material={field.材料} loadCrop={loadCrop} onSave={onSave} busy={busy} />;
            return <OutlinePick material={field.材料} loadCrop={loadCrop} onSave={onSave} busy={busy} />;
        case '審査': return <ReviewForm field={field} onSave={onSave} busy={busy} />;
        case '通り芯': return <GridForm field={field} onSave={onSave} busy={busy} />;
        case '候補から選ぶ': return <CandidateForm field={field} onSave={onSave} busy={busy} />;
        case '階ごとの高さ': return <FloorsForm field={field} onSave={onSave} busy={busy} />;
        case '小口の辺': return <EndsForm field={field} onSave={onSave} busy={busy} />;
        case '読み直しの値': return <RereadForm field={field} onSave={onSave} busy={busy} />;
        case '手拾い': return <ManualForm field={field} onSave={onSave} busy={busy} />;
        case '線の行き先': return <LineForm field={field} onSave={onSave} busy={busy} />;
        case '未接続': return <p>この問いは画面からは答えられません。{field.理由}</p>;
        default: return <NumberForm field={field} onSave={onSave} busy={busy} />;
    }
}

export function QuestionDetails({ question, onSave, busy, loadCrop }: {
    question: Question; onSave: SaveAnswer; busy: boolean;
    /** 図の上で指す問い（I2）の切り出しと、画素を紙の pt に直す材料を読む。 */
    loadCrop?: LoadCrop;
}) {
    const [choice, setChoice] = useState('');
    const [text, setText] = useState('');
    const form = question.入力の型;
    const review = form === 'I6';
    const free = FREE_CHOICES.includes(choice);
    const payload = payloadOf(form, choice, text);
    const choices = question.候補.filter((value): value is string => typeof value === 'string');
    const open = ['開いている', '直す待ち', '人の確認待ち'].includes(question.状態);
    const allStrings = choices.length > 0 && choices.length === question.候補.length;
    const field = question.答える欄;
    const connected = (form === 'I3' && allStrings)
        || (review && allStrings && choices.every(option => REVIEW_CHOICES.includes(option)));
    return <section><h4>{question.問いの文}</h4><p>{question.理由}</p>
        <p>答えると決まる行 {question.答えると決まる行.length} 件</p>
        {!open ? <>
            <p>{question.状態}</p>
            {question.答え != null && <RecordValues value={question.答え} />}
        </> : question.宛て === '管理' ? <>
            <p>{question.状態}</p>
            <p role="status">管理者の確認待ち（この問いは管理者宛てのため、ここでは答えられません）</p>
        </> : field ? <FieldForm field={field} onSave={onSave} busy={busy} loadCrop={loadCrop} />
        : !connected ? <>
            <p>{form === 'I3' ? 'この候補の入力は未接続です' : `この入力の型は未接続です（${form}）`}</p>
            {question.候補.length > 0 && <dl>{question.候補.map((candidate, i) =>
                <div key={i}><dt>候補 {i + 1}</dt><dd><RecordValues value={candidate} /></dd></div>)}</dl>}
        </> : <SaveForm legend={review ? '指摘を確かめて選ぶ' : '回答を選ぶ'} payload={payload} onSave={onSave} busy={busy}>
            {choices.map(option => <button key={option} type="button" aria-pressed={choice === option}
                onClick={() => setChoice(option)}>{option}</button>)}
            {review && <label>理由（直す時は、どこを直すか）
                <textarea maxLength={2000} required value={text} onChange={e => setText(e.target.value)} /></label>}
            {!review && free && <label>図面の原文（文字）
                <textarea maxLength={2000} value={text} onChange={e => setText(e.target.value)} /></label>}
        </SaveForm>}
    </section>;
}
