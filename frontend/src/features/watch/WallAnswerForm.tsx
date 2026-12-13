'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { useFaceClasses } from '@/features/face-classes/useFaceClasses';
import type { WatchWallAnswer } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

const MAX_ROWS = 50;
// 部材作成時の標準上限（api/members.py）。設置先で変更可能なので、入力自体はWallAnswerの範囲で受ける。
const DEFAULT_MEMBER_LENGTH_MM = 200_000;
const fields = {
    length: { label: '長さ', min: 100, max: 2_000_000 },
    height: { label: '高さ', min: 50, max: 6_000 },
    thickness: { label: '厚さ', min: 50, max: 1_000 },
};
type Field = keyof typeof fields;
type WallRow = Record<Field, string> & { id: number; floorId: string; name: string; sideClass: string };

/** 画面の寸法を mm に揃える。旧画面の長さだけは、単位を明記すれば m も扱う。
 *  保存先は m の小数4桁。読めない桁、単位、省略された桁区切りを推測しない。 */
export function wallMillimetres(value: string, field: Field): number | null {
    const normalized = value.trim().replace(/[０-９，．ｍＭ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
        .replace(/㎜$/, 'mm').toLowerCase();
    const match = /^(\d+|\d{1,3}(?:,\d{3})+)(?:\.(\d+))?\s*(mm|m)?$/.exec(normalized);
    if (!match) return null;
    const metres = match[3] === 'm';
    if (metres && field !== 'length') return null;
    const decimals = (match[2] ?? '').replace(/0+$/, '');
    const places = metres ? 4 : 1;
    if (decimals.length > places) return null;
    const mm = Number(match[1].replace(/,/g, '') + decimals.padEnd(places, '0')) / 10;
    return mm >= fields[field].min && mm <= fields[field].max ? mm : null;
}

function dimensions(row: WallRow) {
    const length = wallMillimetres(row.length, 'length');
    const height = wallMillimetres(row.height, 'height');
    const thickness = wallMillimetres(row.thickness, 'thickness');
    // 読取確認も面積の式も、平面の長辺を長さとして扱う。入力の意味が逆転する寸法は仮配置しない。
    const reversed = length !== null && thickness !== null && length < thickness;
    // 両面の参考面積を部材ごとに0.01㎡に丸める。0.1mm単位の整数で掛けて端数境界の誤差を避ける。
    const hundredths = reversed || length === null || height === null || thickness === null ? null
        : Math.round(Math.round(length * 10) * Math.round(height * 10) * 2 / 1_000_000);
    return { length, height, thickness, reversed, hundredths };
}

const area = (hundredths: number) => (hundredths / 100).toLocaleString('ja-JP', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const asMetres = (mm: number) => Math.round(mm * 10) / 10_000;
const metres = (mm: number) => asMetres(mm).toLocaleString('ja-JP', { minimumFractionDigits: 3, maximumFractionDigits: 4 });
const input = 'mt-0.5 w-full min-w-0 rounded border border-gray-600 bg-gray-950 px-2 py-1.5 text-gray-50';

export function WallAnswerForm({ floorIds, disabled, onCreate, onDirty }: {
    floorIds: string[]; disabled: boolean; onCreate: (walls: WatchWallAnswer[]) => void;
    onDirty: (dirty: boolean) => void;
}) {
    const projectId = useProjectStore(s => s.currentProject?.id);
    const floors = useProjectStore(s => s.currentProject?.floors) ?? [];
    const faceClasses = useFaceClasses(projectId);
    const formId = useId();
    const firstFloor = floorIds.find(id => floors.some(floor => floor.id === id)) ?? '';
    const nextId = useRef(1);
    const blank = (id: number): WallRow => ({
        id, floorId: firstFloor, name: id ? '立上り' : '腰壁', length: '', height: '', thickness: '', sideClass: '',
    });
    const [rows, setRows] = useState<WallRow[]>(() => [blank(0)]);
    const dirty = rows.length > 1 || rows.some(row => row.id !== 0 || row.name !== '腰壁' || row.floorId !== firstFloor
        || row.length || row.height || row.thickness || row.sideClass);
    useEffect(() => {
        onDirty(dirty);
        return () => onDirty(false);
    }, [dirty, onDirty]);
    const update = (id: number, field: keyof Omit<WallRow, 'id'>, value: string) =>
        setRows(cur => cur.map(row => (row.id === id ? { ...row, [field]: value } : row)));
    const addRow = () => {
        const row = blank(nextId.current++);
        setRows(cur => cur.length >= MAX_ROWS ? cur : [...cur, row]);
    };
    const values = rows.map(dimensions);
    const allValid = rows.every((row, i) => values[i].hundredths !== null && floors.some(floor => floor.id === row.floorId)
        && (!row.sideClass || faceClasses.classes.some(item => item.code === row.sideClass)));
    const total = allValid ? values.reduce((sum, item) => sum + item.hundredths, 0) : null;
    const submit = () => {
        if (disabled || !allValid) return;
        onCreate(rows.map((row, i) => ({
            floor_id: row.floorId, length_m: asMetres(values[i].length),
            height_m: asMetres(values[i].height), thickness_m: asMetres(values[i].thickness),
            ...(row.name.trim() ? { name: row.name.trim() } : {}),
            ...(row.sideClass ? { side_class: row.sideClass } : {}),
        })));
    };
    return (
        <div className="mt-2 rounded border border-gray-600 bg-gray-900 p-2 text-sm" data-testid="watch-walls">
            <p className="font-bold text-gray-100">未登録の腰壁・立上りの寸法を入力</p>
            <p className="mt-1 text-gray-300">複数の断面で切っていても1枚。長さは <strong>mm</strong>（10,000 または 10m）。</p>
            {rows.map((row, index) => {
                const size = values[index];
                const label = `${index + 1} 行目`;
                const orderErrorId = `${formId}-wall-order-${row.id}`;
                return <fieldset key={row.id} className="mt-2 min-w-0 border-t border-gray-700 pt-2" data-testid="watch-wall-row">
                    <legend className="sr-only">壁の寸法　{label}</legend>
                    <div className="grid grid-cols-3 gap-2">
                        <label className="min-w-0">階
                            <select value={row.floorId} disabled={disabled} aria-label={`${label}の階`}
                                onChange={event => update(row.id, 'floorId', event.target.value)} className={input}>
                                <option value="">階を選ぶ</option>
                                {floors.map(floor => <option key={floor.id} value={floor.id}>{floor.name}</option>)}
                            </select>
                        </label>
                        <label className="min-w-0">名前
                            <input type="text" value={row.name} maxLength={40} disabled={disabled} aria-label={`${label}の名前`}
                                onChange={event => update(row.id, 'name', event.target.value)} className={input} />
                        </label>
                        <label className="min-w-0">側面の区分
                            <select value={row.sideClass} disabled={disabled} aria-label={`${label}の側面の区分`}
                                onChange={event => update(row.id, 'sideClass', event.target.value)} className={input}>
                                <option value="">指定なし（普通型枠）</option>
                                {faceClasses.classes.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
                            </select>
                        </label>
                        {(Object.keys(fields) as Field[]).map(field => {
                            const spec = fields[field];
                            const invalid = row[field] !== '' && size[field] === null;
                            const wrongOrder = size.reversed && field !== 'height';
                            return <label key={field} className="min-w-0">
                                {spec.label} mm
                                <input type="text" inputMode="decimal" maxLength={32} value={row[field]} disabled={disabled}
                                    aria-label={`${label}の${spec.label}（mm）`} aria-invalid={invalid || wrongOrder}
                                    aria-describedby={wrongOrder ? orderErrorId : undefined}
                                    onChange={e => update(row.id, field, e.target.value)}
                                    className={`${input} text-right text-base tabular-nums aria-invalid:border-amber-400`} />
                                {invalid && <span className="mt-0.5 block text-amber-200">
                                    {spec.min}〜{spec.max.toLocaleString('ja-JP')}mm（0.1mm単位）
                                    {field === 'length' && '。mで入力する場合は末尾にmを付けます。'}
                                </span>}
                            </label>;
                        })}
                    </div>
                    {size.reversed && <p id={orderErrorId} role="alert" className="mt-1 text-amber-200">
                        {label}の長さが厚さより短くなっています。長さと厚さの入力欄と単位を確認してください。
                    </p>}
                    {size.length > DEFAULT_MEMBER_LENGTH_MM && <p role="status" className="mt-1 text-amber-200">
                        {label}の長さは部材の標準上限（200m）を超えています。入力単位と保存先の上限設定を確認してください。
                    </p>}
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                        <p aria-live="polite" className="tabular-nums text-sky-200">
                            {size.hundredths !== null ? <>両面の参考面積 <strong>{area(size.hundredths)}㎡</strong>（{metres(size.length)}m × {metres(size.height)}m × 2面）</>
                                : '両面の参考面積　寸法の入力待ち'}
                        </p>
                        {rows.length > 1 && <button type="button" disabled={disabled} aria-label={`${label}を消す`}
                            onClick={() => setRows(cur => cur.filter(other => other.id !== row.id))}
                            className="px-1 text-gray-300 underline disabled:opacity-50">行を消す</button>}
                    </div>
                </fieldset>;
            })}
            <p className="mt-1 text-gray-300">参考面積は側面2面のみ。小口の加算や接続部の控除を含む採用面積は再計算後に確認します。</p>
            {faceClasses.status === 'failed' && <p role="alert" className="mt-1 text-amber-200">側面の区分を取得できませんでした。
                <button type="button" disabled={disabled} onClick={faceClasses.reload} className="underline">区分を読み直す</button>
            </p>}
            <div className="mt-2 flex flex-wrap items-center gap-2">
                <button type="button" disabled={disabled || rows.length >= MAX_ROWS} onClick={addRow}
                    className="rounded border border-gray-600 px-2 py-1.5 text-gray-100 hover:bg-gray-800 disabled:opacity-50">
                    行を足す
                </button>
                <button type="button" disabled={disabled || !allValid} onClick={submit} data-testid="watch-walls-create"
                    className="min-h-11 flex-1 rounded bg-sky-700 px-3 py-2 font-bold text-white hover:bg-sky-600 disabled:cursor-not-allowed disabled:bg-gray-700">
                    {rows.length}枚を仮配置する（{allValid ? `参考 ${area(total)}㎡` : '入力待ち'}）
                </button>
            </div>
            {!allValid && <p className="mt-2 text-amber-200" data-testid="watch-walls-hint">各行の階・長さ・高さ・厚さと側面の区分を確認してください。</p>}
            <p className="mt-2 text-gray-300">下端は階の床に合わせ、ほかの部材に接しない所へ仮に置きます。読取確認で位置と寸法を確かめてください。</p>
        </div>
    );
}
