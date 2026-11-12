'use client';

import React from 'react';
import {
    useProjectStore,
    Member,
    FormworkType,
    LocationType,
} from '@/store/useProjectStore';
import { SLAB_BOTTOM_TYPES } from '@/constants/calculation';
import { NO_MEMBER_CLASS_LABEL, memberClassChoices } from '@/features/face-classes/faceClassesModel';
import { useFaceClasses } from '@/features/face-classes/useFaceClasses';

interface ClassificationSectionProps {
    member: Member;
    readOnly?: boolean;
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

export const ClassificationSection: React.FC<ClassificationSectionProps> = ({
    member,
    readOnly = false,
}) => {
    const { updateMember, bumpReadiness, currentProject } = useProjectStore();
    // 案件の区分の一覧（最初からある 2 つ＋足した区分）。案件ごとに 1 回だけ読んで共有する
    const faceClasses = useFaceClasses(currentProject?.id);
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    const currentFormworkType: FormworkType = member.formwork_type ?? 'NORMAL';
    const currentLocationType: LocationType = member.location_type ?? 'ABOVE_GROUND';

    const handleFormworkTypeChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
        updateMember(member.id, { formwork_type: e.target.value as FormworkType });
    };

    const handleLocationTypeChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
        updateMember(member.id, { location_type: e.target.value as LocationType });
    };

    // 基礎梁の底面は既定で計上しない。必要な部材だけ人が指定する（基準 第4編第2章第2節 (1)3)②）
    const handleBottomPolicyChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
        updateMember(member.id, { bottom_face_policy: e.target.value === 'include' ? 'include' : null });
    };

    // 床板（スラブ・土間）の底面型枠（2026-11-11）。自動＝床板として計上。
    // 土間など地面に直接打つ床は「計上しない」、底盤（耐圧盤・基礎スラブ）は「底盤」を選ぶ
    // （基準 第4編第2章第2節 (1)4)②。底盤は区分の順序で基礎として先に計る・2026-11-12）。
    // 保存できたら積算準備の「底盤の可能性」を取り直す（選んだ部材を候補から外す）
    const handleSlabBottomChange = async (e: React.ChangeEvent<HTMLSelectElement>) => {
        const value = e.target.value;
        const policy = value === 'exclude' || value === 'include' || value === 'base' ? value : null;
        if (await updateMember(member.id, { bottom_face_policy: policy })) bumpReadiness();
    };

    // 面ごとの型枠の区分（2026-11-11）。面積は変えず、内訳のどの行へ入れるかだけを決める。
    // 空（指定なし）は null を保存する＝決まり・既定に従う。要再計算にも入力確認の取り消しにもならない
    const handleFaceClassChange = (field: 'side_class' | 'bottom_class') =>
        (e: React.ChangeEvent<HTMLSelectElement>) => {
            const value = e.target.value || null;
            updateMember(member.id, field === 'side_class' ? { side_class: value } : { bottom_class: value });
        };

    const faceClassFields = [
        { field: 'side_class', label: '側面の区分', value: member.side_class ?? '' },
        { field: 'bottom_class', label: '底面の区分', value: member.bottom_class ?? '' },
    ] as const;

    const bottomPolicyInputId = `classification-bottom-${member.id}`;
    const slabBottomInputId = `classification-slab-bottom-${member.id}`;
    const formworkInputId = `classification-formwork-${member.id}`;
    const locationInputId = `classification-location-${member.id}`;

    return (
        <div className="p-4 border-b border-border">
            <h4 className="text-xs text-gray-400 mb-2 font-bold flex items-center gap-2">
                型枠区分 (Classification)
            </h4>
            <div className="grid grid-cols-1 gap-2">
                <div>
                    <label
                        htmlFor={formworkInputId}
                        className="text-[10px] text-gray-500 block mb-0.5"
                    >
                        仕上げ区分
                    </label>
                    <select
                        id={formworkInputId}
                        value={currentFormworkType}
                        disabled={isDisabled}
                        onChange={handleFormworkTypeChange}
                        className={`w-full bg-secondary border rounded px-2 py-1 text-sm appearance-none transition-colors
                            ${isDisabled
                                ? 'cursor-not-allowed opacity-50 border-border'
                                : 'cursor-pointer border-border hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'
                            }`}
                    >
                        {FORMWORK_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                                {opt.label}
                            </option>
                        ))}
                    </select>
                </div>
                {faceClassFields.map(({ field, label, value }) => {
                    const inputId = `classification-${field}-${member.id}`;
                    return (
                        <div key={field}>
                            <label htmlFor={inputId} className="text-[10px] text-gray-500 block mb-0.5">
                                {label}
                            </label>
                            <select
                                id={inputId}
                                value={value}
                                disabled={isDisabled}
                                onChange={handleFaceClassChange(field)}
                                className={`w-full bg-secondary border rounded px-2 py-1 text-sm appearance-none transition-colors
                                    ${isDisabled
                                        ? 'cursor-not-allowed opacity-50 border-border'
                                        : 'cursor-pointer border-border hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'
                                    }`}
                            >
                                <option value="">{NO_MEMBER_CLASS_LABEL}</option>
                                {/* 今の値が一覧に無い時（読み込みの途中・消された区分）も「指定なし」に見せない */}
                                {memberClassChoices(faceClasses.classes, value, faceClasses.status).map((choice) => (
                                    <option key={choice.code} value={choice.code}>
                                        {choice.label}
                                    </option>
                                ))}
                            </select>
                        </div>
                    );
                })}
                <p className="text-xs text-gray-400 leading-snug">
                    区分は面積を変えず、内訳のどの行へ入れるかを決めます。
                    側面が指定なしの時は、仕上げ区分の打放が先に効きます。
                </p>
                {faceClasses.status === 'failed' && (
                    <p role="alert" className="text-xs text-amber-300 leading-snug">
                        型枠の区分の一覧を読み込めませんでした。
                        <button type="button" onClick={faceClasses.reload} className="ml-1 underline hover:text-amber-200">
                            読み込み直す
                        </button>
                    </p>
                )}
                <div>
                    <label
                        htmlFor={locationInputId}
                        className="text-[10px] text-gray-500 block mb-0.5"
                    >
                        部位区分
                    </label>
                    <select
                        id={locationInputId}
                        value={currentLocationType}
                        disabled={isDisabled}
                        onChange={handleLocationTypeChange}
                        className={`w-full bg-secondary border rounded px-2 py-1 text-sm appearance-none transition-colors
                            ${isDisabled
                                ? 'cursor-not-allowed opacity-50 border-border'
                                : 'cursor-pointer border-border hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'
                            }`}
                    >
                        {LOCATION_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                                {opt.label}
                            </option>
                        ))}
                    </select>
                </div>
                {member.type === 'FGB' && (
                    <div>
                        <label
                            htmlFor={bottomPolicyInputId}
                            className="text-[10px] text-gray-500 block mb-0.5"
                        >
                            基礎梁の底面型枠
                        </label>
                        <select
                            id={bottomPolicyInputId}
                            value={member.bottom_face_policy === 'include' ? 'include' : 'default'}
                            disabled={isDisabled}
                            onChange={handleBottomPolicyChange}
                            className={`w-full bg-secondary border rounded px-2 py-1 text-sm appearance-none transition-colors
                                ${isDisabled
                                    ? 'cursor-not-allowed opacity-50 border-border'
                                    : 'cursor-pointer border-border hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'
                                }`}
                        >
                            <option value="default">計上しない（既定）</option>
                            <option value="include">計上する</option>
                        </select>
                    </div>
                )}
                {SLAB_BOTTOM_TYPES.has(member.type) && (
                    <div>
                        <label
                            htmlFor={slabBottomInputId}
                            className="text-[10px] text-gray-500 block mb-0.5"
                        >
                            底面型枠
                        </label>
                        <select
                            id={slabBottomInputId}
                            value={member.bottom_face_policy ?? 'auto'}
                            disabled={isDisabled}
                            onChange={handleSlabBottomChange}
                            className={`w-full bg-secondary border rounded px-2 py-1 text-sm appearance-none transition-colors
                                ${isDisabled
                                    ? 'cursor-not-allowed opacity-50 border-border'
                                    : 'cursor-pointer border-border hover:border-primary focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary'
                                }`}
                        >
                            <option value="auto">自動（床板として計上）</option>
                            {/* 床板と確かめた部材は「計上する」を選ぶと、底盤の候補（積算準備）から外れる。
                                数量は自動と同じ（床板の底面を数える） */}
                            <option value="include">計上する（床板として確認済み）</option>
                            <option value="exclude">計上しない（土間など地面に打つ床）</option>
                            {/* 底盤は基礎として先に計る（壁式構造の壁は基礎上面から）。底面型枠は計上しない */}
                            <option value="base">底盤（基礎として先に計る・計上しない）</option>
                        </select>
                        <p className="mt-0.5 text-[10px] text-gray-500 leading-snug">
                            数量への反映は次の積算からです
                        </p>
                    </div>
                )}
            </div>
            {isDisabled && !readOnly && (
                <div className="mt-2 text-[10px] text-gray-500 px-1">
                    ※ ロック中または削除済みの部材は変更できません
                </div>
            )}
        </div>
    );
};
