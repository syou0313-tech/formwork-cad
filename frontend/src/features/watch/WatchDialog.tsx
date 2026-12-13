/**
 * 見落としの疑い（2026-11-12・計画の追記 9）
 *
 * ソフトが正解を見ずに見つけた、読めていない・足りない所（見張り）を 1 画面で見せ、人が答える。
 * - 左: 答えが要る疑い（不足の見込みの大きい順）→ 推奨で進めたもの・知らせ → 答えたもの。選択肢を押すと保存する
 * - 右: 確かめた項目の一覧（見張りごとに「問題なし／疑い／対象外」）と、見込みの合計
 * - 答えは面積を変えない（要再計算の印は立たない）。「別途」「除外」の答えは帳票の見積条件に刷られる
 * - 部材や図面が変わって疑いの中身が変わっていたら、サーバーが 409 で断る。読み直して答え直す
 * - 「直す」（2026-11-13・梁の天端）: 直し方を持つ疑いは、部材をサーバーが直す（部材の更新の決まった道・要再計算になる）。
 *   直した記録は右の列に出し、そこから取り消せる。直した部材は読取確認で確かめ直す
 * - 床板の天端の質問（2026-11-13・反省の台帳 12）: 推奨は付かない。「梁の天端に合わせて下げる」は「直す」と同じ。
 *   「その他の値」は階の床からの天端を mm で入れて直す（±10m の中だけ）。数え方は床板が「枚」・梁が「本」
 * - 設備基礎の質問（C5・2026-11-22）: 階・幅・奥行・高さ（mm）・個数の行を入れて設備基礎の部材を作る。図面の注記の
 *   寸法を推奨として行に入れる（個数と階は人が図面で数えて入れる。注記の数は基礎の数と限らない）
 * - 承認（確定）済みの案件は見るだけ
 *
 * 開くのは積算準備のチップと次の一手（見落としの疑いの項目）。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import {
    spatialCalcApi, watchApi, type WatchCheck, type WatchEquipmentAnswer, type WatchEquipmentSpec, type WatchFixRecord,
    type WatchOvercount, type WatchResult, type WatchSuspicion, type WatchWallAnswer,
} from '@/services/api';
import { WallAnswerForm } from './WallAnswerForm';
import { WallReviewLinks } from './WallReviewLinks';
import { useProjectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { useProjectStore, type WatchReview } from '@/store/useProjectStore';
import { amountNumber, amountRange, amountText, flaggedText, unresolvedText } from './amounts';
import { WatchDrawing, canOpenDrawing } from './WatchDrawing';

export const ANSWER_SAVED = '答えを保存しました（面積は変わりません）';
/** 答えると数量が変わる問い（最下階の柱）の知らせ。「面積は変わりません」と言わない（2026-11-14） */
// 「数量が変わります」とは言わない（天端が 2 通りの問いは、どの天端でも合計が同じで分け方だけ変わる・2026-11-14 レビュー）
export const ANSWER_SAVED_STALE = '答えを保存しました。要再計算です（答えは再計算の後に数量へ効きます）';
export const ANSWER_REMOVED = '答えを外しました';
export const ANSWER_REMOVED_STALE = '答えを外しました。要再計算です（再計算すると答える前の数え方に戻ります）';
export const FIXED = (count: number, unit = '本') =>
    `${count} ${unit}を直しました。要再計算です。直した部材は読取確認で確かめ直してください`;
export const UNDONE = (count: number, unit = '本') => `直した ${count} ${unit}を元に戻しました。要再計算です`;
/** 「その他の値」で入れられる天端（階の床から mm・サーバーの範囲と同じ ±10m） */
export const VALUE_LIMIT_MM = 10000;
/** 直す部材の数え方（床板の質問＝梁と床板の上下・床板の天端の凡例・床の候補は「枚」・梁と増打ちは「本」） */
export function unitOf(key: string | null | undefined): string {
    if (key === EQUIPMENT_KEY) return '個';
    if (key?.startsWith(`${SECTIONS_KIND}:`)) return '枚';
    if (key?.startsWith('floor_fill:relation:')) return '本';
    return key?.startsWith('slab_tops:') || key?.startsWith('slab_legend:') || key?.startsWith('floor_fill:') ? '枚' : '本';
}
/** 部材を作る「直す」（床の候補）の知らせ */
export const CREATED = (count: number, unit = '枚') =>
    `${count} ${unit}を作りました。要再計算です。作った部材は未確認なので、読取確認で確かめてください`;
export const UNDONE_CREATED = (count: number, unit = '枚') => `作った ${count} ${unit}を消しました。要再計算です`;
/** 厚さを入れて作る時の範囲（mm・サーバーの範囲と同じ 30〜1500mm） */
export const THICKNESS_MIN_MM = 30;
export const THICKNESS_MAX_MM = 1500;
/** 設備基礎の質問の鍵と、答えの範囲（サーバーの範囲と同じ: 幅と奥行 100〜30,000mm・高さ 50〜3,000mm・合計 300 個・50 行） */
export const EQUIPMENT_KEY = 'expected_equipment';
export const EQUIPMENT_SIDE_MM = { min: 100, max: 30000 } as const;
export const EQUIPMENT_HEIGHT_MM = { min: 50, max: 3000 } as const;
export const EQUIPMENT_MAX_BLOCKS = 300;
export const EQUIPMENT_MAX_ROWS = 50;
/** 伏図の頁の断面の図の質問（決定 16・2026-11-24）の鍵の頭と、腰壁・立上りの答えの範囲（サーバーの範囲と同じ:
 *  長さ 0.1〜2,000m・高さ 50〜6,000mm・厚さ 50〜1,000mm・50 行） */
export const SECTIONS_KIND = 'plan_sections';
export const NOTHING_FIXED = '直す部材はありませんでした（ほかの操作で、もう直っていました）';
export const NOTHING_UNDONE = '部材はもう直す前の値でした（直した記録だけ取り消しました）';
export const WORDS_READ = '図面の文字を読みました（見落としの疑いを読み直しました）';
export const WORDS_STILL_READING = 'まだ図面の文字を読んでいます。しばらくしてから見落としの疑いを開き直してください';
const POLL_MS = 2000;
const POLL_LIMIT = 300; // 10 分（大きな図面一式でも数分で終わる）

const STATE_LABELS: Record<WatchSuspicion['state'], string> = {
    unanswered: '未回答', stale: '答え直し（部材や図面が変わりました）', auto: '推奨で進めた', notified: '知らせ',
    answered: '答えた',
};
const RESULT_LABELS: Record<WatchCheck['result'], string> = { ok: '問題なし', suspect: '疑い', skipped: '対象外' };

function reviewTarget(row: WatchSuspicion, filter: WatchReview['filter'], memberId?: string): WatchReview {
    const { drawing_id, page, source_sha256 } = row.location;
    return { key: row.key, drawingId: drawing_id, page, source: source_sha256, memberId, filter };
}

// 部材の寸法は読取確認で変わる。質問の識別子と原図の版・頁で再開し、判断と寸法は最新の値を使う。
function matchesReview(row: WatchSuspicion, review: WatchReview) {
    return row.kind === 'section_reconciliation' && row.key === review.key
        && row.location.drawing_id === review.drawingId && row.location.page === review.page
        && row.location.source_sha256 === review.source;
}

/** 同じ疑いの鍵でも根拠が変わったら、書きかけの回答・直し方・開いている原図を引き継がない。 */
function cardId(row: WatchSuspicion): string {
    const { drawing_id, page, source_sha256 } = row.location;
    return JSON.stringify([row.key, row.fingerprint, row.answer_fingerprint, drawing_id, page, source_sha256]);
}

function stillAcceptsWalls(row: WatchSuspicion, result: WatchResult) {
    return result.suspicions.some(item => !item.resolved && item.fix?.walls && cardId(item) === cardId(row));
}

// 同じ図面・版・頁からの作成記録がなければ、別の壁で登録済みと判断しない。
function createdWallReview(row: WatchSuspicion, result: WatchResult) {
    return result.suspicions.find(item => item.kind === 'section_reconciliation'
        && item.location.drawing_id === row.location.drawing_id && item.location.page === row.location.page
        && item.location.source_sha256 === row.location.source_sha256
        && item.location.section_walls?.some(wall => wall.from_question));
}

/** 数えすぎの恐れの側（2026-11-14 決め 2）。不足の見込みと別の句で出す（1 つの数に足し引きしない）。無ければ null */
export function overcountText(row: { over_low_m2?: number | null; over_high_m2?: number | null; over_note?: string | null;
    concrete_under_m3?: number | null }): string | null {
    const range = amountRange(row.over_low_m2, row.over_high_m2);
    if (!range) return null;
    const concrete = row.concrete_under_m3 ? `・同じ答えでコンクリート 約 ${amountNumber(row.concrete_under_m3)}m³ 足りない恐れ` : '';
    return `答えるまで多く数えている恐れ 約 ${range}㎡（${row.over_note ?? '型枠'}）${concrete}`;
}

/** サーバーの時刻（世界標準時の ISO 文字列）を、画面の時刻（日本の時刻）で出す */
export function localTime(value: string | null | undefined): string {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value.slice(0, 16);
    return date.toLocaleString('ja-JP', {
        timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    });
}

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

function codeOf(error: unknown): string | undefined {
    return (error as { response?: { data?: { error?: { code?: string } } } } | null | undefined)?.response?.data?.error?.code;
}

export const WatchDialog: React.FC = () => {
    const open = useProjectStore(s => s.watchOpen);
    const projectId = useProjectStore(s => s.currentProject?.id);
    if (!open || !projectId) return null;
    // 案件が変わったら作り直す（前の案件の読み込みや入力を持ち越さない）
    return <WatchDialogBody key={projectId} projectId={projectId} />;
};

function WatchDialogBody({ projectId }: { projectId: string }) {
    const targetKey = useProjectStore(s => s.watchTargetKey);
    const review = useProjectStore(s => s.watchReview?.key === targetKey ? s.watchReview : null);
    const rememberReview = useProjectStore(s => s.rememberWatchReview);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const [missingTarget, setMissingTarget] = useState(false);
    const handledTarget = useRef<string | null>(null);
    const [uncertain, setUncertain] = useState<WatchSuspicion | null>(null);
    const drafts = useRef(new Set<string>());
    const setDraft = useCallback((key: string, dirty: boolean) => {
        if (dirty) drafts.current.add(key);
        else drafts.current.delete(key);
    }, []);
    const mayLeave = useCallback(() => !drafts.current.size
        || window.confirm('仮配置していない壁の入力があります。入力を破棄して移動しますか？'), []);
    useEffect(() => {
        const warn = (event: BeforeUnloadEvent) => {
            if (!drafts.current.size) return;
            event.preventDefault();
            event.returnValue = true;
        };
        window.addEventListener('beforeunload', warn);
        return () => window.removeEventListener('beforeunload', warn);
    }, []);
    const raw = useProjectStore(s => s.currentProject?.settings) as Record<string, unknown> | undefined;
    const setOpen = useProjectStore(s => s.setWatchOpen);
    const bumpReadiness = useProjectStore(s => s.bumpReadiness);
    const reloadFloorMembers = useProjectStore(s => s.reloadFloorMembers);
    const [data, setData] = useState<WatchResult | null>(null);
    const [loading, setLoading] = useState(true);
    const [busyKey, setBusyKey] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [refused, setRefused] = useState(false);
    const [filter, setFilter] = useState<WatchReview['filter']>(review?.filter ?? 'all');
    const [openSource, setOpenSource] = useState<string | null>(null);
    const listRef = useRef<HTMLDivElement>(null);
    const mounted = useRef(true);
    const lastLoad = useRef(0);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);
    const close = useCallback(() => { if (mayLeave()) setOpen(false); }, [mayLeave, setOpen]);
    useEscapeToClose(close, busyKey === null);
    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);

    const showQuestion = useCallback((row: WatchSuspicion) => {
        const id = cardId(row);
        setSelectedId(id);
        setMissingTarget(false);
        setOpenSource(canOpenDrawing(row.location) ? id : null);
    }, []);
    // 一覧だけを先に描かず、指定された原図と質問を同時に見せる。
    useLayoutEffect(() => {
        if (!data || !targetKey || handledTarget.current === targetKey) return;
        handledTarget.current = targetKey;
        const row = data.suspicions.find(item => item.key === targetKey);
        if (row && (!review || matchesReview(row, review))) {
            if (row.resolved || (row.high_m2 !== null && review?.filter === 'unknown')) setFilter('all');
            showQuestion(row);
        } else {
            setMissingTarget(true);
        }
    }, [data, targetKey, review, showQuestion]);

    const load = useCallback(async (verify?: WatchSuspicion) => {
        // 旧版の原図や回答が、先に届いた再読込・保存結果を上書きしないようにする。
        const request = ++lastLoad.current;
        try {
            const result = await watchApi.get(projectId);
            if (!mounted.current || request !== lastLoad.current) return false;
            if (verify) {
                // HTTP 200 でも見張りの失敗時は行が欠ける。未登録と判断せず入力中のカードを残す。
                const registered = createdWallReview(verify, result)?.location.section_walls
                    .filter(w => w.from_question).length ?? 0;
                if (result.error || (result.failed_watches?.length && !registered)) {
                    setError('見張りの結果が不完全です。入力を残しています。登録状況を再確認してください。');
                    return false;
                }
                const hasDraft = drafts.current.has(verify.key);
                // 同じ質問から作られた壁でも、今回の送信で登録されたとは断定できない。
                if (hasDraft && registered && !window.confirm('同じ質問で別の人が壁を登録した可能性があります。\n'
                    + `この画面の入力を破棄して、登録済みの壁${registered}枚を照合しますか？\n`
                    + 'キャンセルすると入力を残します。再送はしません。')) {
                    setError(`入力を残しました。必要な寸法を控えたら「登録状況を再確認」で登録済みの壁${registered}枚を照合できます。`);
                    return false;
                }
                if (hasDraft && !registered && !stillAcceptsWalls(verify, result)
                    && !window.confirm('図面や部材が変わり、同じ質問を確認できません。入力途中の壁の寸法を破棄し、最新の一覧を開きますか？')) {
                    setError('古い入力を表示しています。必要な寸法を控えてから登録状況を再確認してください。');
                    return false;
                }
            }
            setData(result);
            setError(null);
            return result;
        } catch (e) {
            if (mounted.current && request === lastLoad.current) {
                if (!verify) {
                    setData(null);
                    setOpenSource(null);
                }
                setError(formatApiError(e, '見落としの疑いを読めませんでした'));
            }
            return false;
        } finally {
            if (mounted.current && request === lastLoad.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);

    const approved = raw?.status === 'approved';
    const { restriction, denyEdit } = useProjectEditRestriction();
    const readOnly = approved || refused || !!uncertain || !!restriction;
    const [reading, setReading] = useState(false);

    // 図面の文字を読む（AI を使わない・費用 0）。処理担当が読み終えたら、見張りを読み直す
    const readWords = async () => {
        if (readOnly || reading || !mayLeave()) return;
        setReading(true);
        setError(null);
        try {
            const { task_id: taskId } = await watchApi.readWords(projectId);
            let finished = false;
            for (let i = 0; i < POLL_LIMIT && mounted.current; i += 1) {
                await new Promise(resolve => setTimeout(resolve, POLL_MS));
                const task = await spatialCalcApi.getTaskStatus(taskId);
                if (task.status === 'COMPLETED' || task.status === 'FAILED') {
                    if (task.status === 'FAILED') throw new Error(task.error || '図面の文字を読めませんでした');
                    finished = true;
                    break;
                }
            }
            if (!mounted.current) return;
            if (!await load()) return;
            if (!finished) {
                // 待つ時間を過ぎてもまだ読んでいる（大きな図面・処理担当の混み具合）。終わったとは言わない
                setError(WORDS_STILL_READING);
                return;
            }
            bumpReadiness();
            toast.success(WORDS_READ);
        } catch (e) {
            if (mounted.current && statusOf(e) === 403) denyEdit();
            if (mounted.current) setError(formatApiError(e, '図面の文字を読めませんでした'));
        } finally {
            if (mounted.current) setReading(false);
        }
    };

    // 壁を1枚作ると、同じ階の別頁も「追加」から「照合」に変わり入力欄が消えることがある。
    // どの質問が残るかはサーバーで再判定されるため、別の下書きがある時は送信前に確認する。
    const mayReplaceOtherDrafts = (key: string) => {
        const other = (data?.suspicions ?? []).filter(row => row.key !== key && drafts.current.has(row.key));
        if (!other.length) return true;
        const sources = other.slice(0, 3).map(({ location, title }) =>
            location.drawing && location.page ? `${location.drawing} ${location.page}頁` : title);
        return window.confirm(`ほかの質問${other.length}件（${sources.join('、')}${other.length > 3 ? ' ほか' : ''}）に仮配置していない壁があります。\n`
            + '保存すると、質問の更新でこれらの入力が消えることがあります。続けますか？');
    };

    const answer = async (row: WatchSuspicion, value: string | null, reason: string) => {
        if (readOnly || busyKey || !mayReplaceOtherDrafts(row.key)) return;
        if (drafts.current.has(row.key) && row.options.some(option => option.value === value && option.resolves)
            && !window.confirm('この回答を保存すると入力途中の壁の寸法は破棄されます。よろしいですか？')) return;
        setBusyKey(row.key);
        setError(null);
        try {
            const result = await watchApi.answer(projectId, [{
                key: row.key, answer: value, reason: reason.trim(), fingerprint: row.answer_fingerprint ?? row.fingerprint,
            }]);
            if (!mounted.current) return;
            lastLoad.current += 1;
            setData(result);
            if (row.fix?.walls && (value === 'add' || value === 'elsewhere')) {
                const current = result.suspicions.find(item => cardId(item) === cardId(row));
                if (current) showQuestion(current);
            }
            bumpReadiness();
            // 答えると数量が変わる問い（最下階の柱）は要再計算になる。「面積は変わりません」と言わない
            toast.success(value === null ? (row.changes_quantities ? ANSWER_REMOVED_STALE : ANSWER_REMOVED)
                : (row.changes_quantities ? ANSWER_SAVED_STALE : ANSWER_SAVED));
        } catch (e) {
            if (!mounted.current) return;
            const message = formatApiError(e, '答えを保存できませんでした');
            if (statusOf(e) === 403) denyEdit();
            if (statusOf(e) === 409) {
                // 部材や図面が変わって疑いの中身が変わった（WATCH_CHANGED）か、承認済み。どちらも読み直して見せる
                if (codeOf(e) !== 'WATCH_CHANGED') setRefused(true);
                if (row.fix?.walls && drafts.current.has(row.key)) {
                    await checkWallResult(row);
                    return;
                }
                await load();
            }
            // 読み直しの後に出す（読み直しが知らせを消さないように）
            if (mounted.current) setError(message);
        } finally {
            if (mounted.current) setBusyKey(null);
        }
    };

    // 追加後は照合用の別の質問になる。同じ原図の同じ版と頁で、作成記録が残る質問だけを開く。
    const openWallReview = (row: WatchSuspicion, result: WatchResult) => {
        const review = createdWallReview(row, result);
        if (review) {
            rememberReview(projectId, reviewTarget(review, filter));
            showQuestion(review);
        }
        return review;
    };

    // 応答を失っても書き込みは済んでいることがある。再送せず、サーバーの現況を確かめる。
    const checkWallResult = async (row: WatchSuspicion) => {
        setUncertain(row);
        setBusyKey(row.key);
        try {
            const result = await load(row);
            if (!result || !mounted.current) return;
            const review = openWallReview(row, result);
            if (review) {
                await reloadFloorMembers(review.location.section_walls.filter(w => w.from_question).map(w => w.floor_id));
                if (mounted.current) toast.info('この質問から作った壁が登録されています。位置と寸法を確認してください。');
            } else if (stillAcceptsWalls(row, result)) {
                setError('登録した壁はまだ確認できません。図面と入力を確認し、必要なら再度仮配置してください。');
            } else {
                setError('図面や登録状況が変わりました。最新の原図と部材を照合してください。');
            }
            if (mounted.current) setUncertain(null);
        } finally {
            if (mounted.current) setBusyKey(null);
        }
    };

    // 「直す」「取り消す」: サーバーが部材を変える（要再計算になる）。終わったら変わった階の部材を読み直す
    const change = async (busy: string, run: () => Promise<WatchResult>, done: (result: WatchResult) => string,
                          nothing: string, fallback: string, wallRow?: WatchSuspicion) => {
        if (readOnly || busyKey || !mayReplaceOtherDrafts(busy)) return;
        setBusyKey(busy);
        setError(null);
        try {
            const result = await run();
            if (!mounted.current) return;
            lastLoad.current += 1;
            if (wallRow && (result.error || (result.failed_watches?.length && !createdWallReview(wallRow, result)))) {
                await checkWallResult(wallRow);
                return;
            }
            setData(result);
            const outcome = result.fixed ?? result.undone;
            if (!outcome?.count) {
                // サーバーは部材を変えていない（要再計算にもしていない）。直したとは言わない
                toast.info(nothing);
                return;
            }
            if (wallRow) openWallReview(wallRow, result);
            await reloadFloorMembers(outcome.floor_ids ?? []);
            if (mounted.current) toast.success(done(result));
        } catch (e) {
            if (!mounted.current) return;
            const status = statusOf(e);
            if (wallRow && (!status || status === 408 || status === 409 || status >= 500)) {
                if (status === 409 && codeOf(e) !== 'WATCH_CHANGED') setRefused(true);
                await checkWallResult(wallRow);
                return;
            }
            const message = formatApiError(e, fallback);
            if (statusOf(e) === 403) denyEdit();
            if (statusOf(e) === 409) {
                if (codeOf(e) !== 'WATCH_CHANGED') setRefused(true);
                await load();
            }
            if (mounted.current) setError(message);
        } finally {
            if (mounted.current) setBusyKey(null);
        }
    };
    const fix = (row: WatchSuspicion, valueM?: number, extra?: FixExtra) => void change(row.key,
        () => (extra !== undefined ? watchApi.fix(projectId, row.key, row.fingerprint, valueM,
            extra.walls && row.answer_fingerprint ? { ...extra, answerFingerprint: row.answer_fingerprint } : extra)
            : valueM !== undefined ? watchApi.fix(projectId, row.key, row.fingerprint, valueM)
                : watchApi.fix(projectId, row.key, row.fingerprint)),
        result => (row.fix?.create || row.fix?.equipment || row.fix?.walls ? CREATED : FIXED)(
            result.fixed?.count ?? 0, unitOf(row.key)),
        NOTHING_FIXED,
        '直せませんでした', extra?.walls ? row : undefined);
    const undo = (record: WatchFixRecord) => void change(`undo:${record.id}`, () => watchApi.undoFix(projectId, record.id),
        result => (record.created ? UNDONE_CREATED : UNDONE)(result.undone?.count ?? 0, unitOf(record.key)),
        NOTHING_UNDONE, '取り消せませんでした');

    const titleId = useId();
    const rows = data?.suspicions ?? [];
    const unresolved = rows.filter(row => !row.resolved);
    // 上限が分からない疑いは面積の大小を判定できない。既回答でも部材の追加が必要なものは残す。
    const unknown = unresolved.filter(row => row.high_m2 === null);
    const filters = [
        { id: 'all', label: 'すべて', items: rows },
        { id: 'unresolved', label: '未解決', items: unresolved },
        { id: 'unknown', label: '未解決・面積不明', items: unknown },
    ] as const;
    const visible = new Set(filters.find(item => item.id === filter)!.items);
    const paired = rows.find(row => visible.has(row) && openSource === cardId(row)
        && (row.fix?.walls || row.location.section_walls) && canOpenDrawing(row.location));
    const groups = [
        { title: '答えが要る疑い', items: rows.filter(r => r.state === 'unanswered' || r.state === 'stale') },
        { title: '推奨で進めたもの・知らせ（あとで直せます）', items: rows.filter(r => r.state === 'auto' || r.state === 'notified') },
        { title: '答えたもの', items: rows.filter(r => r.state === 'answered') },
    ];
    const totals = data?.totals;
    const failures = data?.failed_watches ?? [];
    const incomplete = Boolean(data?.error || failures.length);

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                tabIndex={-1}
                data-testid="watch-dialog"
                className={`flex ${paired ? 'h-[95vh]' : 'h-[90vh]'} w-full max-w-7xl flex-col rounded-lg border border-gray-700 bg-gray-900 text-gray-100 shadow-2xl outline-none`}
            >
                <header className={`flex items-start gap-3 border-b border-gray-700 px-5 ${paired ? 'py-2' : 'py-3'}`}>
                    <div className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">見落としの疑い
                            {paired && <span className="ml-3 text-sky-200">{paired.fix?.walls
                                ? '腰壁・立上りの確認と仮配置' : '登録した壁を原図と照合'}</span>}
                        </h2>
                        <p className="mt-0.5 text-xs leading-relaxed text-gray-300">
                            図面と登録した部材から、拾い漏れの疑いを探しました。AIは使っていません。
                            根拠を確かめて回答してください。数量が変わる場合は再計算が必要です。「別途」「除外」は帳票の見積条件に記載されます。
                        </p>
                    </div>
                    <button type="button" onClick={close} disabled={busyKey !== null} aria-label="見落としの疑いを閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>
                {missingTarget && <p role="status" className="px-5 py-2 text-sm text-amber-200">
                    指定された質問を確認できませんでした。現在の一覧で根拠を確認してください。
                </p>}
                {uncertain && <p role="alert" className="px-5 py-2 text-sm text-amber-200">
                    {busyKey ? '壁の登録結果を確認しています。' : '壁の登録結果の確認を保留しています。'}確認が済むまで再送しません。
                    {!busyKey && <button type="button" className="ml-2 underline" onClick={() => void checkWallResult(uncertain)}>
                        登録状況を再確認
                    </button>}
                </p>}
                {restriction && <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-sm text-amber-200">{restriction}</p>}
                {(approved || refused) && (
                    <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-xs text-amber-200">
                        この案件は承認（確定）済みのため、答えは変えられません。
                        {!restriction && '変えるには先に承認を取り消してください。'}
                    </p>
                )}
                {incomplete && (
                    <p role="alert" className="border-b border-amber-800 bg-amber-950/40 px-5 py-2 text-xs text-amber-100">
                        {data?.error ? '見張りを実行できませんでした。' : '一部を確認できませんでした。集計は確認できた範囲のみです。'}
                        {failures.length > 0 && `（${failures.map(item => item.label).join('・')}）`}
                        「確かめた項目」で原因を確認してください。
                    </p>
                )}
                <div className={paired
                    ? 'grid min-h-0 flex-1 grid-rows-[40%_60%] lg:grid-cols-[minmax(0,11fr)_minmax(0,9fr)] lg:grid-rows-1'
                    : 'grid min-h-0 flex-1 grid-cols-[minmax(0,3fr)_minmax(0,2fr)] divide-x divide-gray-800'}>
                    {paired && <section aria-label="照合中の原図" className="min-h-0 min-w-0 overflow-y-auto bg-gray-950 px-3 pb-3 text-sm">
                        <WatchDrawing projectId={projectId} location={paired.location} open wide onToggle={() => setOpenSource(null)} />
                    </section>}
                    <section aria-label="疑いの一覧" className="flex min-h-0 flex-col" data-testid="watch-suspicions">
                        {!paired && rows.length > 0 && <div className="border-b border-gray-800 px-5 py-2 text-xs">
                            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="疑いを絞り込む">
                                {filters.map(({ id, label, items }) => (
                                    <button key={id} type="button" aria-pressed={filter === id} onClick={() => {
                                        setFilter(id);
                                        setOpenSource(null);
                                        if (listRef.current) listRef.current.scrollTop = 0;
                                    }} className={`rounded border px-2.5 py-1.5 tabular-nums ${filter === id
                                        ? 'border-sky-400 bg-sky-900/60 text-sky-100'
                                        : 'border-gray-600 text-gray-200 hover:bg-gray-800'}`}>
                                        {label} {items.length}件
                                    </button>
                                ))}
                                <span role="status" className="ml-auto text-gray-300">
                                    {visible.size}件を表示{filter !== 'all' && `・${rows.length - visible.size}件を非表示`}
                                </span>
                            </div>
                            {unknown.length > 0 && <p className="mt-1.5 leading-snug text-amber-200">
                                面積不明の疑いは見込みの合計に含みません。原図と照合してください。
                            </p>}
                        </div>}
                        <div ref={listRef} className={`min-h-0 flex-1 overflow-y-auto ${paired ? 'px-3 py-2' : 'px-5 py-3'}`}>
                            {loading && <p className="text-sm text-gray-300">読み込んでいます…</p>}
                            {!loading && rows.length === 0 && !error && !incomplete && (
                                <p className="text-sm text-emerald-300">見落としの疑いはありません。</p>
                            )}
                            {rows.length > 0 && visible.size === 0 && (
                                <p className="text-sm text-gray-300">絞り込みに該当する疑いはありません。「すべて」で一覧に戻れます。</p>
                            )}
                            {/* 回答後に行の所属が変わっても、同じ根拠なら入力途中の寸法と選択を残す。 */}
                            {groups.flatMap(({ title, items }) => [
                                !paired && items.some(row => visible.has(row)) &&
                                    <h3 key={title} className="mb-2 text-sm font-bold">{title}</h3>,
                                ...items.map(row => {
                                    const id = cardId(row);
                                    return <SuspicionCard key={id} row={row} projectId={projectId}
                                        hidden={paired ? row !== paired : !visible.has(row)}
                                        readOnly={readOnly} busy={busyKey !== null || reading}
                                        paired={paired === row} selected={selectedId === id}
                                        setDraft={setDraft} mayLeave={mayLeave}
                                        reviewMember={review && matchesReview(row, review) ? review.memberId : undefined}
                                        onReview={memberId => rememberReview(projectId, reviewTarget(row, filter, memberId))}
                                        sourceOpen={openSource === id} onToggleSource={() => {
                                            if (openSource === id) setOpenSource(null);
                                            else showQuestion(row);
                                        }}
                                        onAnswer={(value, reason) => void answer(row, value, reason)}
                                        onFix={(valueM, extra) => fix(row, valueM, extra)} />;
                                }),
                            ])}
                        </div>
                    </section>
                    <section aria-label="確かめた項目" hidden={!!paired} className="min-h-0 overflow-y-auto px-5 py-3" data-testid="watch-checks">
                        {totals && !data?.error && (
                            <div className="mb-3 rounded border border-gray-700 bg-black/20 p-2 text-xs leading-relaxed">
                                <h3 className="mb-1 font-semibold">{incomplete ? '確認できた範囲の集計' : '案件全体の集計'}</h3>
                                <p data-testid="watch-flagged">{flaggedText(totals)}</p>
                                <p className={totals.unresolved || incomplete ? 'text-amber-200' : 'text-emerald-300'} data-testid="watch-unresolved">
                                    {unresolvedText(totals)}
                                    （帳票は {incomplete || totals.unresolved || (data?.overcount?.items.length ?? 0) > 0 ? '未確定' : '見張りの分は確定'}）
                                </p>
                                <OvercountSummary overcount={data?.overcount} />
                            </div>
                        )}
                        {data?.words && data.words.drawings > 0 && (
                            <div className="mb-3 flex items-center gap-2 rounded border border-gray-700 bg-black/20 p-2 text-xs"
                                data-testid="watch-words">
                                <p className="min-w-0 flex-1 leading-snug">
                                    図面の文字の手がかり: 読んだ図面 {data.words.read} 件
                                    {data.words.unread ? `・未読 ${data.words.unread} 件` : ''}
                                    {data.words.failed ? `・読めなかった図面 ${data.words.failed} 件` : ''}
                                    {data.words.section_stale ? `・断面の見出しと寸法線の読み直しが要る図面 ${data.words.section_stale} 件` : ''}
                                    {data.words.wall_stale ? `・壁の帯の読み直しが要る図面 ${data.words.wall_stale} 件` : ''}
                                    {data.words.unreadable_pages ? `・文字の無い頁 ${data.words.unreadable_pages} 頁` : ''}
                                </p>
                                {(data.words.unread > 0 || data.words.failed > 0 || (data.words.wall_stale ?? 0) > 0 || (data.words.section_stale ?? 0) > 0) && (
                                    <button type="button" onClick={() => void readWords()} disabled={readOnly || reading || busyKey !== null}
                                        className="shrink-0 rounded border border-sky-700 bg-sky-950/50 px-2 py-1 text-sky-100 hover:bg-sky-900 disabled:opacity-50">
                                        {reading ? '読んでいます…' : '図面の文字を読む（AI は使いません）'}
                                    </button>
                                )}
                            </div>
                        )}
                        {(data?.fixes ?? []).length > 0 && (
                            <section aria-label="直した記録" className="mb-3" data-testid="watch-fixes">
                                <h3 className="mb-2 text-sm font-bold">見張りで直した記録（取り消せます）</h3>
                                <ul className="space-y-1.5">
                                    {(data?.fixes ?? []).map(record => (
                                        <li key={record.id} className="rounded border border-gray-800 p-2 text-xs"
                                            data-testid="watch-fix" data-fix-id={record.id}>
                                            <div className="flex flex-wrap items-baseline gap-x-2">
                                                <span className="min-w-0 flex-1 font-bold">{record.title}</span>
                                                <span className="text-gray-400">{localTime(record.at)}</span>
                                                {record.undone_at ? (
                                                    <span className="text-gray-400">取り消し済み</span>
                                                ) : (
                                                    <button type="button" onClick={() => undo(record)}
                                                        disabled={readOnly || reading || busyKey !== null}
                                                        className="rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800 disabled:opacity-50">
                                                        {busyKey === `undo:${record.id}` ? '戻しています…' : record.created
                                                            ? `取り消す（作った ${record.created} ${unitOf(record.key)}を消す）`
                                                            : `取り消す（${record.count} ${unitOf(record.key)}を元に戻す）`}
                                                    </button>
                                                )}
                                            </div>
                                            {record.details.slice(0, 4).map(line => (
                                                <p key={line} className="mt-0.5 leading-snug text-gray-300">{line}</p>
                                            ))}
                                        </li>
                                    ))}
                                </ul>
                            </section>
                        )}
                        <h3 className="mb-2 text-sm font-bold">確かめた項目</h3>
                        <ul className="space-y-1.5">
                            {(data?.checks ?? []).map((check, index) => (
                                <li key={`${check.watch}-${check.target}-${index}`}
                                    className={`rounded border p-2 text-xs ${check.result === 'suspect' ? 'border-amber-800/60 bg-amber-950/30'
                                        : 'border-gray-800'}`}>
                                    <div className="flex flex-wrap items-baseline gap-x-2">
                                        <span className="font-bold">{check.label}</span>
                                        <span className="text-gray-300">{check.target}</span>
                                        <span className={check.result === 'suspect' ? 'text-amber-300' : check.result === 'ok'
                                            ? 'text-emerald-300' : 'text-gray-400'}>
                                            {check.result === 'skipped' && failures.some(item => item.watch === check.watch)
                                                ? '確認できず' : RESULT_LABELS[check.result]}
                                        </span>
                                    </div>
                                    <p className="mt-0.5 leading-snug text-gray-300">{check.detail}</p>
                                </li>
                            ))}
                        </ul>
                    </section>
                </div>
                <footer className={`flex items-center gap-3 border-t border-gray-700 px-5 ${paired ? 'py-1.5' : 'py-3'}`}>
                    <div className="min-w-0 flex-1 text-xs">
                        {error && <p role="alert" className="text-red-300">{error}</p>}
                    </div>
                    <button type="button" onClick={close} disabled={busyKey !== null}
                        className="rounded bg-gray-800 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-700 disabled:opacity-40">
                        閉じる
                    </button>
                </footer>
            </div>
        </div>
    );
}

type FixExtra = { skip?: string[]; thicknessM?: number; equipment?: WatchEquipmentAnswer[]; walls?: WatchWallAnswer[] };

/** 数えすぎの恐れの側の欄（2026-11-14 決め 2）。不足の見込みの下に、別の欄として出す。項目が無ければ何も出さない */
export function OvercountSummary({ overcount }: { overcount?: WatchOvercount }) {
    if (!overcount || overcount.items.length === 0) return null;
    const { totals } = overcount;
    const range = amountRange(totals.over_low_m2, totals.over_high_m2);
    // 量の分かる項目が無い時に「:・量の分からない…」と区切りから始めない（2026-11-14 写しの 2 案件で見えた）
    const parts = [
        range ? `約 ${range}㎡` : null,
        totals.unknown ? `量の分からない底盤の候補 ${totals.unknown} 枚` : null,
        totals.concrete_under_m3 ? `同じ答えでコンクリート 約 ${amountNumber(totals.concrete_under_m3)}m³ 足りない恐れ` : null,
    ].filter((part): part is string => Boolean(part));
    return (
        <div className="mt-1 border-t border-gray-700 pt-1 text-sky-200" data-testid="watch-overcount">
            <p>
                数えすぎの恐れの側（未回答）: {parts.join('・')}（不足の見込みとは足し引きしません）
            </p>
            <ul className="mt-0.5 list-disc space-y-0.5 pl-4 leading-snug text-gray-200">
                {overcount.items.map(item => <li key={item.key ?? item.kind}>{item.detail}</li>)}
            </ul>
            {overcount.stale && overcount.stale_note && <p className="mt-0.5 text-gray-400">{overcount.stale_note}</p>}
        </div>
    );
}

/** 壁の答えの疑いから、壁の質問の画面へ移る（区間ごとに答え直す・C4） */
function OpenWallQuestions({ mayLeave }: { mayLeave: () => boolean }) {
    const setWatchOpen = useProjectStore(s => s.setWatchOpen);
    const setWallQuestionsOpen = useProjectStore(s => s.setWallQuestionsOpen);
    return (
        <button type="button" data-testid="watch-open-wall-questions"
            onClick={() => { if (mayLeave()) { setWatchOpen(false); setWallQuestionsOpen(true); } }}
            className="mt-1.5 rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800">
            壁の質問を開く（区間ごとに答える）
        </button>
    );
}

function SuspicionCard({ row, projectId, hidden, readOnly, busy, sourceOpen, onToggleSource, onAnswer, onFix,
    selected, paired, mayLeave, setDraft, reviewMember, onReview }: {
    reviewMember?: string; onReview: (memberId?: string) => void;
    selected: boolean; paired: boolean; mayLeave: () => boolean; setDraft: (key: string, dirty: boolean) => void;
    row: WatchSuspicion; projectId: string; hidden: boolean; readOnly: boolean; busy: boolean;
    sourceOpen: boolean; onToggleSource: () => void;
    onAnswer: (value: string | null, reason: string) => void;
    onFix: (valueM?: number, extra?: FixExtra) => void;
}) {
    const disabled = hidden || readOnly || busy;
    const onDirty = useCallback((dirty: boolean) => setDraft(row.key, dirty), [row.key, setDraft]);
    const card = useRef<HTMLElement>(null);
    useEffect(() => {
        if (!selected || hidden) return;
        card.current?.focus({ preventScroll: true });
        card.current?.scrollIntoView?.({ block: 'start' });
    }, [selected, paired, hidden, row.state]);
    const [reason, setReason] = useState('');
    // 「その他の値」（床板の天端の質問）: 階の床からの天端を mm で入れて直す
    const [valueMm, setValueMm] = useState('');
    const parsedMm = valueMm.trim() === '' ? NaN : Number(valueMm);
    const validValue = Number.isFinite(parsedMm) && Math.abs(parsedMm) <= VALUE_LIMIT_MM;
    // 部材を作る「直す」（床の候補）: 外す区画と、厚さが読めない時の厚さ（mm）
    const creates = row.fix?.create ?? [];
    const [skippedKeys, setSkipped] = useState<string[]>([]);
    // 外した区画は、今の候補にある区画だけを数えて送る（直した後や開き直しで候補の鍵が変わると、古い鍵が残って
    // 数を間違え、送ると「中身が変わった」と断られるため）
    const skipped = skippedKeys.filter(key => creates.some(item => item.key === key));
    const [thicknessMm, setThicknessMm] = useState('');
    const parsedThickness = thicknessMm.trim() === '' ? NaN : Number(thicknessMm);
    const needsThickness = Boolean(row.fix?.thickness_required);
    const validThickness = !needsThickness
        || (Number.isFinite(parsedThickness) && parsedThickness >= THICKNESS_MIN_MM && parsedThickness <= THICKNESS_MAX_MM);
    const chosenCount = creates.length - skipped.length;
    const createExtra = (): FixExtra => ({
        ...(skipped.length > 0 ? { skip: skipped } : {}),
        ...(needsThickness ? { thicknessM: parsedThickness / 1000 } : {}),
    });
    // 古いサーバーが注意を根拠本文だけに入れていた場合は、本文を閉じない。
    const foldEvidence = paired && Array.isArray(row.location.section_warnings);
    const evidence = <>
        {paired && row.question && <p className="mt-1 text-gray-100">{row.title}</p>}
        {/* 根拠の文は行に分かれる（何が起きているか／今どう数えているか／答えると何が起きるか・2026-11-14） */}
        <p className="mt-1 whitespace-pre-line leading-snug text-gray-300" data-testid="watch-evidence">{row.evidence}</p>
        {(row.details ?? []).length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-4 leading-snug text-gray-200" data-testid="watch-details">
                {(row.details ?? []).map(line => <li key={line}>{line}</li>)}
            </ul>
        )}
    </>;
    return (
        <article ref={card} tabIndex={-1} hidden={hidden} aria-current={selected ? 'true' : undefined}
            className={`mb-3 rounded border ${paired ? 'p-2 text-sm' : 'p-3 text-xs'}
                ${selected ? 'border-sky-400 bg-sky-950/20' : row.resolved ? 'border-gray-700' : 'border-amber-800/60 bg-amber-950/20'}`}
            data-testid="watch-suspicion" data-key={row.key}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h4 className="text-sm font-bold">{paired && row.question ? row.question : row.title}</h4>
                <span className="font-bold text-amber-200">{amountText(row)}</span>
                <span className="text-gray-300">{row.state === 'answered' && !row.resolved ? '回答済み・未解決' : STATE_LABELS[row.state]}</span>
                {row.convention !== null && <span className="text-gray-400">描き方 {row.convention}</span>}
                {foldEvidence && <details className="group min-w-0 open:w-full">
                    <summary className="cursor-pointer text-sky-200 underline underline-offset-2">
                        <span className="group-open:hidden">根拠・補足を開く</span>
                        <span className="hidden group-open:inline">根拠・補足を閉じる</span>
                    </summary>
                    {evidence}
                </details>}
            </div>
            {paired && row.location.section_warnings?.map(warning =>
                <p key={warning} className="mt-1 leading-snug text-amber-200">{warning}</p>)}
            {!foldEvidence && evidence}
            {!row.resolved && overcountText(row) && (
                <p className="mt-1 leading-snug text-sky-200" data-testid="watch-overcount-line">{overcountText(row)}</p>
            )}
            {!paired && row.question && <p className="mt-1 leading-snug text-gray-100">{row.question}</p>}
            {!hidden && !paired && <WatchDrawing projectId={projectId} location={row.location} open={sourceOpen} onToggle={onToggleSource} />}
            {!hidden && !busy && row.kind === 'wall_answer_asks' && <OpenWallQuestions mayLeave={mayLeave} />}
            {row.kind === 'section_reconciliation' && !hidden && (
                <WallReviewLinks projectId={projectId} location={row.location} busy={busy} mayLeave={mayLeave}
                    reviewMember={reviewMember} onReview={onReview} />
            )}
            {row.fix?.equipment && !row.resolved && (
                <EquipmentAnswerForm specs={row.fix.specs ?? []} disabled={disabled}
                    onCreate={equipment => onFix(undefined, { equipment })} />
            )}
            {row.fix?.choose && creates.length > 0 && (
                <details className="mt-1 rounded border border-gray-700 px-2 py-1" data-testid="watch-create-choose">
                    <summary className="cursor-pointer text-gray-200">
                        作る区画を選ぶ（{chosenCount} / {creates.length} 区画。外した区画は作りません）
                    </summary>
                    <ul className="mt-1 max-h-40 space-y-0.5 overflow-y-auto pr-1">
                        {creates.map((item, index) => (
                            <li key={item.key}>
                                <label className="flex items-center gap-1.5">
                                    <input type="checkbox" checked={!skipped.includes(item.key)} disabled={disabled}
                                        data-testid="watch-create-item"
                                        onChange={event => setSkipped(cur => (event.target.checked
                                            ? cur.filter(key => key !== item.key) : [...cur, item.key]))} />
                                    <span>
                                        区画 {index + 1}（{item.area?.toLocaleString('ja-JP')}㎡・天端 {Math.round(item.top_m * 1000)}mm）
                                        {(item.cues ?? []).length > 0 && <span className="text-amber-300">・手がかり {item.cues?.join('・')}</span>}
                                    </span>
                                </label>
                            </li>
                        ))}
                    </ul>
                </details>
            )}
            {needsThickness && (
                <label className="mt-1 flex items-center gap-1" data-testid="watch-create-thickness">
                    <span>厚さが図面から読めません。作る床板の厚さ</span>
                    <input type="number" inputMode="numeric" step={1} value={thicknessMm} disabled={disabled}
                        min={THICKNESS_MIN_MM} max={THICKNESS_MAX_MM} placeholder="150" aria-label="厚さ（mm）"
                        onChange={event => setThicknessMm(event.target.value)}
                        className="w-20 rounded border border-gray-700 bg-black/30 px-1 py-0.5 text-gray-100" />
                    <span>mm</span>
                </label>
            )}
            {paired && <p className="mt-2 text-sm font-semibold text-sky-200">
                選択すると回答のみ保存します。{row.fix?.walls ? '壁の登録は下の「仮配置」で行います。' : '登録した壁は変わりません。'}
            </p>}
            <div className={`flex flex-wrap items-center gap-1.5 ${paired ? 'mt-1' : 'mt-2'}`}>
                {row.options.map(option => {
                    const chosen = row.chosen === option.value;
                    // 「直す」は答えの保存でなく、部材をサーバーが直す（直し方を持つ疑いだけ）
                    const fixes = option.value === 'fix' && Boolean(row.fix);
                    if (option.value === 'fix_value' && row.fix?.value) {
                        return (
                            <span key={option.value} className="flex items-center gap-1 rounded border border-gray-600 px-2 py-0.5"
                                data-testid="watch-fix-value">
                                <label className="flex items-center gap-1">
                                    <span>その他の値: 天端は階の床から</span>
                                    <input type="number" inputMode="numeric" step={1} value={valueMm} disabled={disabled}
                                        min={-VALUE_LIMIT_MM} max={VALUE_LIMIT_MM} placeholder="-450"
                                        aria-label="天端（階の床から mm）" data-testid="watch-fix-value-input"
                                        onChange={event => setValueMm(event.target.value)}
                                        className="w-20 rounded border border-gray-700 bg-black/30 px-1 py-0.5 text-gray-100" />
                                    <span>mm</span>
                                </label>
                                <button type="button" disabled={disabled || !validValue}
                                    onClick={() => onFix(parsedMm / 1000)} data-testid="watch-fix-value-button"
                                    className="rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50">
                                    この値で直す
                                </button>
                            </span>
                        );
                    }
                    const createBlocked = fixes && creates.length > 0 && (chosenCount <= 0 || !validThickness);
                    return (
                        <button key={option.value} type="button" disabled={disabled || createBlocked}
                            onClick={() => (fixes ? (creates.length > 0 ? onFix(undefined, createExtra()) : onFix())
                                : onAnswer(option.value, reason))}
                            data-testid={fixes ? 'watch-fix-button' : undefined}
                            aria-pressed={chosen}
                            className={`rounded border px-2 py-1 text-left disabled:cursor-not-allowed disabled:opacity-50
                                ${chosen ? 'border-amber-400 bg-amber-400/15 text-gray-50' : 'border-gray-600 text-gray-100 hover:bg-gray-800'}`}>
                            {option.label}
                            {option.value === row.recommended && (
                                <span className="ml-1 rounded border border-emerald-700 bg-emerald-950/60 px-1 text-[10px] text-emerald-200">推奨</span>
                            )}
                        </button>
                    );
                })}
                {row.state === 'answered' && (
                    <button type="button" disabled={disabled} onClick={() => onAnswer(null, reason)}
                        className="rounded px-2 py-1 text-gray-300 underline hover:text-gray-100 disabled:opacity-50">
                        {row.kind === 'section_reconciliation' ? '回答だけを取り消す（壁は残ります）' : '答えを外す'}
                    </button>
                )}
            </div>
            <label className="mt-2 flex items-center gap-2 text-gray-300">
                <span className="shrink-0">理由（任意）</span>
                <input type="text" value={reason} maxLength={500} disabled={disabled}
                    placeholder={row.answer?.reason || '例: 意匠図は別工事'}
                    onChange={event => setReason(event.target.value)}
                    className="min-w-0 flex-1 rounded border border-gray-700 bg-black/30 px-2 py-1 text-gray-100" />
            </label>
            {row.fix?.walls && !row.resolved && (
                <>
                    {row.state === 'answered' && <p className="mt-2 font-semibold text-amber-200">
                        回答を保存しました。壁はまだ登録されていません。
                    </p>}
                    <WallAnswerForm floorIds={row.fix.floors ?? []} disabled={disabled} onDirty={onDirty}
                        onCreate={walls => onFix(undefined, { walls })} />
                </>
            )}
        </article>
    );
}

/** 設備基礎の答えの 1 行（画面の入力のまま・mm の文字） */
type EquipmentRow = { id: number; floorId: string; width: string; depth: string; height: string; count: string };

function mm(text: string): number {
    return text.trim() === '' ? NaN : Number(text);
}

function inRange(value: number, range: { min: number; max: number }): boolean {
    return Number.isFinite(value) && value >= range.min && value <= range.max;
}

/** 1 行が送れる形か（階あり・寸法がサーバーの範囲・個数が 1 以上の整数） */
export function equipmentRowValid(row: Omit<EquipmentRow, 'id'>): boolean {
    const count = mm(row.count);
    return row.floorId !== '' && inRange(mm(row.width), EQUIPMENT_SIDE_MM) && inRange(mm(row.depth), EQUIPMENT_SIDE_MM)
        && inRange(mm(row.height), EQUIPMENT_HEIGHT_MM) && Number.isInteger(count) && count >= 1;
}

function specText(spec: WatchEquipmentSpec): string {
    const size = spec.width_mm !== null && spec.depth_mm !== null
        ? `${spec.width_mm}×${spec.depth_mm}×H${spec.height_mm}` : `H${spec.height_mm}（幅と奥行は図面で）`;
    return spec.notes ? `${size}・注記 ${spec.notes} か所` : size;
}

function rowFromSpec(id: number, spec?: WatchEquipmentSpec): EquipmentRow {
    return {
        id, floorId: '', count: '',
        width: spec?.width_mm != null ? String(spec.width_mm) : '',
        depth: spec?.depth_mm != null ? String(spec.depth_mm) : '',
        height: spec ? String(spec.height_mm) : '',
    };
}

/** 設備基礎の質問の答えの欄（C5・2026-11-22）。階・幅・奥行・高さ（mm）・個数の行を入れて、設備基礎の部材を作る。
 *  図面の注記の寸法（推奨）は最初の行に入れ、ほかの寸法は押すと行が増える。階と個数は人が図面で数えて入れる
 *  （注記の数は基礎の数と限らない＝描き方の知識 47）。位置はサーバーが仮に置く（読取確認で確かめる） */
function EquipmentAnswerForm({ specs, disabled, onCreate }: {
    specs: WatchEquipmentSpec[]; disabled: boolean; onCreate: (equipment: WatchEquipmentAnswer[]) => void;
}) {
    const floors = useProjectStore(s => s.currentProject?.floors) ?? [];
    const nextId = useRef(1);
    const [rows, setRows] = useState<EquipmentRow[]>(() => [rowFromSpec(0, specs[0])]);
    const update = (id: number, field: keyof Omit<EquipmentRow, 'id'>, value: string) =>
        setRows(cur => cur.map(row => (row.id === id ? { ...row, [field]: value } : row)));
    const addRow = (spec?: WatchEquipmentSpec) => setRows(cur => (cur.length >= EQUIPMENT_MAX_ROWS ? cur
        : [...cur, rowFromSpec(nextId.current++, spec)]));
    const total = rows.reduce((sum, row) => sum + (Number.isInteger(mm(row.count)) ? mm(row.count) : 0), 0);
    const allValid = rows.length > 0 && rows.every(equipmentRowValid);
    const tooMany = total > EQUIPMENT_MAX_BLOCKS;
    const submit = () => onCreate(rows.map(row => ({
        floor_id: row.floorId, width_m: mm(row.width) / 1000, depth_m: mm(row.depth) / 1000,
        height_m: mm(row.height) / 1000, count: mm(row.count),
    })));
    const input = 'w-16 rounded border border-gray-700 bg-black/30 px-1 py-0.5 text-right text-gray-100';
    return (
        <div className="mt-1.5 rounded border border-gray-700 px-2 py-1.5" data-testid="watch-equipment">
            <p className="leading-snug text-gray-200">
                寸法と個数を入れて設備基礎を作る（幅・奥行・高さは mm。個数は図面で数えてください。注記の数は基礎の数と限りません）
            </p>
            {specs.length > 0 && (
                <div className="mt-1 flex flex-wrap items-center gap-1" data-testid="watch-equipment-specs">
                    <span className="text-gray-400">図面の注記の寸法（押すと行を足す）:</span>
                    {specs.map(spec => (
                        <button key={specText(spec)} type="button" disabled={disabled || rows.length >= EQUIPMENT_MAX_ROWS}
                            onClick={() => addRow(spec)} data-testid="watch-equipment-spec"
                            className="rounded border border-emerald-800 bg-emerald-950/40 px-1.5 py-0.5 text-emerald-100 hover:bg-emerald-900/50 disabled:opacity-50">
                            {specText(spec)}
                        </button>
                    ))}
                </div>
            )}
            <table className="mt-1 border-separate border-spacing-x-1 border-spacing-y-0.5">
                <thead className="text-gray-400">
                    <tr><th className="text-left font-normal">階</th><th className="font-normal">幅</th>
                        <th className="font-normal">奥行</th><th className="font-normal">高さ</th>
                        <th className="font-normal">個数</th><th /></tr>
                </thead>
                <tbody>
                    {rows.map((row, index) => (
                        <tr key={row.id} data-testid="watch-equipment-row"
                            className={equipmentRowValid(row) ? '' : 'text-amber-200'}>
                            <td>
                                <select value={row.floorId} disabled={disabled} aria-label={`${index + 1} 行目の階`}
                                    onChange={event => update(row.id, 'floorId', event.target.value)}
                                    className="rounded border border-gray-700 bg-black/30 px-1 py-0.5 text-gray-100">
                                    <option value="">階を選ぶ</option>
                                    {floors.map(floor => <option key={floor.id} value={floor.id}>{floor.name}</option>)}
                                </select>
                            </td>
                            {(['width', 'depth', 'height'] as const).map(field => (
                                <td key={field}>
                                    <input type="number" inputMode="numeric" step={1} value={row[field]} disabled={disabled}
                                        aria-label={`${index + 1} 行目の${field === 'width' ? '幅' : field === 'depth' ? '奥行' : '高さ'}（mm）`}
                                        min={field === 'height' ? EQUIPMENT_HEIGHT_MM.min : EQUIPMENT_SIDE_MM.min}
                                        max={field === 'height' ? EQUIPMENT_HEIGHT_MM.max : EQUIPMENT_SIDE_MM.max}
                                        onChange={event => update(row.id, field, event.target.value)} className={input} />
                                </td>
                            ))}
                            <td>
                                <input type="number" inputMode="numeric" step={1} min={1} max={EQUIPMENT_MAX_BLOCKS}
                                    value={row.count} disabled={disabled} aria-label={`${index + 1} 行目の個数`}
                                    onChange={event => update(row.id, 'count', event.target.value)} className={input} />
                            </td>
                            <td>
                                {rows.length > 1 && (
                                    <button type="button" disabled={disabled} aria-label={`${index + 1} 行目を消す`}
                                        onClick={() => setRows(cur => cur.filter(other => other.id !== row.id))}
                                        className="px-1 text-gray-400 underline hover:text-gray-100 disabled:opacity-50">消す</button>
                                )}
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
            <div className="mt-1 flex flex-wrap items-center gap-2">
                <button type="button" disabled={disabled || rows.length >= EQUIPMENT_MAX_ROWS} onClick={() => addRow()}
                    className="rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800 disabled:opacity-50">
                    行を足す
                </button>
                <button type="button" disabled={disabled || !allValid || tooMany} onClick={submit}
                    data-testid="watch-equipment-create"
                    className="rounded border border-amber-500 bg-amber-500/15 px-2 py-0.5 text-gray-50 hover:bg-amber-500/25 disabled:cursor-not-allowed disabled:opacity-50">
                    この寸法で設備基礎を作る（合計 {total} 個）
                </button>
                {tooMany && <span className="text-amber-200">1 回に作れるのは {EQUIPMENT_MAX_BLOCKS} 個までです</span>}
                {!allValid && !tooMany && (
                    <span className="text-gray-400" data-testid="watch-equipment-hint">
                        どの行も、階・幅と奥行 {EQUIPMENT_SIDE_MM.min}〜{EQUIPMENT_SIDE_MM.max.toLocaleString('ja-JP')}mm・高さ {EQUIPMENT_HEIGHT_MM.min}〜{EQUIPMENT_HEIGHT_MM.max.toLocaleString('ja-JP')}mm・個数を入れてください
                    </span>
                )}
            </div>
            <p className="mt-1 leading-snug text-gray-400">
                作った設備基礎は未確認です。位置は図面から読まずに、ほかの部材に接しない所へ仮に置きます（型枠は周長×高さで位置によりません）。読取確認で位置と寸法を確かめてください
            </p>
        </div>
    );
}
