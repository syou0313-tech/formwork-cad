'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Member, useProjectStore, type MemberReviewSeen } from '@/store/useProjectStore';
import type { MemberInputReview } from '@/types/inputReview';

interface Props {
    member: Member;
    drawings?: { id: string; filename: string; page_count: number }[];
}

const labels: Record<string, string> = { width: '幅（X寸法）', depth: '奥行（Y寸法）', height: '高さ・厚さ（Z寸法）', pos_x: '中心 X', pos_y: '中心 Y', offset_x: 'X 偏心', offset_y: 'Y 偏心', step_count: '段数', riser: '蹴上', tread: '踏面' };
const numericFields = ['width', 'depth', 'height', 'pos_x', 'pos_y', 'offset_x', 'offset_y'] as const;
const reviewFields = ['basis', 'reference', 'level', 'note', 'shapeNote'] as const;
const sourceFields = ['drawingId', 'page'] as const;
const fieldLabels: Record<string, string> = { ...labels, basis: '採用寸法の基準', reference: '標高の基準', level: '階基準からの標高', note: '採用根拠', shapeNote: '形状の補足', drawingId: '照合する図面', page: '図面の頁' };

interface FormFields extends Record<typeof numericFields[number], string> {
    basis: MemberInputReview['basis'] | '';
    reference: MemberInputReview['level_reference'] | '';
    level: string;
    note: string;
    shapeNote: string;
    drawingId: string;
    page: string;
}
type FieldKey = keyof FormFields;
const allFields = [...numericFields, ...reviewFields, ...sourceFields] as FieldKey[];
const numberLike = new Set<FieldKey>([...numericFields, 'level', 'page']);

const reviewOf = (member: Member) => member.properties?.input_review as Partial<MemberInputReview> | undefined;

/** 部材の保存値を、フォームの欄の表示へ直す */
function fieldsOf(member: Member): FormFields {
    const review = reviewOf(member);
    return {
        ...Object.fromEntries(numericFields.map(key => [key,
            member[key] == null || (['width', 'depth', 'height'].includes(key) && member[key] === 0)
                ? '' : String(member[key] ?? 0),
        ])) as Record<typeof numericFields[number], string>,
        basis: review?.basis ?? '',
        reference: review?.level_reference ?? '',
        level: review?.level_value_m == null ? '' : String(review.level_value_m),
        note: review?.note ?? '',
        shapeNote: review?.shape_note ?? '',
        drawingId: member.source_drawing_id ?? '',
        page: String(member.source_page ?? 1),
    };
}

/** 「.7」と「0.7」は同じ値。空欄と 0 は別 */
function sameField(key: FieldKey, left: string, right: string): boolean {
    if (!numberLike.has(key)) return left === right;
    const a = left.trim();
    const b = right.trim();
    if (a === '' || b === '') return a === b;
    return Number(a) === Number(b);
}

interface SeenState {
    /** フォームが見せた欄の値。利用者の編集はこれとの差で判定する */
    fields: FormFields;
    /** 同じ時点のサーバーの値。保存の「見ていた値」としてそのまま送る */
    raw: Required<Pick<MemberReviewSeen, 'values' | 'properties'>>;
    fingerprint: string | null;
}

const rawOf = (member: Member): SeenState['raw'] => ({
    values: Object.fromEntries([...numericFields, 'source_drawing_id', 'source_page', 'source_bbox']
        .map(key => [key, (member as unknown as Record<string, unknown>)[key] ?? null])),
    properties: { input_review: member.properties?.input_review ?? null },
});
const fingerprintOf = (member: Member) => member.input_status?.input_fingerprint ?? null;
const seenOf = (member: Member): SeenState => ({ fields: fieldsOf(member), raw: rawOf(member), fingerprint: fingerprintOf(member) });

/** 原読取値は変更せず、採用する入力と人の確認根拠を保存する。 */
export function MemberInputReviewForm(props: Props) {
    const projectId = useProjectStore().currentProject?.id ?? '';
    return <ReviewForm key={projectId + ':' + props.member.id} {...props} />;
}

function ReviewForm({ member, drawings = [] }: Props) {
    const { currentProject, submitMemberReview, resolveMemberEvidence } = useProjectStore();
    const [savedMember, setSavedMember] = useState(member);
    const [evidenceNotes, setEvidenceNotes] = useState<Record<string, string>>({});
    const actionPending = useRef(false);
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);
    const [form, setForm] = useState<FormFields>(() => fieldsOf(member));
    const { basis, reference, level, note, shapeNote, drawingId, page } = form;
    const values = form;
    const setField = <K extends FieldKey>(key: K, value: FormFields[K]) => {
        setEvidenceNotes({});
        setForm(current => ({ ...current, [key]: value }));
    };
    const [dimensionsChecked, setDimensionsChecked] = useState(reviewOf(member)?.dimensions_checked ?? false);
    const [positionChecked, setPositionChecked] = useState(reviewOf(member)?.position_checked ?? false);
    // フォームが見せている内容。これと違う欄だけを保存し、保存の「見ていた値」と入力の指紋もここから作る。
    // ストアの最新値から作ると、フォームに出ていない他の人の値を見たことになり、確認なしで上書きしたり
    // 古い表示のまま確認済みにしたりする
    const seen = useRef<SeenState>(seenOf(member));
    // 自分の保存の時点の部材。応答を取り込み済みなので、同じものが遅れて届いても他の変更と扱わない
    const settledMember = useRef<Member | null>(null);
    const latestMember = useRef(member);
    latestMember.current = member;
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState('');
    const readOnly = !!member.is_locked || !!member.is_deleted || currentProject?.settings?.status === 'approved';
    const evidenceReview = savedMember.input_status?.evidence_review;
    const allEvidenceIssues = evidenceReview?.issues ?? [];
    const evidenceIssues = allEvidenceIssues.filter(issue => issue.resolution_kind !== 'typed_input');
    const pendingTypedIssues = allEvidenceIssues.filter(issue => issue.resolution_kind === 'typed_input' && !issue.resolved);
    const hasEvidenceIssues = evidenceIssues.length > 0;
    const pendingEvidence = evidenceIssues.filter(issue => !issue.resolved || issue.state !== 'resolved');
    const hasPendingEvidence = pendingEvidence.length > 0;
    const savedFields = fieldsOf(savedMember);
    const dirty = allFields.some(key => !sameField(key, form[key], savedFields[key]));
    const evidenceContextReady = !!evidenceReview?.context_fingerprint
        && evidenceReview.context_fingerprint === fingerprintOf(savedMember)
        && evidenceReview.context_fingerprint === seen.current.fingerprint;
    const savedSourceReady = !!savedMember.source_drawing_id
        && Number.isInteger(savedMember.source_page) && Number(savedMember.source_page) > 0;
    const sourceName = drawings.find(drawing => drawing.id === savedMember.source_drawing_id)?.filename
        ?? savedMember.source_drawing_id ?? '未指定';
    const control = 'w-full rounded border border-zinc-600 bg-zinc-950 px-2 py-1.5 text-zinc-100 disabled:opacity-50';

    // 開いた後に保存値が変わったら、未編集の欄を新しい値へ入れ直して照合をやり直してもらう。
    // 編集中の欄は入力を残し、見ていた値も進めない（保存すると確認画面に出る）
    useEffect(() => {
        if (busy || member === settledMember.current) return;
        setSavedMember(member);
        const base = seen.current;
        const now = fieldsOf(member);
        const fingerprintChanged = fingerprintOf(member) !== base.fingerprint;
        if (fingerprintChanged) setEvidenceNotes({});
        const moved = allFields.filter(key => !sameField(key, now[key], base.fields[key]));
        if (moved.length === 0 && !fingerprintChanged) return;

        const nextForm: FormFields = { ...form };
        const nextFields: FormFields = { ...base.fields };
        const reflected: FieldKey[] = [];
        const kept: FieldKey[] = [];
        const write = <K extends FieldKey>(target: FormFields, key: K) => { target[key] = now[key]; };
        for (const key of moved) {
            if (sameField(key, form[key], base.fields[key])) {
                write(nextForm, key); write(nextFields, key); reflected.push(key);
            } else if (sameField(key, form[key], now[key])) {
                write(nextFields, key);
            } else {
                kept.push(key);
            }
        }
        const raw = rawOf(member);
        const keptValues = kept.filter(key => (numericFields as readonly FieldKey[]).includes(key));
        keptValues.forEach(key => { raw.values[key] = base.raw.values[key]; });
        if (kept.some(key => (reviewFields as readonly FieldKey[]).includes(key))) raw.properties = base.raw.properties;
        if (kept.some(key => (sourceFields as readonly FieldKey[]).includes(key))) {
            for (const key of ['source_drawing_id', 'source_page', 'source_bbox']) raw.values[key] = base.raw.values[key];
        }
        seen.current = { fields: nextFields, raw, fingerprint: fingerprintOf(member) };
        setForm(nextForm);
        setDimensionsChecked(false);
        setPositionChecked(false);
        const names = (keys: FieldKey[]) => keys.map(key => fieldLabels[key] ?? key).join('、');
        setMessage([
            reflected.length > 0
                ? `他の変更を反映しました（${names(reflected)}）。値を確かめて照合し直してください。`
                : '他の変更があったため照合のチェックを外しました。値を確かめて照合し直してください。',
            kept.length > 0 ? `${names(kept)}は保存値も変わっています。入力は残しました。保存すると確認画面で選べます。` : '',
        ].filter(Boolean).join(' '));
        // form は打鍵のたびに変わる。読み直しの契機は部材の変化と保存の終わりだけ
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [member, busy]);

    // 案内はパネルの一番下に出る。パネルが長く、スクロールしないと見えない幅があるので見える所へ出す
    const messageRef = useRef<HTMLParagraphElement | null>(null);
    useEffect(() => {
        if (message) messageRef.current?.scrollIntoView?.({ block: 'nearest' });
    }, [message]);

    const responseIsCurrent = (started: Member, saved: Member) => {
        const latest = latestMember.current;
        return mounted.current && saved.id === member.id && (latest === started
            || fingerprintOf(latest) === fingerprintOf(started)
            || fingerprintOf(latest) === fingerprintOf(saved));
    };

    const acceptSaved = (saved: Member) => {
        seen.current = seenOf(saved);
        setForm(seen.current.fields);
        setSavedMember(saved);
        settledMember.current = latestMember.current;
    };

    const submit = async (confirm: boolean) => {
        if (actionPending.current || readOnly) return;
        setMessage('');
        if (confirm && hasEvidenceIssues && (dirty || hasPendingEvidence || !evidenceContextReady)) {
            setMessage('まず採用入力を保存し、保存済みの原図・頁に対して未解決項目ごとの根拠を登録してください。');
            return;
        }
        const requiredPositions = [member.grid_id_x ? 'offset_x' : 'pos_x', member.grid_id_y ? 'offset_y' : 'pos_y'] as const;
        if (requiredPositions.some(key => values[key].trim() === '')) {
            setMessage('位置・偏心が空欄です。原点または偏心なしの場合も、該当欄へ 0 を明示入力してください。'); return;
        }
        const numbers = Object.fromEntries(numericFields.map(key => [key, values[key].trim() === '' ? 0 : Number(values[key])])) as Partial<Record<typeof numericFields[number], number>>;
        if (Object.values(numbers).some(value => value !== undefined && !Number.isFinite(value))) {
            setMessage('寸法・位置には有限の数値を入力してください。'); return;
        }
        const requiredDimensions = member.input_status?.required_fields.filter(key => ['width', 'depth', 'height'].includes(key)) ?? ['width', 'depth', 'height'];
        if (confirm && requiredDimensions.some(key => !(Number(numbers[key as keyof typeof numbers]) > 0))) {
            setMessage('必要な寸法を正の数値で入力してください。未読の値は確認済みにできません。'); return;
        }
        if (level.trim() !== '' && !Number.isFinite(Number(level))) {
            setMessage('標高には有限の数値を入力してください。'); return;
        }
        if (confirm && (!basis || !reference || level.trim() === '' || !note.trim() || !dimensionsChecked || !positionChecked)) {
            setMessage('採用寸法の基準、標高の基準と値、根拠、2つの照合チェックを入力してください。'); return;
        }
        const selectedDrawing = drawings.find(d => d.id === drawingId);
        if (drawingId && (!Number.isInteger(Number(page)) || Number(page) < 1 || (selectedDrawing && Number(page) > selectedDrawing.page_count))) {
            setMessage('図面の有効な頁番号を入力してください。'); return;
        }
        const inputReview = {
            basis: basis || undefined, note: note.trim(), level_reference: reference || undefined,
            level_value_m: level.trim() === '' ? undefined : Number(level), level_datum: 'floor',
            dimensions_checked: dimensionsChecked, position_checked: positionChecked, shape_note: shapeNote.trim(),
        };
        // 図面の指定を変えた時だけ出所を送る。図面が未選択で保存値にも図面がない部材は、
        // 直接取り込んだ頁と枠を持っていることがあり、送ると消してしまう
        // 比較の相手は今の保存値。見ていた値に打ち直した欄も、保存値と違えば送って確認画面に出す
        const current = fieldsOf(savedMember);
        const sourceChanged = drawingId !== current.drawingId || (drawingId !== '' && !sameField('page', page, current.page));
        const updates: Partial<Member> = {
            ...Object.fromEntries(numericFields
                .filter(key => !sameField(key, values[key], current[key]))
                .map(key => [key, numbers[key]])),
            properties: { ...savedMember.properties, input_review: inputReview },
            ...(sourceChanged ? {
                source_drawing_id: drawingId || null, source_page: drawingId ? Number(page) : null,
                source_bbox: drawingId === member.source_drawing_id && Number(page) === member.source_page ? member.source_bbox : null,
            } : {}),
        };
        const started = latestMember.current;
        actionPending.current = true;
        setBusy(true);
        try {
            const saved = await submitMemberReview(member.id, updates, {
                confirm,
                seen: { ...seen.current.raw, inputFingerprint: seen.current.fingerprint },
            });
            if (!mounted.current) return;
            if (saved && !responseIsCurrent(started, saved)) {
                setMessage('保存中に入力が変わりました。最新の保存値を確認して照合し直してください。');
                return;
            }
            if (saved) {
                acceptSaved(saved);
                setEvidenceNotes({});
                if (!confirm && saved.input_status?.evidence_review?.issues.some(issue => issue.resolution_kind !== 'typed_input')) {
                    setDimensionsChecked(false);
                    setPositionChecked(false);
                }
            }
            setMessage(saved ? (confirm ? '原図との照合を確認済みとして保存しました。積算を実行して数量を更新してください。' : '入力を保存しました。確認済みにはしていません。') : '保存できませんでした。表示された理由を確認し、再試行してください。');
        } catch {
            if (mounted.current) setMessage('保存を確認できませんでした。入力を残しました。保存状態を確認してから再試行してください。');
        } finally {
            actionPending.current = false;
            if (mounted.current) setBusy(false);
        }
    };

    const registerEvidence = async (issueId: string) => {
        if (actionPending.current || readOnly) return;
        if (dirty || !evidenceContextReady || !savedSourceReady) {
            setMessage('寸法・位置・出典の図面と頁を先に保存してから、項目別根拠を登録してください。');
            return;
        }
        const issue = pendingEvidence.find(item => item.id === issueId);
        const explanation = evidenceNotes[issueId]?.trim();
        if (!issue || !explanation) {
            setMessage('この未解決項目について、原図の寸法線・部材・軸との対応と採用理由を入力してください。');
            return;
        }
        const context = evidenceReview!.context_fingerprint;
        const started = latestMember.current;
        actionPending.current = true;
        setBusy(true);
        setMessage('');
        try {
            const saved = await resolveMemberEvidence(member.id, [{
                issue_id: issueId, note: explanation,
                source_drawing_id: savedMember.source_drawing_id!,
                source_page: savedMember.source_page!,
            }], context);
            if (!mounted.current) return;
            if (saved && !responseIsCurrent(started, saved)) {
                setEvidenceNotes({});
                setMessage('登録中に入力が変わりました。最新の保存値と原図を照合し直してください。');
                return;
            }
            const registered = saved?.input_status?.evidence_review;
            const accepted = registered?.context_fingerprint === context
                && registered.issues.some(item => item.id === issueId && item.resolved && item.state === 'resolved'
                    && item.resolution?.note === explanation
                    && item.resolution?.source_drawing_id === savedMember.source_drawing_id
                    && item.resolution?.source_page === savedMember.source_page);
            if (saved) acceptSaved(saved);
            if (!accepted) {
                setMessage('根拠の登録を確認できませんでした。保存状態を確認して再試行してください。');
                return;
            }
            setEvidenceNotes(current => {
                const next = { ...current };
                delete next[issueId];
                return next;
            });
            setMessage('この項目の根拠を登録しました。残りの項目と照合チェックを確認してください。');
        } catch {
            if (mounted.current) setMessage('根拠の登録を確認できませんでした。入力した説明は残しました。保存状態を確認して再試行してください。');
        } finally {
            actionPending.current = false;
            if (mounted.current) setBusy(false);
        }
    };
    const center = reference && level.trim() !== '' && Number.isFinite(Number(level)) && Number(values.height) > 0
        ? Number(level) + (reference === 'top' ? -1 : reference === 'bottom' ? 1 : 0) * Number(values.height) / 2 : null;

    const confirmationChecks = <div className="space-y-2">
<label className="flex items-start gap-2"><input type="checkbox" checked={dimensionsChecked} onChange={event => setDimensionsChecked(event.target.checked)} />寸法・採用基準・対象範囲を原図または追加資料と照合した</label>
            <label className="flex items-start gap-2"><input type="checkbox" checked={positionChecked} onChange={event => setPositionChecked(event.target.checked)} />位置・偏心・天端／下端／中心を照合した</label>
    </div>;
    const confirmButton = <button type="button" className="rounded bg-blue-700 px-3 py-2 disabled:opacity-50" disabled={hasEvidenceIssues && (dirty || hasPendingEvidence || !evidenceContextReady)} onClick={() => void submit(true)}>照合して確認済みにする</button>;

    return <section className="border-t border-zinc-700 p-3 space-y-3 text-xs" aria-label="採用入力と原図確認">
        <h3 className="text-sm font-semibold">採用入力と原図確認</h3>
        <p className="text-zinc-400">AIの読取記録は保持します。未読・不足は原図や追加資料で補い、保存後に照合を明示確認してください。寸法・位置は m 単位です。</p>
        <p className="text-zinc-400">幅・奥行は平面上の X・Y 方向です。梁・壁は平面の長辺と短辺を方向に合わせ、梁のせい・床の厚さは Z 寸法へ入力してください。</p>
        {savedMember.input_status && <div className="rounded border border-amber-800 p-2" role="status">
            {savedMember.input_status.is_confirmed ? '入力確認済み' : '入力確認が必要です。確信度の高さは確認の代わりになりません。'}
            {savedMember.input_status.missing_fields.length > 0 && <p>不足: {savedMember.input_status.missing_fields.map(field => labels[field] ?? field).join('、')}</p>}
            {savedMember.input_status.issues.map((issue, index) => <p key={index}>{issue}</p>)}
            {pendingTypedIssues.length > 0 && <p>標高・採用基準・形状の専用欄と、寸法・配置の照合のチェックで確認する項目があります。該当欄を補い、照合のチェックを付けて、入力を保存または確認してください。これらに項目別根拠の登録は不要です。</p>}
        </div>}
        {hasEvidenceIssues && <div className="rounded border border-sky-900 p-2 space-y-1" role="status">
            <p>1. 寸法・位置・採用根拠を保存 → 2. 原図を確認し、項目別根拠を登録 → 照合して確認済みにする</p>
            <p>{dirty ? '未保存の入力があります。項目別根拠の登録と確認は保存後に行ってください。' : '表示中の採用入力は保存済みです。'}</p>
            <p>保存済みの出典: {sourceName} / {savedMember.source_page ?? '未指定'} 頁</p>
            <p>保存済みの寸法: X {savedMember.width ?? '未入力'} / Y {savedMember.depth ?? '未入力'} / Z {savedMember.height ?? '未入力'} m</p>
            <p>寸法・位置・部材・出典・採用根拠を変更して保存すると、登録済みの項目別根拠は失効します。</p>
        </div>}
        <fieldset disabled={readOnly || busy} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">{numericFields.map(key => <label key={key}>{labels[key]} (m)
                <input aria-label={`${labels[key]} (m)`} type="number" step="0.001" className={control} value={values[key]} placeholder={['width', 'depth', 'height'].includes(key) ? '未入力' : '0'}
                    onChange={event => { setField(key, event.target.value); if (['width', 'depth', 'height'].includes(key)) setDimensionsChecked(false); else setPositionChecked(false); }} />
            </label>)}</div>
            <p className="text-zinc-400">通り芯に紐付く部材の位置は X/Y 偏心で補正します。中心 X/Y は通り芯未設定時の位置です。</p>
            <label className="block">採用寸法の基準
                <select aria-label="採用寸法の基準" className={control} value={basis} onChange={event => { setField('basis', event.target.value as typeof basis); setDimensionsChecked(false); }}>
                    <option value="">選択してください</option><option value="design">構造寸法（設計）</option><option value="shop">施工寸法（増打等を含む）</option><option value="custom">個別の根拠で採用</option>
                </select>
            </label>
            <p className="text-zinc-400">案件の表示基準: {currentProject?.quantity_basis === 'shop' ? '施工' : '設計'}。括弧内外のどちらを採ったかも根拠へ記録してください。</p>
            <div className="grid grid-cols-2 gap-2">
                <label>標高の基準<select aria-label="標高の基準" value={reference} className={control} onChange={event => { setField('reference', event.target.value as typeof reference); setPositionChecked(false); }}>
                    <option value="">選択してください</option><option value="top">天端</option><option value="bottom">下端</option><option value="center">中心</option>
                </select></label>
                <label>階基準からの標高 (m)<input aria-label="階基準からの標高 (m)" type="number" step="0.001" className={control} value={level} placeholder="例: -0.350" onChange={event => { setField('level', event.target.value); setPositionChecked(false); }} /></label>
            </div>
            <p className="text-zinc-400">負の値は階基準より下。{center == null ? '天端・下端と中心を区別して入力してください。' : `階基準からの中心高さ: ${Number(center.toFixed(6))} m（保存時にサーバーで換算）`}</p>
            <label className="block">採用根拠（原図・追加資料の頁、符号、寸法の読み分け）<textarea aria-label="採用根拠" value={note} className={control} rows={3} onChange={event => { setField('note', event.target.value); setDimensionsChecked(false); setPositionChecked(false); }} /></label>
            <label className="block">変断面・段差・範囲等の補足<textarea aria-label="形状の補足" value={shapeNote} className={control} rows={2} onChange={event => { setField('shapeNote', event.target.value); setDimensionsChecked(false); }} /></label>
            <p className="text-zinc-400">補足文だけでは形状や数量は変わりません。変断面・段差は対応する形状入力や部材分割で表し、表せない場合は確認を保留してください。同じ部材の別図面への再掲を重複計上しないでください。</p>
            {drawings.length > 0 && <div className="grid grid-cols-[1fr_5rem] gap-2">
                <label>照合する図面<select aria-label="照合する図面" className={control} value={drawingId} onChange={event => { setEvidenceNotes({}); setForm(current => ({ ...current, drawingId: event.target.value, page: '1' })); setDimensionsChecked(false); setPositionChecked(false); }}><option value="">未指定</option>{drawings.map(drawing => <option key={drawing.id} value={drawing.id}>{drawing.filename}</option>)}</select></label>
                <label>頁<input aria-label="図面の頁" type="number" min="1" step="1" className={control} value={page} onChange={event => { setField('page', event.target.value); setDimensionsChecked(false); setPositionChecked(false); }} /></label>
            </div>}
            {!hasEvidenceIssues && confirmationChecks}
            <div className="flex flex-wrap gap-2"><button type="button" className="rounded bg-zinc-700 px-3 py-2" onClick={() => void submit(false)}>入力を保存</button>{!hasEvidenceIssues && confirmButton}</div>
        </fieldset>
        {hasEvidenceIssues && <section aria-label="保存済み入力の項目別根拠" className="space-y-2 rounded border border-amber-700 p-2">
            <h4 className="font-semibold">2. 原図との対応を項目ごとに確認</h4>
            <p>未解決: {pendingEvidence.length} / {evidenceIssues.length} 件。原図の該当頁で部材・寸法線・軸を確認し、候補を採る／採らない理由を具体的に記録してください。一般的な照合チェックでは解除されません。</p>
            {!savedSourceReady && <p className="text-amber-300">出典の図面と有効な頁を選び、先に入力を保存してください。</p>}
            {evidenceIssues.map((issue, index) => <div key={issue.id} className="space-y-2 border-t border-zinc-700 pt-2">
                <p className="whitespace-pre-wrap break-words">{index + 1}. {issue.message}</p>
                <p>{issue.resolved && issue.state === 'resolved' ? '登録済み（保存済み入力に対する根拠）' : issue.state === 'stale' ? '再確認が必要（入力変更により以前の根拠は失効）' : '未解決'}</p>
                {issue.resolution && <p className="whitespace-pre-wrap break-words">前回登録の根拠: {issue.resolution.note}（{drawings.find(drawing => drawing.id === issue.resolution?.source_drawing_id)?.filename ?? issue.resolution.source_drawing_id} / {issue.resolution.source_page} 頁）</p>}
                {(!issue.resolved || issue.state !== 'resolved') && <fieldset disabled={readOnly || busy || dirty || !evidenceContextReady || !savedSourceReady} className="space-y-2">
                    <label className="block">この項目の根拠
                        <textarea aria-label={'項目 ' + (index + 1) + ' の根拠'} className={control} rows={3} maxLength={4000} value={evidenceNotes[issue.id] ?? ''}
                            placeholder="該当する部材・寸法線・X/Y/Z方向・他の候補との区別を記入"
                            onChange={event => setEvidenceNotes(current => ({ ...current, [issue.id]: event.target.value }))} />
                    </label>
                    <button type="button" className="rounded bg-sky-800 px-3 py-2 disabled:opacity-50"
                        aria-label={'項目 ' + (index + 1) + ' の根拠を登録'}
                        onClick={() => void registerEvidence(issue.id)}>この項目の根拠を登録</button>
                </fieldset>}
            </div>)}
            <fieldset disabled={readOnly || busy} className="space-y-2 border-t border-zinc-700 pt-2">
                <p>全項目の根拠登録後、保存済みの寸法と位置をもう一度確認してください。</p>
                {confirmationChecks}
                {confirmButton}
            </fieldset>
        </section>}
        {readOnly && <p>ロック中・承認済み・削除済みの部材は編集できません。</p>}
        {busy && <p role="status">保存中…</p>}
        {message && <p ref={messageRef} role="status">{message}</p>}
    </section>;
}
