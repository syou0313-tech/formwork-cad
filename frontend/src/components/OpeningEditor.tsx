'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect, useRef, useId } from 'react';
import { useProjectStore, Opening } from '@/store/useProjectStore';
import { openingsApi, apiErrorMessage, type OpeningListResponse, type OpeningPayload } from '@/services/api';
import { toast } from 'sonner';

interface OpeningEditorProps { memberId: string; memberType?: string; }
const OPENING_TYPES = [{ value: 'WINDOW', label: '窓' }, { value: 'DOOR', label: 'ドア' }, { value: 'OTHER', label: 'その他' }];
const emptyForm = () => ({
    type: 'WINDOW', name: '', shape: 'rect' as 'rect' | 'circle', diameter: '0.6',
    count: '1', width: '1.0', height: '1.0', offset_x: '0', offset_z: '0',
});
type OpeningForm = ReturnType<typeof emptyForm>;

function requiredNumber(value: string, label: string, positive = false): number {
    const number = Number(value);
    if (!value.trim() || !Number.isFinite(number) || (positive && number <= 0)) {
        throw new Error(`${label}は${positive ? '0より大きい' : '有限の'}数値で入力してください`);
    }
    return number;
}

export function OpeningEditor({ memberId, memberType }: OpeningEditorProps) {
    const { currentProject, fetchProject } = useProjectStore();
    const [openings, setOpenings] = useState<Opening[]>([]);
    const [typeNotice, setTypeNotice] = useState<string | null>(null);
    const [reflected, setReflected] = useState(true);
    const [threshold, setThreshold] = useState<number | null>(null);
    const [isLoading, setIsLoading] = useState(true);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [reload, setReload] = useState(0);
    const [isFormOpen, setIsFormOpen] = useState(false);
    const [editingId, setEditingId] = useState<string | null>(null);
    const [form, setForm] = useState<OpeningForm>(emptyForm);
    const [busy, setBusy] = useState(false);
    const busyRef = useRef(false);
    const activeMember = useRef(memberId);
    activeMember.current = memberId;
    const formId = useId();

    const applyList = (data: OpeningListResponse) => {
        setOpenings(data.openings);
        setTypeNotice(data.type_notice ?? data.warning ?? null);
        setReflected(data.is_quantity_reflected !== false);
        setThreshold(Number.isFinite(data.small_opening_threshold_m2) ? data.small_opening_threshold_m2 : null);
        setLoadError(null);
    };

    useEffect(() => {
        let cancelled = false;
        setIsLoading(true);
        setLoadError(null);
        setEditingId(null);
        setIsFormOpen(false);
        setForm(emptyForm());
        openingsApi.list(memberId).then(data => {
            if (!cancelled) applyList(data);
        }).catch(error => {
            if (!cancelled) setLoadError(apiErrorMessage(error, '開口一覧を取得できませんでした'));
        }).finally(() => {
            if (!cancelled) setIsLoading(false);
        });
        return () => { cancelled = true; };
    }, [memberId, reload]);

    const closeForm = () => { setIsFormOpen(false); setEditingId(null); setForm(emptyForm()); };
    const editOpening = (opening: Opening) => {
        if (busyRef.current) return;
        setEditingId(opening.id);
        setForm({
            type: opening.type, name: opening.name ?? '', shape: opening.shape ?? 'rect',
            diameter: String(opening.diameter ?? opening.width), count: '1',
            width: String(opening.width), height: String(opening.height),
            offset_x: String(opening.offset_x), offset_z: String(opening.offset_z),
        });
        setIsFormOpen(true);
    };

    const refreshAfterChange = async (id: string, projectId: string) => {
        // 削除・位置変更後は、残った開口の重複警告も再評価された一覧を読む。
        const [listResult, projectResult] = await Promise.allSettled([openingsApi.list(id), fetchProject(projectId)]);
        if (activeMember.current !== id) return;
        if (listResult.status === 'fulfilled') applyList(listResult.value);
        else setLoadError('変更は保存しましたが、開口一覧を再取得できませんでした。再読み込みしてください');
        if (projectResult.status === 'rejected') toast.warning('変更は保存しましたが、案件情報の更新に失敗しました');
    };

    const handleSave = async () => {
        if (!currentProject || busyRef.current) return;
        let payload: OpeningPayload;
        let count: number;
        try {
            count = editingId ? 1 : requiredNumber(form.count, '個数', true);
            if (!Number.isInteger(count) || count > 200) throw new Error('個数は1〜200の整数で入力してください');
            payload = {
                type: form.type, name: form.name.trim() || undefined, shape: form.shape,
                ...(form.shape === 'circle'
                    ? { diameter: requiredNumber(form.diameter, '直径', true) }
                    : { width: requiredNumber(form.width, '幅', true), height: requiredNumber(form.height, '高さ', true) }),
                offset_x: requiredNumber(form.offset_x, '位置X'), offset_z: requiredNumber(form.offset_z, '位置Z'),
            };
        } catch (error) { toast.error((error as Error).message); return; }
        const id = memberId;
        const projectId = currentProject.id;
        busyRef.current = true;
        setBusy(true);
        try {
            let warning: string | null | undefined;
            if (editingId) {
                const updated = await openingsApi.update(editingId, payload);
                warning = updated?.warning;
            } else if (count > 1) {
                const result = await openingsApi.bulkCreate(projectId, [{ ...payload, member_id: id, count }]);
                warning = result.warnings?.[0];
            } else {
                const created = await openingsApi.create(id, payload);
                warning = created?.warning;
            }
            toast.success(editingId ? '開口部を更新しました' : '開口部を追加しました');
            if (activeMember.current === id) closeForm();
            if (warning) toast.warning(warning);
            await refreshAfterChange(id, projectId);
        } catch (error) { notifyApiError(error, { fallback: '開口部の保存に失敗しました' }); }
        finally { busyRef.current = false; setBusy(false); }
    };

    const handleDelete = async (openingId: string) => {
        if (!currentProject || busyRef.current) return;
        const id = memberId;
        busyRef.current = true;
        setBusy(true);
        try {
            await openingsApi.delete(openingId);
            if (activeMember.current === id && editingId === openingId) closeForm();
            await refreshAfterChange(id, currentProject.id);
            toast.success('開口部を削除しました');
        } catch (error) { notifyApiError(error, { fallback: '開口部の削除に失敗しました' }); }
        finally { busyRef.current = false; setBusy(false); }
    };

    const inputClass = 'w-full min-w-0 bg-secondary border border-border rounded px-1 py-0.5 text-xs';
    const numberField = (key: keyof OpeningForm, label: string, integer = false) => (
        <div className="min-w-0">
            <label htmlFor={`${formId}-${key}`} className="text-[10px] text-gray-500">{label}</label>
            <input id={`${formId}-${key}`} className={inputClass} type="number" step={integer ? '1' : 'any'}
                min={integer ? '1' : undefined} max={integer ? '200' : undefined}
                value={form[key]} onChange={event => setForm(previous => ({ ...previous, [key]: event.target.value }))} />
        </div>
    );

    if (isLoading) return <p className="px-4 py-2 text-xs text-gray-500" role="status">開口を読み込み中…</p>;
    return (
        <div className="min-w-0 border-t border-border">
            <div className="px-4 py-2 flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-gray-400 flex flex-wrap items-center gap-1.5">
                    {loadError ? '開口部（取得失敗）' : `開口部 (${openings.length})`}
                    {!loadError && !reflected && <span className="text-yellow-300">数量に反映なし</span>}
                </h4>
                <button className="text-xs text-blue-400 disabled:opacity-50" disabled={busy || !!loadError}
                    onClick={() => { if (isFormOpen) closeForm(); else { closeForm(); setIsFormOpen(true); } }}>
                    {isFormOpen ? 'キャンセル' : '+ 追加'}
                </button>
            </div>
            {loadError ? (
                <div className="px-4 pb-2 text-xs text-red-300" role="alert">
                    <p>{loadError}</p><button className="mt-1 underline" disabled={busy} onClick={() => setReload(value => value + 1)}>再読み込み</button>
                </div>
            ) : <>
                {reflected && (memberType === 'WAL' || memberType === 'SLB') && (
                    <p className="px-4 pb-1 text-[11px] text-gray-400 break-words">
                        {threshold === null ? '案件の控除閾値を確認できません' :
                            `案件の控除閾値: ${threshold}m²。これを超える開口を${memberType === 'WAL' ? '両面（×2）' : '底面（×1）'}控除します`}
                    </p>
                )}
                {!reflected && typeNotice && <p className={`mx-4 mb-2 text-[11px] break-words ${openings.length ? 'text-yellow-300' : 'text-gray-400'}`}>{typeNotice}</p>}
                {memberType === 'WAL' && (isFormOpen || openings.some(opening => opening.placement_warning)) && (
                    <p className="mx-4 mb-2 text-[11px] text-yellow-300 break-words">
                        複数個の一括追加は同じ位置に登録されます。壁の開口は「編集」で1件ずつ実際の位置へ修正し、配置の警告を解消してください。
                    </p>
                )}
                {isFormOpen && (
                    <fieldset disabled={busy} className="mx-4 mb-2 min-w-0 p-2 bg-secondary/50 rounded border border-border">
                        <legend className="text-xs">{editingId ? '開口を編集' : '開口を追加'}</legend>
                        <div className="grid grid-cols-2 gap-2 mb-1">
                            <div className="min-w-0">
                                <label htmlFor={`${formId}-type`} className="text-[10px] text-gray-500">種別</label>
                                <select id={`${formId}-type`} className={inputClass} value={form.type} onChange={event => setForm(previous => ({ ...previous, type: event.target.value }))}>
                                    {!OPENING_TYPES.some(type => type.value === form.type) && <option value={form.type}>{form.type}</option>}
                                    {OPENING_TYPES.map(type => <option key={type.value} value={type.value}>{type.label}</option>)}
                                </select>
                            </div>
                            <div className="min-w-0">
                                <label htmlFor={`${formId}-name`} className="text-[10px] text-gray-500">符号</label>
                                <input id={`${formId}-name`} className={inputClass} value={form.name} onChange={event => setForm(previous => ({ ...previous, name: event.target.value }))} />
                            </div>
                            <div className="min-w-0">
                                <label htmlFor={`${formId}-shape`} className="text-[10px] text-gray-500">形状</label>
                                <select id={`${formId}-shape`} className={inputClass} value={form.shape} onChange={event => setForm(previous => ({ ...previous, shape: event.target.value as 'rect' | 'circle' }))}>
                                    <option value="rect">矩形</option><option value="circle">円形（φ）</option>
                                </select>
                            </div>
                            {!editingId && numberField('count', '個数', true)}
                            {form.shape === 'circle' ? numberField('diameter', '直径φ (m)') : <>{numberField('width', '幅 (m)')}{numberField('height', '高さ (m)')}</>}
                            {numberField('offset_x', '位置X (m)')}{numberField('offset_z', '位置Z (m)')}
                        </div>
                        <button className="w-full text-xs bg-blue-600 text-white rounded py-1 mt-1 disabled:opacity-50" onClick={handleSave}>
                            {busy ? '保存中…' : editingId ? '変更を保存' : reflected ? '開口を追加' : '開口を追加（数量には反映されません）'}
                        </button>
                    </fieldset>
                )}
                <div className="px-4 pb-2 space-y-2">
                    {openings.map(opening => {
                        const area = opening.area ?? opening.width * opening.height;
                        const isDeducted = reflected && opening.is_deducted === true;
                        const typeLabel = OPENING_TYPES.find(type => type.value === opening.type)?.label || opening.type;
                        return (
                            <div key={opening.id} className="min-w-0 py-1 px-2 rounded text-xs bg-secondary/30">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="min-w-0 flex flex-wrap items-center gap-x-2 gap-y-1 break-words">
                                        <span className="text-gray-300 break-all">{opening.name || typeLabel}</span>
                                        <span className="text-gray-400">{opening.shape === 'circle' ? `φ${opening.diameter ?? opening.width}m` : `${opening.width}×${opening.height}m`}</span>
                                        <span className={!reflected ? 'text-yellow-400' : isDeducted ? 'text-red-400' : 'text-green-400'}>
                                            {area.toFixed(2)}m² {!reflected ? '（反映なし）' : opening.is_deducted == null ? '（控除判定未取得）' : isDeducted ? '（控除）' : '（控除なし）'}
                                        </span>
                                        <span className="text-gray-400">位置 X: {opening.offset_x}m / Z: {opening.offset_z}m</span>
                                    </div>
                                    <div className="flex gap-3 shrink-0">
                                        <button className="text-blue-400 disabled:opacity-50" disabled={busy} onClick={() => editOpening(opening)} aria-label={`${opening.name || typeLabel}を編集`}>編集</button>
                                        <button className="text-red-400 disabled:opacity-50" disabled={busy} onClick={() => handleDelete(opening.id)} aria-label={`${opening.name || typeLabel}を削除`}>削除</button>
                                    </div>
                                </div>
                                {opening.placement_warning && <p role="alert" className="mt-1 text-yellow-300 break-words">{opening.placement_warning}</p>}
                            </div>
                        );
                    })}
                    {openings.length === 0 && !isFormOpen && <p className="text-xs text-gray-500">開口はありません</p>}
                </div>
            </>}
        </div>
    );
}
