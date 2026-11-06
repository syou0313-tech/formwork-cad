'use client';

import React from 'react';
import {
    useProjectStore,
    Member,
    FormworkType,
    LocationType,
} from '@/store/useProjectStore';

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
    const { updateMember } = useProjectStore();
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

    const bottomPolicyInputId = `classification-bottom-${member.id}`;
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
            </div>
            {isDisabled && !readOnly && (
                <div className="mt-2 text-[10px] text-gray-500 px-1">
                    ※ ロック中または削除済みの部材は変更できません
                </div>
            )}
        </div>
    );
};
