import type { Question, ResultRow } from './readingV2ViewApi';

export function rowLocation(row: ResultRow) {
    const grid = row.場所?.通り芯の区間;
    const axes = grid?.交点?.join(' × ') || [grid?.通り, [grid?.から, grid?.まで].filter(Boolean).join('〜')].filter(Boolean).join(' ');
    return [row.階, row.場所?.頁 && `${row.場所.頁}頁`, axes].filter(Boolean).join('・') || '場所未確認';
}

export function rowHasLocation(row: ResultRow) {
    const box = row.場所?.bbox_紙pt;
    return Boolean(row.場所?.頁 && box?.length === 4 && box[0] < box[2] && box[1] < box[3]);
}

function bundle(ids: string[], questions: Question[]) {
    const groups = new Map<string, { id: string; question?: Question; count: number }>();
    for (const id of ids) {
        const question = questions.find(q => q.番号 === id);
        const key = question ? `${question.答え == null ? '未' : '済'}:${question.問いの文}` : id;
        const group = groups.get(key);
        if (group) group.count += 1;
        else groups.set(key, { id, question, count: 1 });
    }
    return [...groups.values()];
}

export function RowDetails({ row, questions, onQuestion }: {
    row: ResultRow; questions: Question[]; onQuestion: (id: string) => void;
}) {
    const diagnoses = row.読取診断 ?? [];
    return <>
        <section aria-label="場所">
            <h4>場所</h4><p>{rowLocation(row)}</p>
            {row.状態 !== '確定' && row.決まらない理由.length === 0 && diagnoses.length === 0 && <p>{row.状態}の理由は未記録です</p>}
            {row.決まらない理由.map(reason => <p key={reason}>{reason}</p>)}
            {/* 同じ文の問いは 1 つに束ねて件数を出す（読んだ値と数式が問いの列で押し下げられないように） */}
            {bundle(row.先に答える問い, questions).map(({ id, question, count }) => {
                return question ? <button key={id} type="button" onClick={() => onQuestion(id)}>
                    {question.答え == null ? '先に答える問い' : '回答を確認する'}　{question.問いの文}{count > 1 ? `（${count} 件）` : ''}
                </button> : <p key={id}>先に答える問い {id}（このまとめに詳細がありません）</p>;
            })}
        </section>
        {diagnoses.length > 0 && <section aria-label="読取の確認">
            <h4>読取の確認</h4>
            <dl>{diagnoses.map(diagnosis => <div key={JSON.stringify(diagnosis)}>
                <dt>{diagnosis.項目}</dt>
                <dd>{diagnosis.理由}</dd>
                <dd>{diagnosis.次の操作}</dd>
            </div>)}</dl>
        </section>}
        <section aria-label="読んだ値"><h4>読んだ値</h4>
            {row.読んだ値.length ? <table>
                <thead><tr><th>項目</th><th>値</th><th>出どころ・根拠</th></tr></thead>
                <tbody>{row.読んだ値.map((value, i) => <tr key={i}>
                    <td>{value.名前}</td>
                    <td>{value.値 != null && <>{value.値} {value.単位}</>}</td>
                    <td>{value.出どころ}{value.決まらない理由 && <p>{value.決まらない理由}</p>}
                        {value.根拠の位置?.頁 && <span>（{value.根拠の位置.頁}頁）</span>}
                        {(value.記録の番号 || value.問いの番号 || value.根拠の位置?.bbox_紙pt) && <details><summary>根拠の位置と番号</summary>
                            {value.根拠の位置?.bbox_紙pt && <p>紙面の枠（pt） {value.根拠の位置.bbox_紙pt.join(', ')}</p>}
                            {value.記録の番号 && <p>記録 {value.記録の番号}</p>}
                            {value.問いの番号 && <p>問い {value.問いの番号}</p>}
                        </details>}
                    </td>
                </tr>)}</tbody>
            </table> : <p>読んだ値の記録はありません</p>}
        </section>
        <section aria-label="拾い方"><h4>拾い方</h4>
            {row.拾い方.length ? <dl>{row.拾い方.map((rule, i) => <div key={i}>
                <dt>{rule.項目}</dt>
                <dd>{rule.採った扱い}{rule.項目 !== '帳票の区分' && `（${rule.既定 ? '既定' : '個別指定'}）`}</dd>
            </div>)}</dl> : <p>拾い方は未記録です</p>}
        </section>
        <section><h4>数式</h4>
            {(['面積', '体積'] as const).map(name => <div key={name}><strong>{name}</strong>　{row.数式?.[name]?.式 ?? '未計算'}</div>)}
        </section>
    </>;
}
