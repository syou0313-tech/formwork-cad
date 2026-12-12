'use client';

/**
 * 読取確認の「部材になっていない符号」の帯（2026-11-11）
 *
 * 図面に符号があるのに部材になっていない符号を、理由つきで出し、その場で決められるようにする。
 *   - 既定は閉じた 1 行（決めるもの・鉄骨・対象外にしたものの数）。3 つとも 0 なら帯を出さない
 *     （調べられなかった時の 0 件は別。帯を消さずに「調べられませんでした」と言う）
 *   - 開くと、3 つの表示（決めるもの・鉄骨・対象外にしたもの）を切り替えられる。行は符号ごとにまとめる
 *   - 「足す」は、その行の中で種類と面ごとの区分を選んでから、その符号の位置すべてに部材を足す
 *     （1 回の通信でまとめて送る。全部できるか、1 つもできないか）
 *   - 「対象外にする」は、理由を付けて対象外にする（この階の同じ符号すべて、または 1 か所だけ）。戻せる
 *   - 行を押すと、その符号の位置が原図で目立つ（印と寄せ方は ReadingDrawing）
 * 帯の高さは右の欄の 4 割までで、中で送る（下の部材の表を隠さない）。
 *
 * 帯は、階を変える・読取確認を読めなかった・3 つとも 0 になった、で外れて作り直される。作り直されても
 * 続いていないと困るものは、帯の外（画面＝ReadingReview）が持つ:
 *   - 開閉・選んでいる表示・原図で目立たせる位置（原図の印を決める）
 *   - 処理中かどうか（階ごと）。帯の中に持つと、前の処理が終わる前に、作り直された帯から同じ符号をもう一度足せる
 *   - 「区分を足す…」で開く型枠の区分と範囲の画面（帯と一緒に外れると、保存していない編集が消える）
 * この帯が持つのは、行の中の入力（足す・対象外にする）と、位置ごとの一覧の開閉だけ。
 */
import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { notifyApiError } from '@/constants/errorMessages';
import { MEMBER_TYPE_LABELS, memberTypeLabel } from '@/constants/memberTypes';
import { NO_MEMBER_CLASS_LABEL } from '@/features/face-classes/faceClassesModel';
import { useFaceClasses } from '@/features/face-classes/useFaceClasses';
import { membersApi, readingReviewApi, type MissingSymbol, type ReadingReviewData } from '@/services/api';
import { useProjectStore, type Member } from '@/store/useProjectStore';
import {
    ALL_SAME_SYMBOL, UNPLACED_VIEWS, UNPLACED_VIEW_LABELS, dismissBody, groupDismissed, groupSymbols, newMemberBodies,
    placeText, positionKey, positionText, scopeListed, symbolKey, typeSourceNote, uncheckedNote, unplacedCounts, unplacedLists,
    type DismissedGroup, type SymbolGroup, type UnplacedUi, type UnplacedView,
} from './unplacedSymbols';

interface UnplacedSymbolsBandProps {
    projectId: string;
    floorId: string;
    /** 読取確認の結果。読み直している間は、直前の結果（reloading が true） */
    data: ReadingReviewData;
    /** 読取確認を読み直している間。出している一覧は直前のものなので、操作を止める */
    reloading: boolean;
    /** この階で、足す・対象外にする・戻すの処理が走っている間（画面が階ごとに持つ）。操作を止める */
    busy: boolean;
    /** 処理を 1 つ走らせる。この階で前の処理が走っている間は始めない（画面が階ごとに止める） */
    run: (work: () => Promise<void>) => void;
    /** 承認（確定）済みの案件。サーバーが変更を断るので、最初から操作できなくする */
    approved: boolean;
    /** この階の部材（足す時の寸法の見本を引く） */
    members: Member[];
    ui: UnplacedUi;
    onOpen: (open: boolean) => void;
    onView: (view: UnplacedView) => void;
    /** 原図で目立たせる位置を変える（空で解除） */
    onFocus: (keys: string[]) => void;
    onSelectMember: (id: string) => void;
    /** 足した・対象外にした・戻した後に、読取確認を読み直す */
    onReload: () => void;
    /** 「区分を足す…」。型枠の区分と範囲の画面を開く（画面は帯の外で出す） */
    onOpenClasses: () => void;
}

type AddForm = { kind: 'add'; groupKey: string; type: string; sideClass: string; bottomClass: string };
type DismissForm = { kind: 'dismiss'; groupKey: string; reason: string; scope: string };

// 操作のボタンを隠さないよう、知らせは原図の側に出す（読取確認の画面のほかの知らせと同じ）
const TOAST_AT = { position: 'bottom-left' } as const;
const APPROVED_TITLE = '承認（確定）済みの案件は変更できません';
const STEEL_LEAD = '符号表で鉄骨の部材になっている符号です。型枠の対象外として、部材にしていません。'
    + '型枠が要る部材なら「足す」で部材にできます';
const EMPTY_TEXT: Record<UnplacedView, string> = {
    decide: '決める必要がある符号はありません',
    steel: '鉄骨の符号はありません',
    dismissed: '対象外にした符号はありません',
};
// 理由の長さの上限（サーバーの検査と同じ）
const REASON_MAX = 200;
/** 対象外の欄を開いている間に一覧が変わって、選んでいた位置が無くなった時の知らせ */
export const SELECTED_POSITION_GONE = '選んでいた位置は一覧から無くなりました。もう一度選んでください';

const FIELD = 'rounded border border-zinc-600 bg-zinc-950 px-1.5 py-0.5 text-zinc-100 '
    + 'focus:border-sky-400 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50';
const PLAIN_BUTTON = 'whitespace-nowrap rounded border border-zinc-600 px-2 py-0.5 text-zinc-100 '
    + 'hover:bg-zinc-700 disabled:cursor-not-allowed disabled:opacity-40';
const ADD_BUTTON = 'whitespace-nowrap rounded bg-emerald-800 px-2 py-0.5 text-emerald-50 '
    + 'hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-40';
const DISMISS_BUTTON = 'whitespace-nowrap rounded bg-amber-800 px-2 py-0.5 text-amber-50 '
    + 'hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-40';

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

/** 出している一覧が古い時の断り方（その符号・その印がもう無い）。読み直せば直る */
function listIsStale(error: unknown): boolean {
    const status = statusOf(error);
    return status === 404 || status === 409 || status === 422;
}

/**
 * 結果が分からない失敗（応答が無い・サーバーの中の誤り）。サーバーでは済んでいるかもしれない。
 * サーバーが 400 番台で断った時は、何も変わっていないと分かる
 */
function outcomeUnknown(error: unknown): boolean {
    const status = statusOf(error);
    return status === undefined || status >= 500;
}

export function UnplacedSymbolsBand({
    projectId, floorId, data, reloading, busy, run, approved, members, ui, onOpen, onView, onFocus, onReload, onOpenClasses, onSelectMember,
}: UnplacedSymbolsBandProps) {
    const setFloorMembers = useProjectStore(s => s.setFloorMembers);
    const lists = useMemo(() => unplacedLists(data), [data]);
    const counts = unplacedCounts(lists);
    const groups = useMemo<Array<SymbolGroup | DismissedGroup>>(
        () => (ui.view === 'dismissed' ? groupDismissed(lists.dismissed) : groupSymbols(lists[ui.view])),
        [lists, ui.view]);

    // 行の中で開いている入力（足す・対象外にする）。1 度に 1 行だけ
    const [openForm, setForm] = useState<AddForm | DismissForm | null>(null);
    // 位置ごとの一覧を開いている行
    const [expanded, setExpanded] = useState<Set<string>>(new Set());
    const [query, setQuery] = useState('');
    const [limit, setLimit] = useState(30);
    const visible = useMemo(() => {
        const term = symbolKey(query);
        return term ? groups.filter(group => symbolKey(group.label).includes(term)) : groups;
    }, [groups, query]);
    // 「足す」「対象外にする」の欄は行のすぐ下に開く。帯は高さに上限があって中で送るので、下の方の行で開くと
    // 欄が見えない所に出る（2026-11-11 実画面で確認）。開いた時に、帯の中で見える所まで送る
    const revealForm = useCallback((node: HTMLDivElement | null) => {
        node?.scrollIntoView?.({ block: 'nearest' });
    }, []);
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);

    // 欄を開いている間に一覧が読み直されて、その行（または、対象外の欄で選んでいた位置）が無くなることがある
    // （別の画面で対象外にした・近くに同じ符号の部材ができた）。その欄は閉じる。選んでいた位置が無くなった時は、
    // そう知らせる。開いたままにすると、同じボタンが、残っている別の位置を対象外にしてしまう（位置の取り違え）
    const openFormGroup = openForm ? groups.find(group => group.key === openForm.groupKey) : undefined;
    const openFormGone = openForm !== null
        && (!openFormGroup || (openForm.kind === 'dismiss' && !scopeListed(openFormGroup, openForm.scope)));
    const selectedPositionGone = openFormGone && openForm?.kind === 'dismiss' && openForm.scope !== ALL_SAME_SYMBOL;
    useEffect(() => {
        if (!openFormGone) return;
        setForm(null);
        if (selectedPositionGone) toast.warning(SELECTED_POSITION_GONE, TOAST_AT);
    }, [openFormGone, selectedPositionGone]);
    // 無くなった行・位置の欄は、閉じる処理を待たずに、この描画から出さない
    const form = openFormGone ? null : openForm;

    // 区分の一覧は、「足す」を開いた時に初めて読む（開かない間は読みに行かない）
    const faceClasses = useFaceClasses(form?.kind === 'add' ? projectId : null);

    const tabsId = useId();
    const panelId = useId();

    if (counts.decide + counts.steel + counts.dismissed === 0) {
        // 調べられなかった時（図面の文字が無い・図面と部材の位置を対応付けられない）の 0 件は「無い」ではない。
        // 帯を消さずに、調べられなかったと言う。調べて 0 件だった時は、帯そのものを出さない
        const unchecked = uncheckedNote(data);
        if (unchecked === null) {
            if (!data.source_id) return null;
            return <p className="border-b border-zinc-800 px-2 py-1 text-xs text-zinc-300">
                {data.missing_summary?.checked
                    ? 'この取込元で読み取れた符号に、拾い漏れの候補はありません。'
                    : 'この取込元の拾い漏れは照合できていません。'}
            </p>;
        }
        return (
            <div role="region" aria-label="部材になっていない符号"
                className="shrink-0 border-b border-zinc-800 bg-zinc-900/60 px-2 py-1 text-xs text-zinc-300">
                <span className="font-semibold text-zinc-200">部材になっていない符号:{' '}</span>
                <span role="note">{unchecked}</span>
            </div>
        );
    }

    const needsDecision = counts.decide > 0;
    // 処理中と読み直しの間は、どの操作も受けない（同じ符号を二度足す・二度対象外にするのを防ぐ）
    const locked = busy || reloading;
    const blocked = locked || approved;
    const blockedTitle = approved ? APPROVED_TITLE : undefined;

    const focused = new Set(ui.focus);
    const groupFocused = (group: SymbolGroup) => group.items.length > 0 && ui.focus.length === group.items.length
        && group.items.every(item => focused.has(positionKey(item)));
    const positionFocused = (item: MissingSymbol) => ui.focus.length === 1 && ui.focus[0] === positionKey(item);

    const selectView = (view: UnplacedView) => {
        if (view === ui.view) return;
        setQuery('');
        setLimit(30);
        setForm(null);
        onView(view);
    };

    const toggleExpanded = (key: string) => setExpanded(current => {
        const next = new Set(current);
        if (next.has(key)) next.delete(key); else next.add(key);
        return next;
    });

    const openAdd = (group: SymbolGroup) => setForm({
        kind: 'add', groupKey: group.key, type: group.items[0].type, sideClass: '', bottomClass: '',
    });

    /** 対象外にする入力を開く。同じ行の入力が開いていれば、打った理由を残して範囲だけを変える */
    const openDismiss = (group: SymbolGroup, scope: string) => setForm(current => (
        current?.kind === 'dismiss' && current.groupKey === group.key
            ? { ...current, scope }
            : {
                kind: 'dismiss', groupKey: group.key, scope,
                reason: data.dismiss_reasons?.[group.items[0].reason] ?? '',
            }
    ));

    /** 階の部材をサーバーから読み直して、表に出す。読めなかった時は、その誤りを返す */
    const reloadMembers = async (): Promise<{ failed: false } | { failed: true; error: unknown }> => {
        try {
            const listed = await membersApi.list(floorId);
            setFloorMembers(floorId, listed.data.members);
            return { failed: false };
        } catch (error) {
            return { failed: true, error };
        }
    };

    const confirmAdd = (group: SymbolGroup, choice: AddForm) => {
        if (blocked) return;
        const count = group.items.length;
        run(async () => {
            try {
                // その符号の位置すべてを、1 回の通信で足す（全部できるか、1 つもできないか）。
                // 位置ごとに分けて送らない: 途中で止まると、一部だけ足された状態が残る
                const bodies = newMemberBodies(group, members, choice);
                if (data.source_id && data.source_sha256 && data.candidates_sha256) {
                    await membersApi.bulkCreateMembers(floorId, bodies, {
                        source_id: data.source_id, source_sha256: data.source_sha256,
                        candidates_sha256: data.candidates_sha256,
                    });
                } else {
                    await membersApi.bulkCreateMembers(floorId, bodies);
                }
            } catch (error) {
                if (!outcomeUnknown(error)) {
                    // サーバーが断った（400 番台）＝ 1 つも足されていない。知らせるだけ
                    notifyApiError(error, { fallback: '部材を追加できませんでした' });
                    if (data.candidates_sha256 && listIsStale(error)) {
                        await reloadMembers();
                        onReload();
                    }
                    return;
                }
                // 応答が無い・サーバーの中の誤り＝足せたかどうかが分からない。一覧をそのままにすると、足されているのに
                // 残って見える符号をもう一度足せてしまう（同じ位置に部材が二重）。階の部材と読取確認を読み直してから知らせる
                const reloaded = await reloadMembers();
                onReload();
                notifyApiError(error, {
                    fallback: '部材を追加できませんでした',
                    prefix: reloaded.failed
                        ? `${group.label} を足せたかどうかを確かめられませんでした。一覧も読み直せませんでした。画面を読み込み直して確かめてください: `
                        : `${group.label} を足せたかどうかを確かめられませんでした。一覧を読み直しました: `,
                });
                return;
            }
            // 足した部材を表に出す。サーバーの一覧を読み直す（足している間に直した別の部材を、古い値で戻さない）
            const reloaded = await reloadMembers();
            if (reloaded.failed) {
                notifyApiError(reloaded.error, { message: '部材は足しましたが、表を読み直せませんでした。画面を読み込み直してください' });
            }
            onReload();
            toast.success(`${group.label} を ${count} か所足しました。位置と寸法を確かめてください`, TOAST_AT);
            if (mounted.current) {
                setForm(null);
                onFocus([]);
            }
        });
    };

    const confirmDismiss = (group: SymbolGroup, input: DismissForm) => {
        const body = dismissBody(group, input.scope, input.reason);
        if (blocked || !body) return;
        run(async () => {
            try {
                await readingReviewApi.dismissSymbol(floorId, data.source_id ? {
                    ...body, source_id: data.source_id,
                    ...(data.source_sha256 ? { source_sha256: data.source_sha256 } : {}),
                    ...(data.candidates_sha256 ? { candidates_sha256: data.candidates_sha256 } : {}),
                } : body);
            } catch (error) {
                notifyApiError(error, { fallback: '対象外にできませんでした' });
                if (listIsStale(error)) onReload();
                return;
            }
            toast.success(body.all_same_symbol
                ? `${group.label} を ${group.items.length} か所とも対象外にしました`
                : `${group.label} の 1 か所を対象外にしました`, TOAST_AT);
            if (mounted.current) {
                setForm(null);
                onFocus([]);
            }
            onReload();
        });
    };

    const restore = (group: DismissedGroup) => {
        if (blocked) return;
        run(async () => {
            try {
                await readingReviewApi.restoreSymbol(floorId, group.dismissedId);
            } catch (error) {
                notifyApiError(error, { fallback: '対象外を戻せませんでした' });
                if (listIsStale(error)) onReload();
                return;
            }
            toast.success(`${group.label} を戻しました`, TOAST_AT);
            if (mounted.current) onFocus([]);
            onReload();
        });
    };

    const addFormRow = (group: SymbolGroup, input: AddForm) => {
        const count = group.items.length;
        const typeOptions = Object.keys(MEMBER_TYPE_LABELS);
        if (!typeOptions.includes(input.type)) typeOptions.push(input.type);
        // 一覧から消えた区分を選んだままにしない（読み直しで選択肢から消えた時は「指定なし」へ戻す）
        const known = (code: string) => (faceClasses.classes.some(item => item.code === code) ? code : '');
        const choice: AddForm = { ...input, sideClass: known(input.sideClass), bottomClass: known(input.bottomClass) };
        const source = typeSourceNote(group.items[0]);
        const hasSample = group.items.some(item => members.some(member => member.id === item.sample_member_id));
        const otherIds = new Set(group.items.flatMap(item => item.other_source_member_ids ?? []));
        const others = members.filter(member => otherIds.has(member.id) && !member.is_deleted);
        const classSelect = (field: 'sideClass' | 'bottomClass', name: string) => (
            <label className="flex items-center gap-1">
                <span>{name}</span>
                <select aria-label={`${group.label} の${name}`} value={choice[field]} disabled={blocked}
                    onChange={event => setForm({ ...input, [field]: event.target.value })} className={`${FIELD} max-w-[13rem]`}>
                    <option value="">{NO_MEMBER_CLASS_LABEL}</option>
                    {faceClasses.classes.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
                </select>
            </label>
        );
        return (
            <tr className="border-b border-zinc-800 bg-zinc-900/80">
                <td colSpan={4} className="px-2 py-1.5">
                    <div role="group" aria-label={`${group.label} を部材として足す`} ref={revealForm}
                        className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        {otherIds.size > 0 && <div className="basis-full rounded border border-amber-700 px-2 py-1 text-amber-200">
                            別の取込元にも近い位置に同じ符号があります。追加する前に同じ部材か比べてください。
                            {others.map((member, i) => <button key={member.id} type="button" className="mx-1 underline"
                                disabled={locked} onClick={() => onSelectMember(member.id)}>
                                {member.name} の原図を見る（{i + 1}）
                            </button>)}
                        </div>}
                        <label className="flex items-center gap-1">
                            <span>種類</span>
                            <select aria-label={`${group.label} の種類`} value={input.type} disabled={blocked}
                                onChange={event => setForm({ ...input, type: event.target.value })} className={FIELD}>
                                {typeOptions.map(type => <option key={type} value={type}>{memberTypeLabel(type)}</option>)}
                            </select>
                        </label>
                        {classSelect('sideClass', '側面の区分')}
                        {classSelect('bottomClass', '底面の区分')}
                        <button type="button" onClick={onOpenClasses} disabled={busy}
                            title="この案件の型枠の区分（デッキなど）を足す画面を開きます" className={PLAIN_BUTTON}>
                            区分を足す…
                        </button>
                        <button type="button" disabled={blocked} title={blockedTitle}
                            onClick={() => confirmAdd(group, choice)} className={`${ADD_BUTTON} font-semibold`}>
                            {count > 1 ? `${count} か所とも足す` : '1 か所を足す'}
                        </button>
                        <button type="button" disabled={busy} onClick={() => setForm(null)} className={PLAIN_BUTTON}>やめる</button>
                        <p className="basis-full text-zinc-400">
                            <span className={source.caution ? 'text-amber-300' : undefined}>{source.text}</span>
                            {hasSample
                                ? '。寸法は同じ符号の部材と同じにします'
                                : '。寸法は空のまま足します（足した後に、下の表で入れてください）'}
                            {faceClasses.status === 'loading' && '。区分の一覧を読み込んでいます…'}
                        </p>
                        {faceClasses.status === 'failed' && (
                            <p role="alert" className="basis-full text-amber-300">
                                型枠の区分の一覧を読み込めませんでした。
                                <button type="button" onClick={faceClasses.reload} className="ml-1 underline hover:text-amber-200">
                                    読み込み直す
                                </button>
                            </p>
                        )}
                    </div>
                </td>
            </tr>
        );
    };

    const dismissFormRow = (group: SymbolGroup, input: DismissForm) => {
        const count = group.items.length;
        const all = count > 1 && input.scope === ALL_SAME_SYMBOL;
        const ready = dismissBody(group, input.scope, input.reason) !== null;
        return (
            <tr className="border-b border-zinc-800 bg-zinc-900/80">
                <td colSpan={4} className="px-2 py-1.5">
                    <div role="group" aria-label={`${group.label} を対象外にする理由と範囲`} ref={revealForm}
                        className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <label className="flex min-w-[16rem] flex-1 items-center gap-1">
                            <span className="shrink-0">理由</span>
                            <input type="text" aria-label={`${group.label} を対象外にする理由`} value={input.reason}
                                maxLength={REASON_MAX} disabled={blocked} placeholder="理由を入れてください"
                                onChange={event => setForm({ ...input, reason: event.target.value })}
                                className={`${FIELD} min-w-0 flex-1`} />
                        </label>
                        {/* 1 か所だけの行は、その 1 か所を対象外にする（範囲は選ばせない） */}
                        {count > 1 && (
                            <label className="flex items-center gap-1">
                                <span>範囲</span>
                                <select aria-label={`${group.label} を対象外にする範囲`} value={input.scope} disabled={blocked}
                                    onChange={event => setForm({ ...input, scope: event.target.value })} className={FIELD}>
                                    <option value={ALL_SAME_SYMBOL}>{data.source_id ? 'この取込元' : 'この階'}の同じ符号すべて（{count} か所）</option>
                                    {group.items.map((item, index) => (
                                        <option key={`${positionKey(item)}:${index}`} value={positionKey(item)}>
                                            {index + 1} か所目だけ（{positionText(item)}）
                                        </option>
                                    ))}
                                </select>
                            </label>
                        )}
                        <button type="button" disabled={blocked || !ready}
                            title={blockedTitle ?? (ready ? undefined : '理由を入れると対象外にできます')}
                            onClick={() => confirmDismiss(group, input)} className={`${DISMISS_BUTTON} font-semibold`}>
                            {all ? `${count} か所とも対象外にする` : 'この 1 か所を対象外にする'}
                        </button>
                        <button type="button" disabled={busy} onClick={() => setForm(null)} className={PLAIN_BUTTON}>やめる</button>
                    </div>
                </td>
            </tr>
        );
    };

    const groupRows = (group: SymbolGroup | DismissedGroup) => {
        const count = group.items.length;
        const open = expanded.has(group.key);
        const selected = groupFocused(group);
        const input = form?.groupKey === group.key ? form : null;
        const dismissed = 'dismissedId' in group ? group : null;
        // 対象外にした行は、同じ符号の行が並ぶことがある（1 か所ずつ対象外にした時）。操作の名前に位置を添える
        const restoreName = dismissed && dismissed.scope === 'label' && count === 1
            ? `${group.label}（${positionText(group.items[0])}）を戻す` : `${group.label} を戻す`;
        return (
            <React.Fragment key={group.key}>
                <tr aria-selected={selected}
                    className={`cursor-pointer border-b border-zinc-800 align-top hover:bg-zinc-800/40 ${selected ? 'outline outline-1 outline-sky-500' : ''}`}
                    onClick={() => onFocus(selected ? [] : group.items.map(positionKey))}>
                    <td className="whitespace-nowrap px-2 py-1">
                        {count > 1 && (
                            <button type="button" aria-expanded={open} aria-label={`${group.label} の位置ごとの一覧`}
                                className="mr-1 w-4 text-zinc-400 hover:text-zinc-100"
                                onClick={event => { event.stopPropagation(); toggleExpanded(group.key); }}>
                                {open ? '▾' : '▸'}
                            </button>
                        )}
                        <button type="button" aria-pressed={selected} aria-label={`${group.label} の位置を原図で示す`}
                            title="押すと、この符号の位置を原図で目立たせます" className="font-semibold text-zinc-100 hover:text-sky-300"
                            onClick={event => { event.stopPropagation(); onFocus(selected ? [] : group.items.map(positionKey)); }}>
                            {group.label}
                        </button>
                        {/* 「G1A ×3」と読めるように、符号と数の間は空白の文字で空ける */}
                        {count > 1 && <span className="text-zinc-400"> ×{count}</span>}
                    </td>
                    {/* 決まった理由の文は 1 行で出す（折り返すと行が 2 段になり、帯に入る行が半分になる）。
                        人が入れた「対象外にした理由」は長いことがあるので折り返す */}
                    <td className={`px-2 py-1 text-zinc-200 ${dismissed ? '' : 'whitespace-nowrap'}`}>{group.reasonText}</td>
                    <td className="whitespace-nowrap px-2 py-1 text-zinc-300">
                        {placeText(group)}
                        {/* まとめて対象外にした印は、その時にあった位置にだけ当たる（後から出た同じ符号には当たらない） */}
                        {dismissed?.scope === 'symbol' && count > 1 && <span className="ml-1 text-zinc-400">（まとめて対象外）</span>}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1 text-right">
                        {!dismissed && (
                            <button type="button" aria-label={`${group.label} を足す`} disabled={blocked} title={blockedTitle}
                                onClick={event => { event.stopPropagation(); openAdd(group); }} className={ADD_BUTTON}>
                                足す
                            </button>
                        )}
                        {!dismissed && ui.view === 'decide' && (
                            <button type="button" aria-label={`${group.label} を対象外にする`} disabled={blocked} title={blockedTitle}
                                onClick={event => {
                                    event.stopPropagation();
                                    openDismiss(group, count > 1 ? ALL_SAME_SYMBOL : positionKey(group.items[0]));
                                }}
                                className={`${PLAIN_BUTTON} ml-1.5`}>
                                対象外にする
                            </button>
                        )}
                        {dismissed && (
                            <button type="button" aria-label={restoreName} disabled={blocked} title={blockedTitle}
                                onClick={event => { event.stopPropagation(); restore(dismissed); }} className={PLAIN_BUTTON}>
                                戻す
                            </button>
                        )}
                    </td>
                </tr>
                {input?.kind === 'add' && !dismissed && addFormRow(group, input)}
                {input?.kind === 'dismiss' && !dismissed && dismissFormRow(group, input)}
                {open && count > 1 && group.items.map((item, index) => {
                    const here = positionFocused(item);
                    const place = positionText(item);
                    return (
                        <tr key={`${positionKey(item)}:${index}`} aria-selected={here}
                            className={`cursor-pointer border-b border-zinc-800/60 text-zinc-300 hover:bg-zinc-800/40 ${here ? 'outline outline-1 outline-sky-500' : ''}`}
                            onClick={() => onFocus(here ? [] : [positionKey(item)])}>
                            <td className="whitespace-nowrap py-0.5 pl-8 pr-2 text-zinc-400">{index + 1} か所目</td>
                            <td className="px-2 py-0.5 text-zinc-400">{item.symbol !== group.label ? item.symbol : ''}</td>
                            <td className="whitespace-nowrap px-2 py-0.5">
                                <button type="button" aria-pressed={here}
                                    aria-label={`${group.label} の ${index + 1} か所目（${place}）を原図で示す`}
                                    className="hover:text-sky-300"
                                    onClick={event => { event.stopPropagation(); onFocus(here ? [] : [positionKey(item)]); }}>
                                    {place}
                                </button>
                            </td>
                            <td className="whitespace-nowrap px-2 py-0.5 text-right">
                                {!dismissed && ui.view === 'decide' && (
                                    <button type="button" disabled={blocked} title={blockedTitle}
                                        aria-label={`${group.label} の ${index + 1} か所目（${place}）のこの 1 か所だけ対象外にする`}
                                        onClick={event => { event.stopPropagation(); openDismiss(group, positionKey(item)); }}
                                        className={PLAIN_BUTTON}>
                                        この 1 か所だけ対象外にする
                                    </button>
                                )}
                            </td>
                        </tr>
                    );
                })}
            </React.Fragment>
        );
    };

    const tabKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>) => {
        const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
        if (step === 0) return;
        event.preventDefault();
        const next = UNPLACED_VIEWS[(UNPLACED_VIEWS.indexOf(ui.view) + step + UNPLACED_VIEWS.length) % UNPLACED_VIEWS.length];
        selectView(next);
        document.getElementById(`${tabsId}-${next}`)?.focus();
    };

    return (
        <div role="region" aria-label="部材になっていない符号"
            className={`shrink-0 border-b border-zinc-800 text-xs ${needsDecision ? 'bg-red-950/30' : 'bg-zinc-900/60'} ${ui.open ? 'flex max-h-[40%] min-h-0 flex-col' : ''}`}>
            <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 px-2 py-1">
                {/* 末尾の空白は、帯の文字を「部材になっていない符号: 決めるもの…」と読める形にそろえるため */}
                <span className={`font-semibold ${needsDecision ? 'text-red-300' : 'text-zinc-200'}`}>
                    {data.source_id ? '拾い漏れの確認　この取込元の未登録符号' : '部材になっていない符号: '}
                </span>
                {ui.open ? (
                    <span role="tablist" aria-label="部材になっていない符号の表示" className="flex flex-wrap items-center gap-1">
                        {UNPLACED_VIEWS.map(view => {
                            const selected = ui.view === view;
                            return (
                                <button key={view} type="button" role="tab" id={`${tabsId}-${view}`} aria-selected={selected}
                                    aria-controls={panelId} tabIndex={selected ? 0 : -1} onKeyDown={tabKeyDown}
                                    onClick={() => selectView(view)}
                                    className={`whitespace-nowrap rounded px-2 py-0.5 ${selected
                                        ? 'bg-zinc-100 font-semibold text-zinc-900'
                                        : `bg-zinc-800 hover:bg-zinc-700 ${view === 'decide' && needsDecision ? 'text-red-300' : 'text-zinc-200'}`}`}>
                                    {UNPLACED_VIEW_LABELS[view]} {counts[view]} か所
                                </button>
                            );
                        })}
                    </span>
                ) : (
                    <span className="text-zinc-300">
                        {needsDecision
                            ? <span className="font-semibold text-red-300">決めるもの {counts.decide} か所</span>
                            : <span>決める必要がある符号はありません</span>}
                        ・<span>鉄骨 {counts.steel} か所（型枠の対象外）</span>
                        ・<span>対象外にしたもの {counts.dismissed} か所</span>
                    </span>
                )}
                {busy && <span className="text-zinc-400">処理しています…</span>}
                {!busy && reloading && <span className="text-zinc-400">読み直しています…</span>}
                {ui.open && (groups.length > 30 || query) && <>
                    <input type="search" value={query} className="w-32 rounded border border-zinc-600 bg-zinc-950 px-2 py-1"
                        aria-label="未登録の符号を絞り込み" placeholder="符号で絞り込み" onChange={event => {
                            setQuery(event.target.value);
                            setLimit(30);
                            onFocus([]);
                        }} />
                    <span aria-live="polite">{visible.length} 行が該当</span>
                </>}
                <button type="button" aria-expanded={ui.open} aria-controls={ui.open ? panelId : undefined}
                    aria-label={`部材になっていない符号を${ui.open ? '閉じる' : '開く'}`}
                    onClick={() => { if (ui.open) setForm(null); onOpen(!ui.open); }}
                    className="ml-auto whitespace-nowrap rounded bg-zinc-800 px-2 py-0.5 text-zinc-100 hover:bg-zinc-700">
                    {ui.open ? '閉じる' : '開く'}
                </button>
            </div>
            {/* 帯の高さは右の欄の 4 割まで（上の max-h-[40%]）で、一覧はこの中で送る。
                36vh は、割合の高さが効かない環境でも下の部材の表を残すための上限（ふつうの画面では 4 割の方が先に効く） */}
            {ui.open && (
                <div id={panelId} role="tabpanel" aria-labelledby={`${tabsId}-${ui.view}`}
                    className="max-h-[36vh] min-h-0 flex-1 overflow-auto border-t border-zinc-800 bg-zinc-950/70">
                    {visible.length === 0 ? (
                        <p className="px-2 py-2 text-zinc-400">{query ? '該当する符号はありません' : EMPTY_TEXT[ui.view]}</p>
                    ) : (
                        <>
                            {ui.view === 'steel' && <p className="px-2 py-1 text-zinc-300">{STEEL_LEAD}</p>}
                            <table className="w-full min-w-[40rem] border-collapse">
                                <thead className="sticky top-0 z-10 bg-zinc-900 text-zinc-400">
                                    <tr>
                                        <th className="px-2 py-1 text-left font-medium">符号</th>
                                        <th className="px-2 py-1 text-left font-medium">
                                            {ui.view === 'dismissed' ? '対象外にした理由' : '理由'}
                                        </th>
                                        <th className="px-2 py-1 text-left font-medium">位置</th>
                                        <th className="px-2 py-1" aria-label="操作" />
                                    </tr>
                                </thead>
                                <tbody>{visible.slice(0, limit).map(groupRows)}</tbody>
                            </table>
                            {visible.length > limit && <button type="button" className={`m-2 ${PLAIN_BUTTON}`}
                                onClick={() => setLimit(limit + 30)}>
                                続きを表示（残り {visible.length - limit} 行）
                            </button>}
                        </>
                    )}
                </div>
            )}
        </div>
    );
}
