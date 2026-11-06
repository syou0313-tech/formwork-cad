'use client';

import React, { useCallback, useEffect, useRef } from 'react';
import { useProjectStore, type MemberConflictRow } from '@/store/useProjectStore';
import { memberFieldLabel, memberFieldValueText } from '@/constants/memberFieldLabels';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

const showValue = (row: MemberConflictRow, value: unknown) =>
    memberFieldValueText(row.field, row.propertyKey, value);

/**
 * 他の人の変更と重なって止まった保存の確認画面。
 * 他の人の値を黙って上書きしない。「見ていた値／現在の保存値／あなたの入力」を並べ、選んでもらう。
 * 何も保存していないことを最初に伝える。Esc は「保存しない」と同じ（保存側には倒さない）。
 */
export function MemberConflictDialog() {
    const group = useProjectStore(s => s.memberConflicts[0]);
    const rest = useProjectStore(s => s.memberConflicts.length - 1);
    const resolve = useProjectStore(s => s.resolveMemberConflict);

    const discard = useCallback(() => {
        if (group) void resolve(group.id, 'discard');
    }, [group, resolve]);
    useEscapeToClose(discard, !!group);

    // フォーカスを確認画面へ移す。表のセルに残ると、続けて打った文字と Enter が裏の部材へ入る。
    // 既定は保存しない側。閉じたら元の場所へ戻す
    const safeButton = useRef<HTMLButtonElement | null>(null);
    const groupId = group?.id;
    useEffect(() => {
        if (groupId === undefined) return;
        const previous = document.activeElement as HTMLElement | null;
        safeButton.current?.focus();
        return () => {
            if (previous?.isConnected) previous.focus();
        };
    }, [groupId]);

    if (!group) return null;

    const conflictedMembers = new Set(group.conflicts.map(row => row.memberId));
    const others = group.items.filter(item => {
        const conflictedFields = group.conflicts.filter(row => row.memberId === item.memberId).length;
        const fieldCount = Object.entries(item.changes).reduce((sum, [field, value]) =>
            sum + (field === 'properties' ? Object.keys(value as object).length : 1), 0);
        return !conflictedMembers.has(item.memberId) || fieldCount > conflictedFields;
    }).length;

    return (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4">
            <div
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="member-conflict-title"
                className="bg-card border border-border rounded-lg shadow-xl w-full max-w-4xl max-h-[80vh] flex flex-col"
            >
                <div className="p-4 border-b border-border">
                    <h2 id="member-conflict-title" className="text-base font-bold">他の人の変更と重なりました（{group.label}）</h2>
                    <p className="text-sm text-muted-foreground mt-1">
                        {group.items.length > 1
                            ? `${group.items.length} 件の部材のどれも保存していません。1 件でも重なると全部止まります。`
                            : 'まだ保存していません。'}
                        どうするか選んでください。
                    </p>
                </div>
                <div className="overflow-auto flex-1 min-h-0">
                    <table className="w-full text-sm">
                        <thead className="sticky top-0 bg-card text-xs text-muted-foreground">
                            <tr className="border-b border-border text-left">
                                <th className="px-4 py-2 font-medium">部材</th>
                                <th className="px-4 py-2 font-medium">項目</th>
                                <th className="px-4 py-2 font-medium">見ていた値</th>
                                <th className="px-4 py-2 font-medium">現在の保存値</th>
                                <th className="px-4 py-2 font-medium">あなたの入力</th>
                            </tr>
                        </thead>
                        <tbody>
                            {group.conflicts.map(row => (
                                <tr key={`${row.memberId}:${row.field}:${row.propertyKey ?? ''}`} className="border-b border-border/50" data-conflict-row>
                                    <td className="px-4 py-2 font-medium whitespace-nowrap">{row.memberName}</td>
                                    <td className="px-4 py-2 whitespace-nowrap">{memberFieldLabel(row.field, row.propertyKey)}</td>
                                    <td className="px-4 py-2 text-muted-foreground">{showValue(row, row.expected)}</td>
                                    <td className="px-4 py-2 font-semibold text-amber-300">
                                        {row.currentMissing ? '未入力' : showValue(row, row.current)}
                                    </td>
                                    <td className="px-4 py-2">
                                        {row.field === 'input_fingerprint'
                                            ? (group.allowOverwrite ? '—' : '（確認のみ）')
                                            : showValue(row, row.requested)}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                <div className="p-4 border-t border-border flex flex-wrap items-center justify-end gap-2">
                    {rest > 0 && <span className="mr-auto text-xs text-muted-foreground">このほかに {rest} 件の確認があります</span>}
                    {!group.allowOverwrite && (
                        <span className="mr-auto text-xs text-muted-foreground">
                            他の人の変更があるため確認済みにしていません。値を確かめてから、もう一度確認してください。
                        </span>
                    )}
                    <button
                        ref={safeButton}
                        onClick={discard}
                        className="px-3 py-2 text-sm rounded bg-secondary border border-input hover:bg-accent/20"
                    >
                        {group.allowOverwrite ? '保存しない（現在の保存値を残す）' : '閉じる'}
                    </button>
                    {group.allowOverwrite && others > 0 && (
                        <button
                            onClick={() => void resolve(group.id, 'keep-others')}
                            className="px-3 py-2 text-sm rounded bg-secondary border border-input hover:bg-accent/20"
                        >
                            重なった項目は現在の保存値を残し、残りを保存
                        </button>
                    )}
                    {group.allowOverwrite && (
                        <button
                            onClick={() => void resolve(group.id, 'overwrite')}
                            className="px-3 py-2 text-sm font-medium rounded bg-amber-600 hover:bg-amber-500 text-white"
                        >
                            自分の入力で上書きして保存
                        </button>
                    )}
                </div>
            </div>
        </div>
    );
}
