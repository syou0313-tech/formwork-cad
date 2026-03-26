/**
 * 区画別積算パネル
 * 
 * 打設区画ごとの型枠数量を表示
 */

import React, { useState, useEffect } from 'react';
import { Layers, RefreshCw } from 'lucide-react';

interface ZoneQuantity {
    zone_id: string;
    formwork_area: number;
    member_count: number;
    members: Array<{
        id: string;
        type: string;
        area: number;
        formwork_area: number;
    }>;
}

interface ZoneQuantitiesPanelProps {
    projectId: string;
}

export default function ZoneQuantitiesPanel({ projectId }: ZoneQuantitiesPanelProps) {
    const [zones, setZones] = useState<ZoneQuantity[]>([]);
    const [total, setTotal] = useState({ formwork_area: 0, member_count: 0 });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const fetchZoneQuantities = async () => {
        if (!projectId) return;

        setLoading(true);
        setError(null);

        try {
            const response = await fetch(`/api/zones/quantities/${projectId}`);

            if (!response.ok) {
                throw new Error('Failed to fetch zone quantities');
            }

            const data = await response.json();
            setZones(data.zones || []);
            setTotal(data.total || { formwork_area: 0, member_count: 0 });
        } catch (err) {
            console.error('Error fetching zone quantities:', err);
            setError('区画別数量の取得に失敗しました');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        fetchZoneQuantities();
    }, [projectId]);

    return (
        <div className="bg-white rounded-lg shadow p-4">
            <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                    <Layers className="w-5 h-5 text-blue-600" />
                    <h3 className="text-lg font-semibold">区画別積算</h3>
                </div>
                <button
                    onClick={fetchZoneQuantities}
                    disabled={loading}
                    className="p-2 hover:bg-gray-100 rounded-lg transition-colors"
                    title="更新"
                >
                    <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
                </button>
            </div>

            {error && (
                <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg text-red-700 text-sm">
                    {error}
                </div>
            )}

            {zones.length === 0 && !loading && !error && (
                <div className="text-center py-8 text-gray-500">
                    <Layers className="w-12 h-12 mx-auto mb-2 opacity-50" />
                    <p>区画が設定されていません</p>
                    <p className="text-sm mt-1">境界線を描画して区画を分割してください</p>
                </div>
            )}

            {zones.length > 0 && (
                <div className="space-y-4">
                    {zones.map((zone) => (
                        <div
                            key={zone.zone_id}
                            className="border border-gray-200 rounded-lg p-3 hover:bg-gray-50 transition-colors"
                        >
                            <div className="flex items-center justify-between mb-2">
                                <h4 className="font-medium text-gray-900">{zone.zone_id}</h4>
                                <span className="text-sm text-gray-500">
                                    {zone.member_count}部材
                                </span>
                            </div>

                            <div className="grid grid-cols-2 gap-2 text-sm">
                                <div>
                                    <span className="text-gray-600">型枠面積:</span>
                                    <span className="ml-2 font-semibold text-blue-600">
                                        {zone.formwork_area.toFixed(2)}㎡
                                    </span>
                                </div>
                            </div>

                            {zone.members && zone.members.length > 0 && (
                                <details className="mt-2">
                                    <summary className="text-sm text-gray-600 cursor-pointer hover:text-gray-900">
                                        部材詳細 ({zone.members.length}件)
                                    </summary>
                                    <div className="mt-2 space-y-1 pl-4">
                                        {zone.members.map((member) => (
                                            <div key={member.id} className="text-xs text-gray-600">
                                                {member.type}: {member.formwork_area.toFixed(2)}㎡
                                            </div>
                                        ))}
                                    </div>
                                </details>
                            )}
                        </div>
                    ))}

                    <div className="border-t-2 border-gray-300 pt-3 mt-4">
                        <div className="flex items-center justify-between">
                            <h4 className="font-semibold text-gray-900">合計</h4>
                            <div className="text-right">
                                <div className="text-sm text-gray-600">
                                    {total.member_count}部材
                                </div>
                                <div className="text-lg font-bold text-blue-600">
                                    {total.formwork_area.toFixed(2)}㎡
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
