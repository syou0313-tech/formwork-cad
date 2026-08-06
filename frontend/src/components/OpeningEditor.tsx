'use client';

import React, { useState, useEffect } from 'react';
import { useProjectStore, Opening } from '@/store/useProjectStore';
import { openingsApi } from '@/services/api';
import { toast } from 'sonner';

interface OpeningEditorProps {
    memberId: string;
    /** 部材種別。控除の効き方が型で違うため、それを画面に書くために受け取る */
    memberType?: string;
}

// 控除の効き方（公共建築数量積算基準）。0.5m²以下は控除しない点も含めて明示する。
// 「入力したのにいくら減るのか分からない」を無くすための説明で、計算はバックエンド側が正典
const DEDUCTION_HINTS: Record<string, string> = {
    WAL: '0.5m²を超える開口を両面（×2）控除します',
    SLB: '0.5m²を超える開口を底面（×1）控除します',
};

const OPENING_TYPES = [
    { value: 'WINDOW', label: '窓' },
    { value: 'DOOR', label: 'ドア' },
    { value: 'OTHER', label: 'その他' },
];

export function OpeningEditor({ memberId, memberType }: OpeningEditorProps) {
    const { currentProject, fetchProject } = useProjectStore();
    const [openings, setOpenings] = useState<Opening[]>([]);
    // バックエンドが返す「この部材型では数量に反映されない」注意書き。
    // 画面に出さないと、登録できたこと＝数量に効いたこと、と誤解される。
    // reflected=false のとき type_notice は開口0件でも返る（登録前に気づける）
    const [typeNotice, setTypeNotice] = useState<string | null>(null);
    const [reflected, setReflected] = useState(true);
    const [isLoading, setIsLoading] = useState(false);
    const [isAdding, setIsAdding] = useState(false);
    const [newType, setNewType] = useState('WINDOW');
    const [newName, setNewName] = useState('');
    // S9: 形状（矩形/円形φ）と個数。円形は直径だけを入力しサーバが π/4·d² を計算する。
    // 個数>1 は一括投入API（「マンホールφ600×12」を1操作にする）
    const [newShape, setNewShape] = useState<'rect' | 'circle'>('rect');
    const [newDiameter, setNewDiameter] = useState('0.6');
    const [newCount, setNewCount] = useState('1');
    const [newWidth, setNewWidth] = useState('1.0');
    const [newHeight, setNewHeight] = useState('1.0');
    const [newOffsetX, setNewOffsetX] = useState('0');
    const [newOffsetZ, setNewOffsetZ] = useState('0');

    // Fetch openings when memberId changes
    useEffect(() => {
        let cancelled = false;
        const fetchOpenings = async () => {
            setIsLoading(true);
            try {
                const data = await openingsApi.list(memberId);
                if (!cancelled) {
                    setOpenings(data.openings || []);
                    setTypeNotice(data.type_notice ?? data.warning ?? null);
                    setReflected(data.is_quantity_reflected !== false);
                }
            } catch {
                if (!cancelled) {
                    setOpenings([]);
                    setTypeNotice(null);
                    setReflected(true);
                }
            } finally {
                if (!cancelled) {
                    setIsLoading(false);
                }
            }
        };
        fetchOpenings();
        return () => { cancelled = true; };
    }, [memberId]);

    const handleAdd = async () => {
        if (!currentProject) return;

        const payload = {
            type: newType,
            name: newName.trim() || undefined,
            shape: newShape,
            ...(newShape === 'circle'
                ? { diameter: parseFloat(newDiameter) || 0 }
                : {
                    width: parseFloat(newWidth) || 1.0,
                    height: parseFloat(newHeight) || 1.0,
                }),
            offset_x: parseFloat(newOffsetX) || 0,
            offset_z: parseFloat(newOffsetZ) || 0,
        };
        if (newShape === 'circle' && !(parseFloat(newDiameter) > 0)) {
            toast.error('円形開口には直径（m）を正の値で入力してください');
            return;
        }
        const count = Math.max(1, parseInt(newCount) || 1);

        try {
            let warning: string | null | undefined;
            if (count > 1) {
                // 同一仕様のN個はサーバ側で展開（12回の操作を1回にする）
                const res = await openingsApi.bulkCreate(currentProject.id,
                    [{ ...payload, member_id: memberId, count }]);
                warning = res.warnings?.[0];
                toast.success(res.message);
            } else {
                const created = await openingsApi.create(memberId, payload);
                warning = created?.warning;
                if (!warning) toast.success('開口部を追加しました');
            }
            // Refresh openings list
            const data = await openingsApi.list(memberId);
            setOpenings(data.openings || []);
            setTypeNotice(data.type_notice ?? data.warning ?? warning ?? null);
            setReflected(data.is_quantity_reflected !== false);
            // Refresh project to update calculations
            await fetchProject(currentProject.id);
            setIsAdding(false);
            resetForm();
            // 数量に反映されない部材型なら成功トーストで終わらせない
            // （「追加しました」だけだと数量に効いたと読める）
            if (warning) {
                toast.warning(warning);
            }
        } catch (e) {
            const err = e as { response?: { data?: { error?: { message?: string } } } };
            toast.error(err.response?.data?.error?.message || '開口部の追加に失敗しました');
        }
    };

    const handleDelete = async (openingId: string) => {
        if (!currentProject) return;

        try {
            await openingsApi.delete(openingId);
            setOpenings(prev => prev.filter(o => o.id !== openingId));
            await fetchProject(currentProject.id);
            toast.success('開口部を削除しました');
        } catch {
            toast.error('開口部の削除に失敗しました');
        }
    };

    const resetForm = () => {
        setNewType('WINDOW');
        setNewName('');
        setNewShape('rect');
        setNewDiameter('0.6');
        setNewCount('1');
        setNewWidth('1.0');
        setNewHeight('1.0');
        setNewOffsetX('0');
        setNewOffsetZ('0');
    };

    if (isLoading) {
        return (
            <div className="px-4 py-2">
                <p className="text-xs text-gray-500">開口を読み込み中…</p>
            </div>
        );
    }

    return (
        <div className="border-t border-border">
            <div className="px-4 py-2 flex items-center justify-between">
                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider flex items-center gap-1.5">
                    開口部 ({openings.length})
                    {/* 反映されない型は見出しの時点で分かるようにする。
                        一覧を下まで読まないと気づけない、を作らない */}
                    {!reflected && (
                        <span className="normal-case tracking-normal text-[10px] font-bold px-1.5 py-0.5 rounded bg-yellow-900/50 text-yellow-300 border border-yellow-700/50">
                            数量に反映なし
                        </span>
                    )}
                </h4>
                <button
                    className="text-xs text-blue-400 hover:text-blue-300"
                    onClick={() => setIsAdding(!isAdding)}
                >
                    {isAdding ? 'キャンセル' : '+ 追加'}
                </button>
            </div>

            {/* 控除の効き方を明示する。壁は両面・スラブは底面1面と扱いが違う */}
            {reflected && memberType && DEDUCTION_HINTS[memberType] && (
                <p className="px-4 pb-1 text-[10px] text-gray-500">
                    {DEDUCTION_HINTS[memberType]}
                </p>
            )}

            {/* 反映されない部材型の説明。
                開口が既にある＝数量が実際にその分多いままなので強く（黄色バナー）、
                0件なら「登録しても効かない」の事前注意なので弱く（灰色）出す。
                どちらの場合も必ず画面に出す＝この文言に到達できない経路を作らない */}
            {!reflected && typeNotice && (
                openings.length > 0 ? (
                    <p className="mx-4 mb-2 px-2 py-1 rounded text-[11px] bg-yellow-900/40 text-yellow-300 border border-yellow-700/50">
                        ⚠️ {typeNotice}（この部材の型枠面積は開口{openings.length}件分だけ多いままです）
                    </p>
                ) : (
                    <p className="px-4 pb-2 text-[10px] text-gray-500 leading-relaxed">
                        {typeNotice}
                    </p>
                )
            )}

            {isAdding && (
                <div className="mx-4 mb-2 p-2 bg-secondary/50 rounded border border-border">
                    <div className="grid grid-cols-2 gap-1 mb-1">
                        <div>
                            <label className="text-[10px] text-gray-500">種別</label>
                            <select
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                value={newType}
                                onChange={e => setNewType(e.target.value)}
                            >
                                {OPENING_TYPES.map(t => (
                                    <option key={t.value} value={t.value}>{t.label}</option>
                                ))}
                            </select>
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">符号</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                placeholder="W1, D1..."
                                value={newName}
                                onChange={e => setNewName(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">形状</label>
                            <select
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                value={newShape}
                                onChange={e => setNewShape(e.target.value as 'rect' | 'circle')}
                                title="円形（マンホール等）は直径だけを入力します"
                            >
                                <option value="rect">矩形</option>
                                <option value="circle">円形（φ）</option>
                            </select>
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500"
                                title="同じ仕様をまとめて入れる（例: マンホールφ600×12）">個数</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                min="1"
                                step="1"
                                value={newCount}
                                onChange={e => setNewCount(e.target.value)}
                            />
                        </div>
                        {newShape === 'circle' ? (
                            <div>
                                <label className="text-[10px] text-gray-500">直径φ (m)</label>
                                <input
                                    className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                    type="number"
                                    step="0.01"
                                    value={newDiameter}
                                    onChange={e => setNewDiameter(e.target.value)}
                                />
                            </div>
                        ) : (
                            <>
                                <div>
                                    <label className="text-[10px] text-gray-500">幅 (m)</label>
                                    <input
                                        className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                        type="number"
                                        step="0.01"
                                        value={newWidth}
                                        onChange={e => setNewWidth(e.target.value)}
                                    />
                                </div>
                                <div>
                                    <label className="text-[10px] text-gray-500">高さ (m)</label>
                                    <input
                                        className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                        type="number"
                                        step="0.01"
                                        value={newHeight}
                                        onChange={e => setNewHeight(e.target.value)}
                                    />
                                </div>
                            </>
                        )}
                        <div>
                            <label className="text-[10px] text-gray-500">位置X (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newOffsetX}
                                onChange={e => setNewOffsetX(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">位置Z (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newOffsetZ}
                                onChange={e => setNewOffsetZ(e.target.value)}
                            />
                        </div>
                    </div>
                    <button
                        className="w-full text-xs bg-blue-600 hover:bg-blue-500 text-white rounded py-1 mt-1"
                        onClick={handleAdd}
                    >
                        {reflected ? '開口を追加' : '開口を追加（数量には反映されません）'}
                    </button>
                </div>
            )}

            <div className="px-4 pb-2 space-y-1">
                {openings.map(opening => {
                    const area = opening.area ?? (opening.width * opening.height);
                    // 控除されたかは「0.5m² 超」だけでは決まらない。
                    // 反映対象外の部材型では面積がいくら大きくても1m²も引かれていない。
                    // ここで (deduct) と出すと行単位で嘘をつくことになる
                    const isDeducted = reflected && (opening.is_deducted ?? area > 0.5);
                    const typeLabel = OPENING_TYPES.find(t => t.value === opening.type)?.label || opening.type;

                    return (
                        <div
                            key={opening.id}
                            className="flex items-center justify-between py-1 px-2 rounded text-xs bg-secondary/30 group"
                        >
                            <div className="flex items-center gap-2">
                                <span className={`inline-block w-2 h-2 rounded-full ${!reflected ? 'bg-yellow-400' : isDeducted ? 'bg-red-400' : 'bg-green-400'}`} />
                                <span className="text-gray-300 font-mono">
                                    {opening.name || typeLabel}
                                </span>
                                <span className="text-gray-500">
                                    {opening.shape === 'circle'
                                        ? `φ${opening.diameter ?? opening.width}m`
                                        : `${opening.width}×${opening.height}m`}
                                </span>
                                <span className={`text-[10px] ${!reflected ? 'text-yellow-400' : isDeducted ? 'text-red-400' : 'text-green-400'}`}>
                                    {area.toFixed(2)}m²{' '}
                                    {!reflected ? '（反映なし）' : isDeducted ? '（控除）' : '（0.5m²以下・控除なし）'}
                                </span>
                            </div>
                            <button
                                className="text-gray-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={() => handleDelete(opening.id)}
                                title="削除"
                            >
                                x
                            </button>
                        </div>
                    );
                })}

                {openings.length === 0 && !isAdding && (
                    <p className="text-xs text-gray-500">開口はありません</p>
                )}
            </div>
        </div>
    );
}
