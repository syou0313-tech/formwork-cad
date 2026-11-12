'use client';

import React, { useId, useState } from 'react';
import { toast } from 'sonner';
import { FormworkType, LocationType } from '@/store/useProjectStore';
import { LENGTH_UNIT, MAX_HEIGHT_M, MAX_PLAN_DIMENSION_M } from '@/constants/dimensions';
import { NO_MEMBER_CLASS_LABEL } from '@/features/face-classes/faceClassesModel';
import { useFaceClasses } from '@/features/face-classes/useFaceClasses';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface BulkEditModalProps {
    selectedCount: number;
    /** 開いた理由の説明（高さの案内から開いた時） */
    hint?: string | null;
    /** 側面の区分・底面の区分の選択肢（案件の区分の一覧）を読む案件。無ければ「指定なし」だけを出す */
    projectId?: string | null;
    onApply: (updates: Record<string, unknown>) => void;
    onClose: () => void;
}

const FORMWORK_TYPE_OPTIONS: { value: FormworkType; label: string }[] = [
    { value: 'NORMAL', label: '普通型枠' },
    { value: 'EXPOSED', label: '打放型枠' },
];

const LOCATION_TYPE_OPTIONS: { value: LocationType; label: string }[] = [
    { value: 'FOUNDATION', label: '基礎部' },
    { value: 'ABOVE_GROUND', label: '地上部' },
    { value: 'EQUIPMENT_FOUNDATION', label: '設備基礎' },
];

// 底面型枠の指定。'auto' は「指定を解除して既定へ戻す」＝サーバへは null を送る。
// 既定は基礎梁が計上しない、それ以外が計上する。誤操作から人が戻れる道を残す
const BOTTOM_FACE_OPTIONS: { value: 'exclude' | 'include' | 'base' | 'auto'; label: string }[] = [
    { value: 'exclude', label: '不要（捨てコン直打ち・計上しない）' },
    // 床板だけ。底面を計上せず、区分の順序で基礎として先に計る（2026-11-12）
    { value: 'base', label: '底盤（床板だけ・基礎として先に計る・計上しない）' },
    { value: 'include', label: '計上する（基礎梁で必要な時）' },
    { value: 'auto', label: '指定を解除（既定に戻す）' },
];

// 面ごとの区分の「指定なし」。'' は「変更しない」なので、指定を外す（null を送る）選択には別の値を使う。
// 区分のコード（英大文字で始まる）とは重ならない
const CLEAR_FACE_CLASS = '__none__';

export const BulkEditModal = ({ selectedCount, hint, projectId, onApply, onClose }: BulkEditModalProps) => {
    // Esc で閉じる（2026-08-11 UX検査）
    useEscapeToClose(onClose);

    const [width, setWidth] = useState<string>('');
    const [height, setHeight] = useState<string>('');
    const [depth, setDepth] = useState<string>('');
    const [formworkType, setFormworkType] = useState<string>('');
    const [locationType, setLocationType] = useState<string>('');
    const [bottomFacePolicy, setBottomFacePolicy] = useState<string>('');
    // 面ごとの型枠の区分（2026-11-11）。'' は変更しない
    const [sideClass, setSideClass] = useState<string>('');
    const [bottomClass, setBottomClass] = useState<string>('');
    const faceClasses = useFaceClasses(projectId);
    const faceClassInputId = useId();

    /**
     * 入力欄の値を保存値へ（単位は m。2026-08-03 段階4-7 で mm 表記を廃止）
     *
     * 旧実装は不正値を黙って捨てていた（「適用」を押しても何も起きず、
     * 人は変更されたと思い込む）。理由を返して呼び出し側で必ず知らせる。
     */
    const parseDimension = (
        raw: string, label: string, max: number,
    ): { value?: number; error?: string } => {
        const v = Number(raw.trim());
        if (!Number.isFinite(v)) return { error: `${label}「${raw}」は数値として読めません` };
        if (v < 0) return { error: `${label} に負の値は指定できません（${v}）` };
        if (v > max) {
            // 100 未満は mm 取り違えでなく単なる桁間違い（意味のない助言を出さない）
            const hint = v >= 100 && v / 1000 <= max
                ? ` mm で入力していませんか（${v} mm なら ${v / 1000} と入力）。`
                : '';
            return {
                error: `${label} ${v} ${LENGTH_UNIT} は上限 ${max} ${LENGTH_UNIT} を超えています。`
                    + `単位は ${LENGTH_UNIT} です。${hint}`,
            };
        }
        return { value: v };
    };

    const handleApply = () => {
        const updates: Record<string, unknown> = {};
        const errors: string[] = [];

        ([
            ['width', width, '幅', MAX_PLAN_DIMENSION_M],
            ['height', height, '高さ', MAX_HEIGHT_M],
            ['depth', depth, '奥行', MAX_PLAN_DIMENSION_M],
        ] as const).forEach(([field, raw, label, max]) => {
            if (raw === '') return;  // 空欄は「変更しない」
            const parsed = parseDimension(raw, label, max);
            if (parsed.error) {
                errors.push(parsed.error);
                return;
            }
            updates[field] = parsed.value;
        });

        if (errors.length > 0) {
            toast.error(errors.join('\n'));
            return;  // 一部だけ適用して残りを黙って捨てない
        }

        if (formworkType) updates.formwork_type = formworkType;
        if (locationType) updates.location_type = locationType;
        // 底面型枠: 'auto' は指定解除＝null を明示的に送る（undefined だと「変更しない」）
        if (bottomFacePolicy === 'exclude' || bottomFacePolicy === 'include' || bottomFacePolicy === 'base') {
            updates.bottom_face_policy = bottomFacePolicy;
        }
        else if (bottomFacePolicy === 'auto') updates.bottom_face_policy = null;
        // 面ごとの区分: 「指定なし」は null を明示的に送る（決まり・既定に戻す）
        ([['side_class', sideClass], ['bottom_class', bottomClass]] as const).forEach(([field, value]) => {
            if (value === CLEAR_FACE_CLASS) updates[field] = null;
            else if (value) updates[field] = value;
        });

        if (Object.keys(updates).length === 0) {
            onClose();
            return;
        }
        onApply(updates);
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
            {/* 項目が増えて背が高くなったので、低い画面でも上下が切れないよう、収まらない分は中で送る */}
            <div
                className="bg-zinc-900 border border-zinc-700 rounded-lg p-6 w-96 max-w-[90vw] max-h-[94vh] overflow-y-auto"
                onClick={(e) => e.stopPropagation()}
            >
                <h3 className="text-lg font-bold text-white mb-4">
                    一括編集 ({selectedCount}件)
                </h3>
                {hint && <p className="text-xs text-amber-300 mb-2">{hint}</p>}
                <p className="text-xs text-gray-400 mb-4">
                    空欄のフィールドは変更されません
                </p>

                <div className="space-y-3">
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">幅 (m)</label>
                        <input
                            type="number"
                            min="0"
                            step="any"
                            value={width}
                            onChange={(e) => setWidth(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">高さ (m)</label>
                        <input
                            type="number"
                            min="0"
                            step="any"
                            value={height}
                            autoFocus={!!hint}
                            onChange={(e) => setHeight(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">奥行 (m)</label>
                        <input
                            type="number"
                            min="0"
                            step="any"
                            value={depth}
                            onChange={(e) => setDepth(e.target.value)}
                            placeholder="変更しない"
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">仕上げ</label>
                        <select
                            value={formworkType}
                            onChange={(e) => setFormworkType(e.target.value)}
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        >
                            <option value="">変更しない</option>
                            {FORMWORK_TYPE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                        </select>
                    </div>
                    {([
                        ['side', '側面の区分', sideClass, setSideClass],
                        ['bottom', '底面の区分', bottomClass, setBottomClass],
                    ] as const).map(([face, label, value, setValue]) => (
                        <div key={face}>
                            <label htmlFor={`${faceClassInputId}-${face}`} className="text-xs text-gray-400 block mb-1">
                                {label}
                            </label>
                            <select
                                id={`${faceClassInputId}-${face}`}
                                value={value}
                                onChange={(e) => setValue(e.target.value)}
                                className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                            >
                                <option value="">変更しない</option>
                                <option value={CLEAR_FACE_CLASS}>{NO_MEMBER_CLASS_LABEL}</option>
                                {faceClasses.classes.map((item) => (
                                    <option key={item.code} value={item.code}>{item.name}</option>
                                ))}
                            </select>
                        </div>
                    ))}
                    <p className="text-xs text-gray-400 !mt-1">
                        側面・底面の区分は、内訳のどの行へ入れるかを決めます（面積は変わりません）
                        {faceClasses.status === 'loading' && '。区分の一覧を読み込んでいます…'}
                    </p>
                    {faceClasses.status === 'failed' && (
                        <p role="alert" className="text-xs text-amber-300 !mt-1">
                            型枠の区分の一覧を読み込めませんでした。
                            <button type="button" onClick={faceClasses.reload} className="ml-1 underline hover:text-amber-200">
                                読み込み直す
                            </button>
                        </p>
                    )}
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">部位</label>
                        <select
                            value={locationType}
                            onChange={(e) => setLocationType(e.target.value)}
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        >
                            <option value="">変更しない</option>
                            {LOCATION_TYPE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                        </select>
                    </div>
                    <div>
                        <label className="text-xs text-gray-400 block mb-1">
                            底面型枠（耐圧盤・土間・基礎梁）
                        </label>
                        <select
                            value={bottomFacePolicy}
                            onChange={(e) => setBottomFacePolicy(e.target.value)}
                            className="w-full px-3 py-2 bg-zinc-800 border border-zinc-600 rounded text-sm focus:border-blue-500 focus:outline-none"
                        >
                            <option value="">変更しない</option>
                            {BOTTOM_FACE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>{opt.label}</option>
                            ))}
                        </select>
                        <p className="text-[10px] text-gray-500 mt-1">
                            「不要」を選ぶと次回の積算から底面を計上しません（数量は減る方向のみ）
                        </p>
                    </div>
                </div>

                <div className="flex justify-end gap-2 mt-6">
                    <button
                        onClick={onClose}
                        className="px-4 py-2 text-sm bg-zinc-700 hover:bg-zinc-600 text-gray-200 rounded"
                    >
                        キャンセル
                    </button>
                    <button
                        onClick={handleApply}
                        className="px-4 py-2 text-sm bg-blue-600 hover:bg-blue-500 text-white rounded"
                    >
                        適用
                    </button>
                </div>
            </div>
        </div>
    );
};
