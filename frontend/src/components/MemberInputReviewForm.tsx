'use client';

import React, { useState } from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';
import type { MemberInputReview } from '@/types/inputReview';

interface Props {
    member: Member;
    drawings?: { id: string; filename: string; page_count: number }[];
}

const labels: Record<string, string> = { width: '幅（X寸法）', depth: '奥行（Y寸法）', height: '高さ・厚さ（Z寸法）', pos_x: '中心 X', pos_y: '中心 Y', offset_x: 'X 偏心', offset_y: 'Y 偏心' };
const numericFields = ['width', 'depth', 'height', 'pos_x', 'pos_y', 'offset_x', 'offset_y'] as const;

/** 原読取値は変更せず、採用する入力と人の確認根拠を保存する。 */
export function MemberInputReviewForm({ member, drawings = [] }: Props) {
    const { currentProject, updateMember, confirmMemberInput } = useProjectStore();
    const previous = member.properties?.input_review as Partial<MemberInputReview> | undefined;
    const [values, setValues] = useState(() => Object.fromEntries(numericFields.map(key => [key,
        member[key] == null || (['width', 'depth', 'height'].includes(key) && member[key] === 0)
            ? '' : String(member[key] ?? 0),
    ])) as Record<typeof numericFields[number], string>);
    const [basis, setBasis] = useState<MemberInputReview['basis'] | ''>(previous?.basis ?? '');
    const [reference, setReference] = useState<MemberInputReview['level_reference'] | ''>(previous?.level_reference ?? '');
    const [level, setLevel] = useState(previous?.level_value_m == null ? '' : String(previous.level_value_m));
    const [note, setNote] = useState(previous?.note ?? '');
    const [shapeNote, setShapeNote] = useState(previous?.shape_note ?? '');
    const [dimensionsChecked, setDimensionsChecked] = useState(previous?.dimensions_checked ?? false);
    const [positionChecked, setPositionChecked] = useState(previous?.position_checked ?? false);
    const [drawingId, setDrawingId] = useState(member.source_drawing_id ?? '');
    const [page, setPage] = useState(String(member.source_page ?? 1));
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState('');
    const readOnly = !!member.is_locked || !!member.is_deleted || currentProject?.settings?.status === 'approved';
    const control = 'w-full rounded border border-zinc-600 bg-zinc-950 px-2 py-1.5 text-zinc-100 disabled:opacity-50';

    const submit = async (confirm: boolean) => {
        setMessage('');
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
        const updates: Partial<Member> = {
            ...Object.fromEntries(Object.entries(numbers).filter(([, value]) => value !== undefined)),
            properties: { ...member.properties, input_review: inputReview },
            source_drawing_id: drawingId || null, source_page: drawingId ? Number(page) : null,
            source_bbox: drawingId === member.source_drawing_id && Number(page) === member.source_page ? member.source_bbox : null,
        };
        setBusy(true);
        try {
            const saved = confirm ? await confirmMemberInput(member.id, updates) : await updateMember(member.id, updates);
            setMessage(saved ? (confirm ? '原図との照合を確認済みとして保存しました。積算を実行して数量を更新してください。' : '入力を保存しました。確認済みにはしていません。') : '保存できませんでした。表示された理由を確認し、再試行してください。');
        } finally { setBusy(false); }
    };
    const center = reference && level.trim() !== '' && Number.isFinite(Number(level)) && Number(values.height) > 0
        ? Number(level) + (reference === 'top' ? -1 : reference === 'bottom' ? 1 : 0) * Number(values.height) / 2 : null;

    return <section className="border-t border-zinc-700 p-3 space-y-3 text-xs" aria-label="採用入力と原図確認">
        <h3 className="text-sm font-semibold">採用入力と原図確認</h3>
        <p className="text-zinc-400">AIの読取記録は保持します。未読・不足は原図や追加資料で補い、保存後に照合を明示確認してください。寸法・位置は m 単位です。</p>
        <p className="text-zinc-400">幅・奥行は平面上の X・Y 方向です。梁・壁は平面の長辺と短辺を方向に合わせ、梁のせい・床の厚さは Z 寸法へ入力してください。</p>
        {member.input_status && <div className="rounded border border-amber-800 p-2" role="status">
            {member.input_status.is_confirmed ? '入力確認済み' : '入力確認が必要です。確信度の高さは確認の代わりになりません。'}
            {member.input_status.missing_fields.length > 0 && <p>不足: {member.input_status.missing_fields.map(field => labels[field] ?? field).join('、')}</p>}
            {member.input_status.issues.map((issue, index) => <p key={index}>{issue}</p>)}
        </div>}
        <fieldset disabled={readOnly || busy} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">{numericFields.map(key => <label key={key}>{labels[key]} (m)
                <input aria-label={`${labels[key]} (m)`} type="number" step="0.001" className={control} value={values[key]} placeholder={['width', 'depth', 'height'].includes(key) ? '未入力' : '0'}
                    onChange={event => { setValues({ ...values, [key]: event.target.value }); if (['width', 'depth', 'height'].includes(key)) setDimensionsChecked(false); else setPositionChecked(false); }} />
            </label>)}</div>
            <p className="text-zinc-400">通り芯に紐付く部材の位置は X/Y 偏心で補正します。中心 X/Y は通り芯未設定時の位置です。</p>
            <label className="block">採用寸法の基準
                <select aria-label="採用寸法の基準" className={control} value={basis} onChange={event => { setBasis(event.target.value as typeof basis); setDimensionsChecked(false); }}>
                    <option value="">選択してください</option><option value="design">構造寸法（設計）</option><option value="shop">施工寸法（増打等を含む）</option><option value="custom">個別の根拠で採用</option>
                </select>
            </label>
            <p className="text-zinc-400">案件の表示基準: {currentProject?.quantity_basis === 'shop' ? '施工' : '設計'}。括弧内外のどちらを採ったかも根拠へ記録してください。</p>
            <div className="grid grid-cols-2 gap-2">
                <label>標高の基準<select aria-label="標高の基準" value={reference} className={control} onChange={event => { setReference(event.target.value as typeof reference); setPositionChecked(false); }}>
                    <option value="">選択してください</option><option value="top">天端</option><option value="bottom">下端</option><option value="center">中心</option>
                </select></label>
                <label>階基準からの標高 (m)<input aria-label="階基準からの標高 (m)" type="number" step="0.001" className={control} value={level} placeholder="例: -0.350" onChange={event => { setLevel(event.target.value); setPositionChecked(false); }} /></label>
            </div>
            <p className="text-zinc-400">負の値は階基準より下。{center == null ? '天端・下端と中心を区別して入力してください。' : `階基準からの中心高さ: ${Number(center.toFixed(6))} m（保存時にサーバーで換算）`}</p>
            <label className="block">採用根拠（原図・追加資料の頁、符号、寸法の読み分け）<textarea aria-label="採用根拠" value={note} className={control} rows={3} onChange={event => { setNote(event.target.value); setDimensionsChecked(false); setPositionChecked(false); }} /></label>
            <label className="block">変断面・段差・範囲等の補足<textarea aria-label="形状の補足" value={shapeNote} className={control} rows={2} onChange={event => { setShapeNote(event.target.value); setDimensionsChecked(false); }} /></label>
            <p className="text-zinc-400">補足文だけでは形状や数量は変わりません。変断面・段差は対応する形状入力や部材分割で表し、表せない場合は確認を保留してください。同じ部材の別図面への再掲を重複計上しないでください。</p>
            {drawings.length > 0 && <div className="grid grid-cols-[1fr_5rem] gap-2">
                <label>照合する図面<select aria-label="照合する図面" className={control} value={drawingId} onChange={event => { setDrawingId(event.target.value); setPage('1'); setDimensionsChecked(false); setPositionChecked(false); }}><option value="">未指定</option>{drawings.map(drawing => <option key={drawing.id} value={drawing.id}>{drawing.filename}</option>)}</select></label>
                <label>頁<input aria-label="図面の頁" type="number" min="1" step="1" className={control} value={page} onChange={event => { setPage(event.target.value); setDimensionsChecked(false); setPositionChecked(false); }} /></label>
            </div>}
            <label className="flex items-start gap-2"><input type="checkbox" checked={dimensionsChecked} onChange={event => setDimensionsChecked(event.target.checked)} />寸法・採用基準・対象範囲を原図または追加資料と照合した</label>
            <label className="flex items-start gap-2"><input type="checkbox" checked={positionChecked} onChange={event => setPositionChecked(event.target.checked)} />位置・偏心・天端／下端／中心を照合した</label>
            <div className="flex flex-wrap gap-2"><button type="button" className="rounded bg-zinc-700 px-3 py-2" onClick={() => void submit(false)}>入力を保存</button><button type="button" className="rounded bg-blue-700 px-3 py-2" onClick={() => void submit(true)}>照合して確認済みにする</button></div>
        </fieldset>
        {readOnly && <p>ロック中・承認済み・削除済みの部材は編集できません。</p>}
        {busy && <p role="status">保存中…</p>}
        {message && <p role="status">{message}</p>}
    </section>;
}
