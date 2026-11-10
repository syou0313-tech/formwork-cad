'use client';

/**
 * 別途計上（2026-08-12 G-2）
 *
 * なぜ必要か:
 *   日本型枠工事業協会の標準見積内訳書は、㎡建ての本体が 9 行なのに対し
 *   別途計上（補正割増・雑型枠・型枠関連雑）が約 58 行ある。
 *   製品が持っていたのは補助項目 5 種・特殊型枠 7 種・打込み金物手間だけで、
 *   アンカーボルト・スリーブ・インサート・複雑形状の割増などを書く場所が無く、
 *   内訳書を別 Excel へ転記して作り直すことになっていた。
 *   その瞬間に「拾い漏れゼロ・根拠が追える」という本製品の売りが切れる。
 *
 * なぜ品目を固定しないか:
 *   固定品目を増やしても「この現場だけの項目」は必ず残る。行を人が足せる器にする。
 *
 * 単価の入れ方が2通りある理由:
 *   自由行は利用者がその場で名前を付けるため、単価マスタ（固定カタログ）に
 *   必ず存在しない。行に直接入れられないと器として成立しない。
 *   ここへ入れた値が単価マスタより優先される（人の手入力が自動値に勝つ）。
 *
 * 労務比率を行に持たせる理由:
 *   金額が出るのに労務比率が無い行が1つでもあると、労務費合計が欠けるため
 *   法定福利費が計上されない（内訳書側の既存の作法）。
 *   自由行を足したせいで法定福利費が黙って消えるのを避けるには、
 *   ここで比率も入れられる必要がある。空欄のままなら内訳書が理由を明示する。
 */

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect, useCallback } from 'react';
import { useProjectStore, Project } from '@/store/useProjectStore';
import { projectsApi } from '@/services/api';

interface AdditionalItem {
    name: string;
    spec?: string;
    quantity: number;
    unit: string;
    unit_price?: number | null;
    labor_ratio?: number | null;
    remark?: string;
}

// よく使う単位。協会内訳書は m / ヶ所 / 本 / 箇所 / 式 / kg が混在する
const UNIT_OPTIONS = ['式', 'm', 'm²', 'ヶ所', '本', '枚', 'kg', '人日'];

const emptyItem = (): AdditionalItem => ({
    name: '', spec: '', quantity: 0, unit: '式',
    unit_price: null, labor_ratio: null, remark: '',
});

interface Props {
    /** 保存後に内訳書を取り直す。入れた行がその場で内訳書に出ないと、
     *  効いたのか分からず二重入力を招く */
    onSaved?: () => void;
}

export const AdditionalItemsSection: React.FC<Props> = ({ onSaved }) => {
    const { currentProject, setProject, refreshProjectStatus } = useProjectStore();
    const [items, setItems] = useState<AdditionalItem[]>([]);
    const [saving, setSaving] = useState(false);

    // 案件が変わった時だけ読み直す。
    // ⚠ settings を依存に入れてはいけない（2026-08-12 実装レビューで発見）:
    //   保存すると settings が更新され、この effect が発火して
    //   **名称がまだ空の行（＝保存対象外なので settings に無い）が画面から消える**。
    //   2行目を書き足している最中に1行目を直すと、書きかけの2行目が丸ごと飛ぶ。
    //   この画面の additional_items を書くのはこの部品だけなので、
    //   案件が変わった時に読み直せば十分。
    const projectId = currentProject?.id;
    // settings を依存から意図的に外している（上の理由）。
    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(() => {
        const saved = (currentProject?.settings
            ?.additional_items as AdditionalItem[] | undefined) || [];
        setItems(saved);
    }, [projectId]);

    const persist = useCallback(async (next: AdditionalItem[]) => {
        if (!currentProject) return;
        // 名称が空の行は保存しない（内訳書に誰も読めない行が並ぶ）。
        // ただし画面からは消さない＝入力途中の行が勝手に消えると打ち直しになる
        const cleaned = next.filter(i => i.name.trim() !== '');
        const newSettings = {
            ...(currentProject.settings || {}),
            additional_items: cleaned,
        };
        setSaving(true);
        try {
            await projectsApi.update(currentProject.id, { settings: newSettings });
            setProject({ ...currentProject, settings: newSettings } as Project);
            // 案件の状態（要再計算の印と settings）をサーバーから読み直す。印を立てるかはサーバーが決める
            void refreshProjectStatus();
            onSaved?.();
        } catch (e) {
            notifyApiError(e, { fallback: '別途計上の保存に失敗しました' });
        } finally {
            setSaving(false);
        }
    }, [currentProject, setProject, refreshProjectStatus, onSaved]);

    const update = (index: number, patch: Partial<AdditionalItem>) => {
        const next = items.map((it, i) => (i === index ? { ...it, ...patch } : it));
        setItems(next);
        persist(next);
    };

    const addRow = () => {
        // 保存はしない（名称が空なので保存対象外）。入力し終えた時点で保存される
        setItems([...items, emptyItem()]);
    };

    const removeRow = (index: number) => {
        const next = items.filter((_, i) => i !== index);
        setItems(next);
        persist(next);
    };

    if (!currentProject) return null;

    return (
        <div className="p-4 border-b border-border">
            <div className="flex items-center justify-between mb-1">
                <h4 className="text-xs text-gray-400 uppercase tracking-wider">
                    別途計上
                </h4>
                <button
                    onClick={addRow}
                    className="text-xs px-2 py-1 bg-zinc-800 hover:bg-zinc-700 border border-zinc-600 rounded text-gray-200"
                >
                    ＋ 行を足す
                </button>
            </div>
            <p className="text-[11px] text-gray-500 mb-3 leading-snug">
                ㎡建てに入らない項目（アンカーボルト・スリーブ・インサート・
                複雑形状の割増など）をここへ足すと、内訳書にそのまま出ます。
            </p>

            {items.length === 0 ? (
                <p className="text-xs text-gray-500">
                    まだありません。「＋ 行を足す」で追加してください。
                </p>
            ) : (
                <div className="space-y-3">
                    {items.map((item, i) => (
                        <div key={i} className="p-2 bg-zinc-900/60 border border-zinc-700 rounded space-y-1.5">
                            <div className="flex items-center gap-2">
                                <input
                                    type="text"
                                    value={item.name}
                                    placeholder="項目名（例: アンカーボルト取付）"
                                    onChange={(e) => update(i, { name: e.target.value })}
                                    className="flex-1 px-2 py-1 text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                                />
                                <button
                                    onClick={() => removeRow(i)}
                                    title="この行を消す"
                                    className="px-2 py-1 text-xs text-gray-400 hover:text-red-400"
                                >
                                    ✕
                                </button>
                            </div>
                            <input
                                type="text"
                                value={item.spec || ''}
                                placeholder="仕様・摘要（例: M16）"
                                onChange={(e) => update(i, { spec: e.target.value })}
                                className="w-full px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                            />
                            <div className="flex items-center gap-2">
                                <input
                                    type="number"
                                    min="0"
                                    step="any"
                                    value={item.quantity}
                                    placeholder="数量"
                                    onChange={(e) => update(i, { quantity: parseFloat(e.target.value) || 0 })}
                                    className="w-20 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                                />
                                <select
                                    value={item.unit}
                                    onChange={(e) => update(i, { unit: e.target.value })}
                                    className="px-1 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                                >
                                    {UNIT_OPTIONS.map(u => <option key={u} value={u}>{u}</option>)}
                                </select>
                                <span className="text-xs text-gray-500">×</span>
                                <input
                                    type="number"
                                    min="0"
                                    step="any"
                                    value={item.unit_price ?? ''}
                                    placeholder="単価"
                                    onChange={(e) => update(i, {
                                        unit_price: e.target.value === '' ? null : parseFloat(e.target.value),
                                    })}
                                    className="w-24 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                                />
                                <span className="text-xs text-gray-500">円</span>
                            </div>
                            <div className="flex items-center gap-2">
                                <span className="text-[11px] text-gray-400">うち労務比率</span>
                                <input
                                    type="number"
                                    min="0"
                                    max="1"
                                    step="0.01"
                                    value={item.labor_ratio ?? ''}
                                    placeholder="0.00〜1.00"
                                    onChange={(e) => update(i, {
                                        labor_ratio: e.target.value === '' ? null : parseFloat(e.target.value),
                                    })}
                                    className="w-24 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                                />
                                <span className="text-[11px] text-gray-500">
                                    空欄だと法定福利費が出ません
                                </span>
                            </div>
                            <input
                                type="text"
                                value={item.remark || ''}
                                placeholder="備考（例: 1〜3階分）"
                                onChange={(e) => update(i, { remark: e.target.value })}
                                className="w-full px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                            />
                            {item.name.trim() === '' && (
                                <p className="text-[11px] text-amber-400">
                                    項目名を入れると保存されます
                                </p>
                            )}
                        </div>
                    ))}
                </div>
            )}
            {saving && <p className="text-[11px] text-gray-500 mt-2">保存中…</p>}
        </div>
    );
};
