/**
 * 型枠の区分と範囲（2026-11-11）
 *
 * 型枠の区分を「面ごと」に持つための画面。左に区分の一覧（最初からある普通型枠・打放型枠＋足した区分）、
 * 右にまとめて指定する決まり（階・通り芯の範囲・部材の種類・符号 → 側面／底面の区分）を並べる。
 * 区分は面積を変えない。採用済みの面積を、内訳のどの行へ入れるかだけを決める。
 *
 * - 読み書きは GET / PUT /api/projects/{id}/face-classes だけ（一覧と決まりを書く入口はここ 1 つ）
 * - 編集は画面の中だけで進め、「保存」で一覧と決まりをまとめて置き換える。保存するまで何も変わらない
 * - 断面リストの備考から出た候補は「採用する」で一覧と決まりに入る（これも保存するまで効かない）
 * - 検査はサーバーが行う。断られた理由（422 の日本語の文）をそのまま見せ、編集の内容は残す
 * - 承認（確定）済みの案件はサーバーが 409 で断る。最初から編集できなくする
 * - 保存には、読んだ時点の版（revision）を添える。ほかの画面が先に保存していた時（409・FACE_CLASSES_CHANGED）は、
 *   編集の内容を残したまま知らせ、読み直すかどうかを人が決める（読み直すと、未保存の変更は消える）
 * - それ以外の 409 は、承認済みのほかに「別の操作と重なった」（DB の同時更新）がある。どちらも符号は CONFLICT で
 *   見分けられないので、一律には編集を止めない。サーバーの理由を見せて、案件の状態を読み直す
 *   （ストアの refreshProjectStatus）。承認済みと分かれば approved が真になって編集が止まり、そうでなければ
 *   もう一度保存できる
 * - 決まりの階から、案件にもう無い階は読み込みの時に外す。階が 1 つも残らない決まりは、黙って「すべての階」に
 *   広げず、階を選ぶか「すべて」を選ぶまで保存させない
 * - 決まりの行に、保存してある決まりで区分が決まる部材の数を出す（編集中の決まりは、保存すると出る）
 * - 1 画面に収め、スクロールは左右のパネルの中だけ（1366×900・1920×900）
 * - 決まりの札は「面・区分・通り芯の範囲・符号」の段と「階・部材の種類」の段。階と種類は、選んでも幅の
 *   変わらない札（先頭の「すべて」＝何も選んでいない状態）にして、押すたびに欄の位置が動かないようにしている
 *
 * 開くのは内訳のタブの「型枠の区分と範囲」。保存できたら onSaved で内訳の行を読み直させる。
 */
'use client';

import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { memberTypeLabel } from '@/constants/memberTypes';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { faceClassesApi, type FaceClassFace, type FaceClassesResponse, type TotalKind } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import {
    EMPTY_DRAFT, FACES, FACE_LABELS, TOTAL_KINDS, TOTAL_KIND_LABELS,
    addCustomClass, addPreset, addRule, adoptSuggestion, availablePresets, buildPayload, classUsage,
    draftFromResponse, floorsLost, hasUnsavedChanges, moveRule, orderedMemberTypes, removalBlockedReason, removeClass,
    removeRule, ruleEffectNote, ruleSummary, rulesWithSavedEffect, saveBlockedReason, suggestionSummary,
    toggleListValue, updateClass, updateRule, usageText, visibleSuggestions, withGridEnd,
    type FaceClassesDraft, type RuleDraft, type RulePatch,
} from './faceClassesModel';
import { shareFaceClasses } from './useFaceClasses';

export const SAVED_MESSAGE = '型枠の区分と決まりを保存しました。内訳の行に反映されます';
/** ほかの画面が先に保存していた時の知らせ（読み直すかどうかは人が決める） */
export const CHANGED_ELSEWHERE_MESSAGE = 'ほかの画面で、この案件の型枠の区分・決まりが変更されています。'
    + '読み直すと、この画面の未保存の変更は消えます';
/** 選んでいた階がすべて削除された決まりに出す知らせ */
export const FLOORS_LOST_MESSAGE = 'この決まりの階は削除されています。階を選び直してください';
/** 保存してある決まりで区分が決まる部材が 0 件の時の文（判定できない部材も 0 件の時） */
export const NO_EFFECT_MESSAGE = 'この決まりで区分が決まる部材は 0 件です'
    + '（当てはまる部材が無いか、上の決まり・部材ごとの指定が先に当たっています）';
const LOAD_FAILED = '型枠の区分を読み込めませんでした';
const SAVE_FAILED = '型枠の区分を保存できませんでした';
// ほかの画面が先に保存していた時の 409 の符号（承認済みの案件の 409 は CONFLICT）
const CHANGED_ELSEWHERE_CODE = 'FACE_CLASSES_CHANGED';

interface FaceClassesDialogProps {
    projectId: string;
    /**
     * 承認（確定）済みの案件。サーバーが変更を断るので、編集できなくする。
     * 呼び出し側は、ストアの案件の状態（currentProject.settings.status）から作って渡すこと:
     * 保存が 409 で断られた時、この画面はストアの案件の状態を読み直す。承認済みと分かれば、ここが真になって編集が止まる
     */
    approved?: boolean;
    onClose: () => void;
    /** 保存できた後に呼ぶ（内訳の行を読み直す） */
    onSaved?: () => void;
}

const FIELD = 'rounded border border-gray-600 bg-gray-950 px-2 py-1 text-xs text-gray-100 '
    + 'focus:border-amber-400 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60';
const SMALL_BUTTON = 'shrink-0 whitespace-nowrap rounded border border-gray-600 px-2 py-1 text-xs text-gray-200 '
    + 'hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-40';
// 削除は、並びの隣のボタン（上へ・下へ）と見分けがつく色にする
const DELETE_BUTTON = 'shrink-0 whitespace-nowrap rounded border border-red-900 px-2 py-1 text-xs text-red-200 '
    + 'hover:bg-red-950/60 disabled:cursor-not-allowed disabled:border-gray-700 disabled:text-gray-500 disabled:hover:bg-transparent';
const ADD_BUTTON = 'shrink-0 whitespace-nowrap rounded border border-amber-500/70 bg-amber-400/10 px-2.5 py-1 text-xs '
    + 'font-medium text-amber-100 hover:bg-amber-400/20 disabled:cursor-not-allowed disabled:opacity-40';
// 符号・区分の名前を語の途中で折り返さない（「フェローデッ／キ」にしない）。収まらない長い語だけは途中で折る
const KEEP_WORDS = 'break-keep [overflow-wrap:anywhere]';
// 候補の帯にはじめに出す件数。これより多い時は、押して残りを出す
const SUGGESTION_PREVIEW = 3;
// 区分の一覧の列の幅（見出しと各行でそろえる）
const TOTAL_COLUMN = 'w-[12.5rem] shrink-0';
const DELETE_COLUMN = 'w-12 shrink-0';

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

/** 誤りの応答 {"error": {"code", "message", "details"}} の code */
function codeOf(error: unknown): string | undefined {
    const data = (error as { response?: { data?: unknown } } | null | undefined)?.response?.data;
    const code = (data as { error?: { code?: unknown } } | null | undefined)?.error?.code;
    return typeof code === 'string' ? code : undefined;
}

/** 選択肢に、今の値が無ければ足す（消えた通り芯・階・種類を指す決まりを、黙って別の値に見せない） */
function withCurrent(options: string[], current: string[]): string[] {
    return [...options, ...current.filter(value => value && !options.includes(value))];
}

export function FaceClassesDialog({ projectId, approved = false, onClose, onSaved }: FaceClassesDialogProps) {
    const [server, setServer] = useState<FaceClassesResponse | null>(null);
    const [draft, setDraft] = useState<FaceClassesDraft>(EMPTY_DRAFT);
    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [loadAttempt, setLoadAttempt] = useState(0);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // 保存が 409 で断られた時に、案件の状態（承認済みかどうか）を読み直す
    const refreshProjectStatus = useProjectStore(s => s.refreshProjectStatus);
    // ほかの画面が先に保存していて、保存を断られた（409・FACE_CLASSES_CHANGED）。変えられない案件とは扱わず、
    // 編集の内容を残したまま、読み直すまで保存だけを止める（読んだ時点の版が古いので、何度送っても断られる）
    const [changedElsewhere, setChangedElsewhere] = useState(false);
    // 階を選び直していない決まりがあって、保存を止めた。理由の文は今の編集の内容から作るので、選び直すと消える
    const [saveStopped, setSaveStopped] = useState(false);
    const [notice, setNotice] = useState<string | null>(null);
    // 候補が多い時に、全部を出しているか（はじめは先頭の数件だけ）
    const [allSuggestions, setAllSuggestions] = useState(false);
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);

    // 保存の途中は閉じない（結果を伝えられなくなる）
    useEscapeToClose(onClose, !busy);

    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);

    useEffect(() => {
        let active = true;
        setLoading(true);
        setLoadError(null);
        (async () => {
            try {
                const data = await faceClassesApi.get(projectId);
                if (!active) return;
                setServer(data);
                setDraft(draftFromResponse(data));
                // 読み直した内容は最新の版。前の内容について出していた「保存を止めた」「ほかの画面で変更された」は消す
                setSaveStopped(false);
                setChangedElsewhere(false);
                shareFaceClasses(projectId, data);
            } catch (e) {
                if (active) setLoadError(formatApiError(e, LOAD_FAILED));
            } finally {
                if (active) setLoading(false);
            }
        })();
        return () => { active = false; };
    }, [projectId, loadAttempt]);

    const saved = useMemo(() => (server ? draftFromResponse(server) : EMPTY_DRAFT), [server]);
    const dirty = server !== null && hasUnsavedChanges(saved, draft);
    const readOnly = approved;
    const disabled = readOnly || busy || loading || server === null;

    const edit = (change: (current: FaceClassesDraft) => FaceClassesDraft) => {
        setNotice(null);
        setDraft(change);
    };

    /** サーバーから読み直す（ほかの画面が先に保存していた時）。この画面の未保存の変更は消える */
    const reload = () => {
        setChangedElsewhere(false);
        setSaveStopped(false);
        setError(null);
        setNotice(null);
        setLoadAttempt(count => count + 1);
    };

    const save = async () => {
        if (disabled || !dirty || changedElsewhere || server === null) return;
        setError(null);
        setNotice(null);
        // 選んでいた階がすべて削除された決まりは、階を選び直すまで送らない（「すべての階」に広げない）
        if (saveBlockedReason(draft) !== null) {
            setSaveStopped(true);
            return;
        }
        setSaveStopped(false);
        setBusy(true);
        let data: FaceClassesResponse;
        try {
            // 読んだ時点の版を添える。ほかの画面が先に保存していれば、サーバーが 409 で断る
            data = await faceClassesApi.put(projectId, { ...buildPayload(draft), expected_revision: server.revision });
        } catch (e) {
            if (!mounted.current) return;
            if (statusOf(e) === 409 && codeOf(e) === CHANGED_ELSEWHERE_CODE) {
                // 変えられない案件（承認済み）とは別。編集の内容を残し、読み直すかどうかは人が決める
                setChangedElsewhere(true);
            } else {
                // サーバーの理由をそのまま見せる。直して保存し直せるよう、編集の内容は残す
                setError(formatApiError(e, SAVE_FAILED));
                // 409 は「承認済み」か「別の操作と重なった」（どちらも符号は CONFLICT）。一律には編集を止めない:
                // 重なっただけなら、もう一度保存すれば通る。案件の状態を読み直し、承認済みなら approved が真になって止まる
                if (statusOf(e) === 409) void refreshProjectStatus();
            }
            setBusy(false);
            return;
        }
        // 部材の編集の画面（側面の区分・底面の区分）と内訳の行を、保存した内容へそろえる
        shareFaceClasses(projectId, data);
        onSaved?.();
        toast.success(SAVED_MESSAGE);
        if (!mounted.current) return;
        setServer(data);
        setDraft(draftFromResponse(data));
        setNotice(SAVED_MESSAGE);
        setBusy(false);
    };

    const titleId = useId();
    const leadId = useId();
    const suggestionsId = useId();
    const classesId = useId();
    const rulesId = useId();

    const presetByCode = server?.preset_by_code ?? {};
    const presets = availablePresets(server?.presets ?? [], draft);
    const suggestions = visibleSuggestions(server?.suggestions ?? [], draft.rules);
    const shownSuggestions = allSuggestions ? suggestions : suggestions.slice(0, SUGGESTION_PREVIEW);
    const floors = server?.floors ?? [];
    const summaryContext = { classes: draft.classes, floors };
    const savedCodes = saved.classes.map(item => item.code);
    // 保存してある数（rule_effects）を今もそのまま出せる決まり（読み込んでから変えていないもの）
    const withSavedEffect = useMemo(() => rulesWithSavedEffect(saved, draft), [saved, draft]);
    // 保存を止めた理由（「決まり n」つき）。階を選び直すと消える
    const stoppedReason = saveStopped ? saveBlockedReason(draft) : null;
    const trashedInUse = draft.classes.some(item => item.members.trashed > 0);

    let statusText: string;
    if (loading) statusText = '区分と決まりを読み込んでいます…';
    else if (server === null) statusText = '読み込めていないため、変更できません';
    else if (dirty) statusText = 'まだ保存していない変更があります。保存するまで、内訳の行は変わりません';
    else if (notice) statusText = notice;
    else statusText = `区分 ${draft.classes.length} 件・決まり ${draft.rules.length} 件。変更はありません`;

    const ruleEditor = (rule: RuleDraft, index: number) => {
        const number = index + 1;
        const label = `決まり ${number}`;
        const change = (patch: RulePatch) => edit(current => updateRule(current, rule.id, patch));
        // 選んでいた階がすべて削除された決まり。階を選ぶか「すべて」を選ぶまで、「すべて」を選んだ状態に見せない
        const lost = floorsLost(rule);
        // 保存してある決まりで区分が決まる部材の数（階を選び直すまでは、上の知らせだけを出す）
        const effect = lost ? null : ruleEffectNote(rule.id, withSavedEffect, server?.rule_effects);
        const floorIds = withCurrent(floors.map(floor => floor.id), rule.floors);
        const types = orderedMemberTypes(withCurrent(server?.member_types ?? [], rule.types));
        const gridSelect = (axis: 'X' | 'Y', end: 0 | 1) => {
            const pair = axis === 'X' ? rule.gridX : rule.gridY;
            const value = pair?.[end] ?? '';
            const options = withCurrent(server?.grid_labels?.[axis] ?? [], pair ?? []);
            return (
                <select
                    aria-label={`${label} の通り芯 ${axis}（${end === 0 ? 'ここから' : 'ここまで'}）`}
                    value={value}
                    disabled={disabled}
                    onChange={event => {
                        const next = withGridEnd(pair, end, event.target.value);
                        change(axis === 'X' ? { gridX: next } : { gridY: next });
                    }}
                    className={`${FIELD} max-w-[7rem]`}
                >
                    <option value="">指定なし</option>
                    {options.map(option => <option key={option} value={option}>{option}</option>)}
                </select>
            );
        };
        // 階・部材の種類の札（いくつでも選べる）。選んだ札は塗りつぶす。選んでも幅は変わらないので、
        // 押すたびに並びが動かない。先頭の「すべて」は、何も選んでいない＝すべてに当てる状態を表す
        const chip = (key: string, checked: boolean, name: string, ariaLabel: string, toggle: () => void) => (
            <button key={key} type="button" role="checkbox" aria-checked={checked} aria-label={ariaLabel}
                disabled={disabled} onClick={toggle}
                className={`whitespace-nowrap rounded border px-2 py-1 transition-colors
                    ${checked ? 'border-amber-400 bg-amber-400 text-gray-950' : 'border-gray-600 text-gray-300'}
                    ${disabled ? 'cursor-not-allowed opacity-60' : checked ? 'hover:bg-amber-300' : 'hover:border-gray-400'}`}>
                {name}
            </button>
        );

        return (
            <li key={rule.id} aria-label={label} className="border-b border-gray-800 px-5 py-2">
                <div className="flex items-start gap-2">
                    <span className="mt-0.5 shrink-0 rounded bg-gray-800 px-1.5 py-0.5 text-[11px] font-bold text-amber-200">
                        {label}
                    </span>
                    <div className="min-w-0 flex-1">
                        <p className={`text-sm leading-snug text-gray-100 ${KEEP_WORDS}`}>
                            {ruleSummary(rule, summaryContext)}
                        </p>
                        {effect && (
                            <p className={`mt-0.5 text-[11px] leading-snug ${KEEP_WORDS}`}>
                                {effect.kind === 'unsaved' && (
                                    <span className="text-gray-400">保存すると、当てはまる部材の数が出ます</span>
                                )}
                                {/* 0 件は、条件に合う部材が無い時だけではない。上の決まり・部材ごとの指定が先に
                                    当たっている時も 0 件になる（サーバーの数は「この決まりで決まる部材」）。条件の誤りと言い切らない */}
                                {effect.kind === 'none' && (
                                    <span className="text-amber-300">{NO_EFFECT_MESSAGE}</span>
                                )}
                                {effect.kind === 'counts' && (
                                    <>
                                        <span className="text-gray-300">この決まりで区分が決まる部材 {effect.decides} 件</span>
                                        {effect.undecided > 0 && (
                                            <span className="text-amber-300">
                                                ・通り芯の範囲を判定できない部材 {effect.undecided} 件
                                            </span>
                                        )}
                                    </>
                                )}
                            </p>
                        )}
                    </div>
                    <button type="button" aria-label={`${label} を上へ`} title="先に見る決まりにする（上のものほど強い）"
                        disabled={disabled || index === 0}
                        onClick={() => edit(current => moveRule(current, rule.id, -1))} className={SMALL_BUTTON}>
                        ↑ 上へ
                    </button>
                    <button type="button" aria-label={`${label} を下へ`} title="後に見る決まりにする"
                        disabled={disabled || index === draft.rules.length - 1}
                        onClick={() => edit(current => moveRule(current, rule.id, 1))} className={SMALL_BUTTON}>
                        ↓ 下へ
                    </button>
                    <button type="button" aria-label={`${label} を削除`} disabled={disabled}
                        onClick={() => edit(current => removeRule(current, rule.id))}
                        className={`${DELETE_BUTTON} ml-2`}>
                        削除
                    </button>
                </div>

                {/* 面・区分・通り芯の範囲・符号。1920 幅では 1 段、1366 幅では通り芯 Y から折り返し、
                    符号の欄が残りの幅いっぱいに広がる（符号は並べて打つので、狭くしない） */}
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-gray-300">
                    <label className="flex items-center gap-1.5">
                        <span>面</span>
                        <select aria-label={`${label} の面`} value={rule.face} disabled={disabled}
                            onChange={event => change({ face: event.target.value as FaceClassFace })} className={FIELD}>
                            {FACES.map(face => <option key={face} value={face}>{FACE_LABELS[face]}</option>)}
                        </select>
                    </label>
                    <label className="flex items-center gap-1.5">
                        <span>区分</span>
                        <select aria-label={`${label} の区分`} value={rule.classCode} disabled={disabled}
                            onChange={event => change({ classCode: event.target.value })} className={`${FIELD} max-w-[14rem]`}>
                            {withCurrent(draft.classes.map(item => item.code), [rule.classCode]).map(code => (
                                <option key={code} value={code}>
                                    {draft.classes.find(item => item.code === code)?.name || code}
                                </option>
                            ))}
                        </select>
                    </label>
                    <span className="flex items-center gap-1.5">
                        <span>通り芯 X</span>
                        {gridSelect('X', 0)}
                        <span aria-hidden="true">〜</span>
                        {gridSelect('X', 1)}
                    </span>
                    <span className="flex items-center gap-1.5">
                        <span>通り芯 Y</span>
                        {gridSelect('Y', 0)}
                        <span aria-hidden="true">〜</span>
                        {gridSelect('Y', 1)}
                    </span>
                    <label className="flex min-w-[16rem] flex-1 items-center gap-1.5">
                        <span className="shrink-0">符号</span>
                        <input type="text" aria-label={`${label} の符号`} value={rule.namesText} disabled={disabled}
                            placeholder="例: S15, S15A" title={rule.namesText || '空欄は、すべての符号に当てはまります'}
                            onChange={event => change({ namesText: event.target.value })}
                            className={`${FIELD} min-w-0 flex-1`} />
                    </label>
                </div>

                {/* 階・部材の種類。1920 幅では横に並び、1366 幅では 2 段になる */}
                <div className="mt-1.5 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-xs text-gray-300">
                    <div role="group" aria-label={`${label} の階`} className="flex flex-wrap items-center gap-1.5">
                        <span>階</span>
                        {chip('all', rule.floors.length === 0 && !lost, 'すべて', `${label} の階 すべて`, () => change({ floors: [] }))}
                        {floorIds.map(id => {
                            const name = floors.find(floor => floor.id === id)?.name ?? 'なくなった階';
                            return chip(id, rule.floors.includes(id), name, `${label} の階 ${name}`,
                                () => change({ floors: toggleListValue(rule.floors, id) }));
                        })}
                        {/* 階を消した後に残った決まり。どの階にも「すべて」にも印を付けずに、選び直しを求める */}
                        {lost && <span role="alert" className="font-medium text-red-300">{FLOORS_LOST_MESSAGE}</span>}
                    </div>
                    <div role="group" aria-label={`${label} の部材の種類`} className="flex flex-wrap items-center gap-1.5">
                        <span>部材の種類</span>
                        {chip('all', rule.types.length === 0, 'すべて', `${label} の部材の種類 すべて`, () => change({ types: [] }))}
                        {types.map(type => chip(type, rule.types.includes(type), memberTypeLabel(type),
                            `${label} の部材の種類 ${memberTypeLabel(type)}`,
                            () => change({ types: toggleListValue(rule.types, type) })))}
                    </div>
                </div>
            </li>
        );
    };

    // 内訳のパネルの中から開く。祖先に transform があっても画面全体を覆えるよう、body へ出す
    return createPortal(
        <div className="fixed inset-0 z-50 flex bg-black/60 p-3">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                aria-describedby={leadId}
                tabIndex={-1}
                data-testid="face-classes-dialog"
                className="flex min-h-0 w-full flex-col rounded-lg border border-gray-700 bg-gray-900 text-gray-100 shadow-2xl outline-none"
            >
                <header className="flex items-start gap-3 border-b border-gray-700 px-5 py-3">
                    <div id={leadId} className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">型枠の区分と範囲</h2>
                        <p className="mt-0.5 text-sm leading-snug text-gray-200">
                            区分は面積を変えません。内訳のどの行へ入れるかを決めます。
                        </p>
                        <p className={`mt-0.5 text-xs leading-relaxed text-gray-300 ${KEEP_WORDS}`}>
                            効く順: 部材ごとの指定（仕上げの「打放」を含む）＞ 決まり（上から順に、最初に当てはまったもの）＞ 既定（側面は普通型枠、底面は側面と同じ）
                        </p>
                    </div>
                    <button type="button" onClick={onClose} disabled={busy} aria-label="型枠の区分と範囲を閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>

                {readOnly && (
                    <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-xs text-amber-200">
                        この案件は承認（確定）済みのため、型枠の区分と決まりは変えられません。変えるには先に承認を取り消してください。
                    </p>
                )}

                {loadError && (
                    <div className="flex flex-wrap items-center gap-3 border-b border-gray-700 px-5 py-2 text-xs">
                        <p role="alert" className="text-red-300">{loadError}</p>
                        <button type="button" onClick={() => setLoadAttempt(count => count + 1)} disabled={loading}
                            className={SMALL_BUTTON}>
                            読み込み直す
                        </button>
                    </div>
                )}

                {suggestions.length > 0 && (
                    <section aria-labelledby={suggestionsId} className="border-b border-gray-700 bg-sky-950/20 px-5 py-2">
                        <div className="flex flex-wrap items-baseline gap-x-3">
                            <h3 id={suggestionsId} className="text-sm font-bold">断面リストの備考からの候補</h3>
                            <span className="text-xs text-gray-300">{suggestions.length} 件</span>
                            <p className="text-xs text-gray-400">
                                採用すると、下の一覧と決まりに入ります（保存するまで何も変わりません）。
                                当てる範囲は、採用した後に決まりの条件で絞れます。
                            </p>
                            {suggestions.length > SUGGESTION_PREVIEW && (
                                <button type="button" onClick={() => setAllSuggestions(shown => !shown)}
                                    className={`${SMALL_BUTTON} ml-auto`}>
                                    {allSuggestions
                                        ? '候補をたたむ'
                                        : `ほかの候補 ${suggestions.length - SUGGESTION_PREVIEW} 件も出す`}
                                </button>
                            )}
                        </div>
                        {/* 1 件 1 行で横幅いっぱいに出す（細い列に分けない）。全部を出した時だけ、中を送る */}
                        <ul className={`mt-1.5 space-y-1 ${allSuggestions ? 'max-h-[40vh] overflow-y-auto' : ''}`}>
                            {shownSuggestions.map(suggestion => {
                                const summary = suggestionSummary(suggestion, draft.classes, presetByCode);
                                return (
                                    <li key={`${suggestion.class}:${suggestion.face}:${suggestion.member_type}`}
                                        className="flex items-start gap-3 rounded border border-gray-700 bg-gray-950/50 px-3 py-1 text-xs">
                                        <button type="button" aria-label={`${summary} を採用する`} disabled={disabled}
                                            onClick={() => edit(current => adoptSuggestion(current, suggestion, presetByCode))}
                                            className={ADD_BUTTON}>
                                            採用する
                                        </button>
                                        <p className={`min-w-0 flex-1 py-1 leading-snug ${KEEP_WORDS}`}>
                                            <span className="font-medium text-gray-100">{summary}</span>
                                            <span className="ml-3 text-gray-400">備考: {suggestion.remarks.join(' ／ ')}</span>
                                        </p>
                                    </li>
                                );
                            })}
                        </ul>
                    </section>
                )}

                {/* 左右に並べ、スクロールはそれぞれの中だけ。狭い画面（lg 未満）だけ上下に重ねて全体を送る */}
                <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:grid-rows-1 lg:overflow-hidden">
                    <section aria-labelledby={classesId} className="flex min-h-0 flex-col border-b border-gray-700 lg:border-b-0 lg:border-r">
                        <div className="border-b border-gray-800 px-5 py-2">
                            <div className="flex items-center gap-3">
                                <h3 id={classesId} className="text-sm font-bold">区分の一覧</h3>
                                <span className="text-xs text-gray-300">{draft.classes.length} 件</span>
                                <button type="button" disabled={disabled}
                                    onClick={() => edit(current => addCustomClass(current, savedCodes))}
                                    className={`${ADD_BUTTON} ml-auto`}>
                                    区分を足す
                                </button>
                            </div>
                            <p className="mt-0.5 text-xs text-gray-400">名前は、内訳の行の「品質・寸法」に出ます</p>
                        </div>
                        {presets.length > 0 && (
                            <div role="group" aria-label="よく使う区分から足す"
                                className="flex flex-wrap items-center gap-2 border-b border-gray-800 px-5 py-2 text-xs">
                                <span className="text-gray-300">よく使う区分から足す</span>
                                {presets.map(preset => (
                                    <button key={preset.code} type="button" disabled={disabled}
                                        title={`合計の扱い: ${TOTAL_KIND_LABELS[preset.total]}`}
                                        onClick={() => edit(current => addPreset(current, preset))} className={SMALL_BUTTON}>
                                        {preset.name} を足す
                                    </button>
                                ))}
                            </div>
                        )}
                        <div aria-hidden="true" className="flex items-center gap-2 border-b border-gray-800 px-5 py-1 text-xs text-gray-400">
                            <span className="min-w-0 flex-1">名前</span>
                            <span className={TOTAL_COLUMN}>合計の扱い</span>
                            <span className={DELETE_COLUMN} />
                        </div>
                        <div className="min-h-0 flex-1 overflow-y-auto">
                            <ul>
                                {draft.classes.map(item => {
                                    const blocked = removalBlockedReason(draft, item.code);
                                    const label = item.name.trim() || '名前のない区分';
                                    return (
                                        <li key={item.code} aria-label={label} className="border-b border-gray-800 px-5 py-2 text-xs">
                                            <div className="flex items-center gap-2">
                                                {item.builtin ? (
                                                    <span className="min-w-0 flex-1 py-1 text-sm font-medium text-gray-100">{item.name}</span>
                                                ) : (
                                                    <input type="text" aria-label={`${label} の名前`} value={item.name} title={item.name}
                                                        maxLength={40} disabled={disabled}
                                                        onChange={event => edit(current => updateClass(current, item.code, { name: event.target.value }))}
                                                        className={`${FIELD} min-w-0 flex-1 text-sm`} />
                                                )}
                                                {item.builtin ? (
                                                    <span className={`${TOTAL_COLUMN} px-2 py-1 text-gray-200`}>{TOTAL_KIND_LABELS[item.total]}</span>
                                                ) : (
                                                    <select aria-label={`${label} の合計の扱い`} value={item.total} disabled={disabled}
                                                        title="「別の行にする」区分は、内訳で在来型枠の合計と分けて出ます"
                                                        onChange={event => edit(current => updateClass(current, item.code, { total: event.target.value as TotalKind }))}
                                                        className={`${FIELD} ${TOTAL_COLUMN}`}>
                                                        {TOTAL_KINDS.map(kind => (
                                                            <option key={kind} value={kind}>{TOTAL_KIND_LABELS[kind]}</option>
                                                        ))}
                                                    </select>
                                                )}
                                                {item.builtin ? (
                                                    <span className={DELETE_COLUMN} />
                                                ) : (
                                                    <button type="button" aria-label={`${label} を削除`}
                                                        disabled={disabled || blocked !== null} title={blocked ?? undefined}
                                                        onClick={() => edit(current => removeClass(current, item.code))}
                                                        className={`${DELETE_BUTTON} ${DELETE_COLUMN}`}>
                                                        削除
                                                    </button>
                                                )}
                                            </div>
                                            <p className="mt-1 text-xs leading-snug text-gray-400">
                                                {item.builtin && <span className="mr-2">最初からある区分（変えられません）</span>}
                                                {usageText(classUsage(draft, item.code))}
                                            </p>
                                        </li>
                                    );
                                })}
                            </ul>
                        </div>
                        {/* 一覧が長くても見える所に置く（一覧の中に置くと、送らないと読めない） */}
                        <p className={`border-t border-gray-800 px-5 py-2 text-xs leading-relaxed text-gray-400 ${KEEP_WORDS}`}>
                            「別の行にする」区分（デッキなど）は、内訳で在来型枠の合計と分けて出ます。
                            使われている区分は、その指定（部材の指定・決まり）を外すまで消せません。
                            「部材の指定」は、部材ごとの「側面の区分・底面の区分」でその区分を選んでいる数です。
                            {trashedInUse && '「外した部材」（復元できる部材）が使っている区分は、部材を復元して区分の指定を外すと消せます。'}
                        </p>
                    </section>

                    <section aria-labelledby={rulesId} className="flex min-h-0 flex-col">
                        <div className="border-b border-gray-800 px-5 py-2">
                            <div className="flex items-center gap-3">
                                <h3 id={rulesId} className="text-sm font-bold">まとめて指定する決まり</h3>
                                <span className="text-xs text-gray-300">{draft.rules.length} 件</span>
                                <button type="button" disabled={disabled} onClick={() => edit(addRule)}
                                    className={`${ADD_BUTTON} ml-auto`}>
                                    決まりを足す
                                </button>
                            </div>
                            <p className="mt-0.5 text-xs text-gray-400">
                                上から順に見て、最初に当てはまった決まりを使います。選ばなかった条件は「すべて」です
                            </p>
                        </div>
                        <div className="min-h-0 flex-1 overflow-y-auto">
                            {draft.rules.length === 0 ? (
                                <p className={`px-5 py-4 text-sm leading-relaxed text-gray-300 ${KEEP_WORDS}`}>
                                    {loading
                                        ? '読み込んでいます…'
                                        : '決まりはまだありません。デッキなどの区分を使う時は、先に左の一覧へ区分を足し、'
                                            + '次に「決まりを足す」で、階・通り芯の範囲・部材の種類・符号ごとに、側面か底面の区分をまとめて指定します。'}
                                </p>
                            ) : (
                                <ol>{draft.rules.map(ruleEditor)}</ol>
                            )}
                        </div>
                        {draft.rules.length > 0 && (
                            <p className={`border-t border-gray-800 px-5 py-2 text-xs leading-relaxed text-gray-400 ${KEEP_WORDS}`}>
                                通り芯の範囲は、部材の中心が 2 本の通り芯の間（両端を含む）にある部材に当てはまります
                            </p>
                        )}
                    </section>
                </div>

                <footer className="flex flex-wrap items-center gap-3 border-t border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1 text-xs">
                        <p role="status" className={dirty ? 'text-sky-200' : notice ? 'text-emerald-300' : 'text-gray-300'}>
                            {statusText}
                        </p>
                        {(error ?? stoppedReason) && (
                            <p role="alert" className="mt-1 whitespace-pre-wrap text-red-300">{error ?? stoppedReason}</p>
                        )}
                        {/* ほかの画面が先に保存していた。編集の内容は残っているので、読み直す前に見比べられる */}
                        {changedElsewhere && (
                            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                                <p role="alert" className="text-amber-200">{CHANGED_ELSEWHERE_MESSAGE}</p>
                                <button type="button" onClick={reload} disabled={busy || loading} className={SMALL_BUTTON}>
                                    読み直す
                                </button>
                            </div>
                        )}
                    </div>
                    <button type="button" onClick={onClose} disabled={busy}
                        className="rounded bg-gray-800 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-700 disabled:opacity-40">
                        閉じる
                    </button>
                    <button type="button" onClick={() => void save()} disabled={disabled || !dirty || changedElsewhere}
                        title={changedElsewhere ? 'ほかの画面の変更を読み直してから、もう一度変更して保存してください' : undefined}
                        className="rounded bg-emerald-700 px-4 py-1.5 text-sm font-bold text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-40">
                        {busy ? '保存しています…' : '保存'}
                    </button>
                </footer>
            </div>
        </div>,
        document.body,
    );
}
