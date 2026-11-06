'use client';

import React, { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { normalizeNumericText, PLAIN_NUMBER } from '@/utils/numericText';

export type CommitValue = number | string | null;

interface CommitFieldProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type' | 'min' | 'max'> {
    value: number | string | null | undefined;
    kind: 'number' | 'integer' | 'text';
    /** 空欄の確定の意味。remove は null（未入力）で確定、revert は元の値へ戻す */
    emptyAs: 'remove' | 'revert';
    onCommit: (value: CommitValue) => void;
    min?: number;
    /** 拒否の理由で使う項目名 */
    label?: string;
}

const toText = (value: number | string | null | undefined) => (value === null || value === undefined ? '' : String(value));

/**
 * 確定した時だけ保存する入力欄（プロパティ欄用。表のセルは EditableCell）
 *
 * 打っている間は手元の下書きを持ち、外の値（保存の応答・再取得）で崩されない。
 * blur と Enter で確定、Esc で破棄、変換中の Enter は確定しない。
 * 読めない値は保存せず元の値へ戻して理由を伝える（勝手に丸めたり 0 にしたりしない）。
 * 未確定のまま消えたら（部材の切替）確定する。key={member.id} で使う前提。
 */
export function CommitField({ value, kind, emptyAs, onCommit, min, label, onBlur, onKeyDown, title, ...rest }: CommitFieldProps) {
    const [draft, setDraft] = useState<string | null>(null);
    const [rejected, setRejected] = useState<string | null>(null);

    const latest = useRef({ draft, value, kind, emptyAs, min, label, onCommit });
    latest.current = { draft, value, kind, emptyAs, min, label, onCommit };
    // 打ち始めた時の値。確定までの間に保存値が変わったかを見る
    const seen = useRef('');

    /** leaving は blur と消える時。下書きを残せないので、保存値が変わっていれば保存せずに伝える */
    const commit = (leaving: boolean) => {
        const { draft: text, value: current, kind: k, emptyAs: empty, min: lowest, label: name, onCommit: send } = latest.current;
        if (text === null) return;
        const prefix = name ? `${name}: ` : '';
        const now = toText(current);
        // 打ち始めた後に他の人の値が届いた。そのまま送ると、見ていない値を確認なしで上書きする
        if (seen.current !== now && text.trim() !== now) {
            const shown = now === '' ? '未入力' : now;
            if (!leaving) {
                // 下書きは残す。もう一度確定した時は、今の値を見た上での変更として保存する
                seen.current = now;
                const reason = `入力中に他の変更が届きました（今の値 ${shown}）。「${text}」で保存するならもう一度確定し、やめるなら Esc を押してください`;
                setRejected(reason);
                toast.error(`${prefix}${reason}`);
                return;
            }
            latest.current.draft = null;
            setDraft(null);
            setRejected(null);
            toast.error(`${prefix}入力中に他の変更が届いたため「${text}」は保存していません（今の値 ${shown}）`);
            return;
        }
        // ここで下書きを消す。blur と Enter が続いても 2 回確定しない
        latest.current.draft = null;
        setDraft(null);
        setRejected(null);
        const reject = (reason: string) => {
            setRejected(reason);
            toast.error(`${prefix}${reason}`);
        };
        if (k === 'text') {
            const trimmed = text.trim();
            if (trimmed === '') {
                if (empty === 'remove' && toText(current) !== '') send(null);
                return;
            }
            if (trimmed !== toText(current)) send(trimmed);
            return;
        }
        const normalized = normalizeNumericText(text);
        if (normalized === '') {
            if (empty === 'remove' && toText(current) !== '') send(null);
            return;
        }
        if (!PLAIN_NUMBER.test(normalized)) return reject(`「${text}」は数値として読めません`);
        const parsed = Number(normalized);
        if (!Number.isFinite(parsed)) return reject('値が大きすぎます');
        if (k === 'integer' && !Number.isInteger(parsed)) return reject(`「${text}」は整数で入力してください`);
        if (lowest !== undefined && parsed < lowest) return reject(`${lowest} 以上で入力してください（${parsed}）`);
        if (parsed !== (current === null || current === undefined || current === '' ? null : Number(current))) send(parsed);
    };

    const commitRef = useRef(commit);
    commitRef.current = commit;
    useEffect(() => () => commitRef.current(true), []);

    return (
        <input
            {...rest}
            type="text"
            inputMode={kind === 'text' ? undefined : 'decimal'}
            title={rejected ?? title}
            value={draft ?? toText(value)}
            onChange={e => {
                if (latest.current.draft === null) seen.current = toText(latest.current.value);
                setDraft(e.target.value);
                latest.current.draft = e.target.value;
                setRejected(null);
            }}
            onBlur={e => {
                commit(true);
                onBlur?.(e);
            }}
            onKeyDown={e => {
                onKeyDown?.(e);
                const native = e.nativeEvent;
                if (native.isComposing || native.keyCode === 229) return;
                if (e.key === 'Enter') {
                    e.preventDefault();
                    commit(false);
                } else if (e.key === 'Escape') {
                    latest.current.draft = null;
                    setDraft(null);
                    setRejected(null);
                }
            }}
        />
    );
}
