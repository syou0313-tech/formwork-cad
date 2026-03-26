/**
 * AdaptiveUIManager - 適応型UI管理
 * 
 * 機能:
 * - ユーザー行動のトラッキング
 * - よく使う機能の学習
 * - UIの動的最適化
 * - ショートカットの提案
 */

'use client';

import React, { useState, useEffect } from 'react';
import { Lightbulb, TrendingUp, X } from 'lucide-react';

interface UserAction {
    action: string;
    timestamp: Date;
    context?: Record<string, any>;
}

interface AdaptiveUIManagerProps {
    onClose?: () => void;
}

// ローカルストレージキー
const STORAGE_KEY = 'adaptive_ui_actions';

// アクションの頻度を計算
const calculateActionFrequency = (actions: UserAction[]): Record<string, number> => {
    const frequency: Record<string, number> = {};
    actions.forEach(action => {
        frequency[action.action] = (frequency[action.action] || 0) + 1;
    });
    return frequency;
};

// 最近のアクションを取得
const getRecentActions = (actions: UserAction[], hours: number = 24): UserAction[] => {
    const cutoff = new Date();
    cutoff.setHours(cutoff.getHours() - hours);
    return actions.filter(action => action.timestamp >= cutoff);
};

export const AdaptiveUIManager: React.FC<AdaptiveUIManagerProps> = ({ onClose }) => {
    const [actions, setActions] = useState<UserAction[]>([]);
    const [suggestions, setSuggestions] = useState<string[]>([]);
    const [showSuggestions, setShowSuggestions] = useState(true);

    // ローカルストレージからアクションを読み込み
    useEffect(() => {
        const stored = localStorage.getItem(STORAGE_KEY);
        if (stored) {
            try {
                const parsed = JSON.parse(stored);
                const actionsWithDates = parsed.map((a: any) => ({
                    ...a,
                    timestamp: new Date(a.timestamp)
                }));
                setActions(actionsWithDates);
            } catch (e) {
                console.error('Failed to parse stored actions:', e);
            }
        }
    }, []);

    // アクションを分析して提案を生成
    useEffect(() => {
        if (actions.length === 0) return;

        const recentActions = getRecentActions(actions, 24);
        const frequency = calculateActionFrequency(recentActions);

        // 頻度の高いアクションを抽出
        const topActions = Object.entries(frequency)
            .sort(([, a], [, b]) => b - a)
            .slice(0, 3)
            .map(([action]) => action);

        // 提案を生成
        const newSuggestions: string[] = [];

        if (topActions.includes('export_csv') && topActions.includes('filter_by_floor')) {
            newSuggestions.push('フロアでフィルターしてからCSVエクスポートするショートカットを作成しますか?');
        }

        if (topActions.includes('select_member') && topActions.includes('edit_properties')) {
            newSuggestions.push('部材選択後すぐにプロパティパネルを開くようにしますか?');
        }

        if (topActions.includes('measurement') && topActions.includes('measurement')) {
            newSuggestions.push('測定ツールをツールバーのトップに配置しますか?');
        }

        setSuggestions(newSuggestions);
    }, [actions]);

    // アクションを記録
    const recordAction = (action: string, context?: Record<string, any>) => {
        const newAction: UserAction = {
            action,
            timestamp: new Date(),
            context
        };

        const updatedActions = [...actions, newAction];
        setActions(updatedActions);

        // ローカルストレージに保存
        localStorage.setItem(STORAGE_KEY, JSON.stringify(updatedActions));
    };

    // グローバルに公開
    useEffect(() => {
        (window as any).recordAdaptiveAction = recordAction;
        return () => {
            delete (window as any).recordAdaptiveAction;
        };
    }, [actions]);

    if (!showSuggestions || suggestions.length === 0) {
        return null;
    }

    return (
        <div className="fixed bottom-4 right-4 z-50 w-96 bg-gradient-to-br from-blue-50 to-purple-50 rounded-lg shadow-2xl border border-blue-200 p-4">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                    <Lightbulb className="w-5 h-5 text-yellow-600" />
                    <h3 className="font-semibold text-gray-800">💡 AI提案</h3>
                </div>
                <button
                    onClick={() => setShowSuggestions(false)}
                    className="text-gray-400 hover:text-gray-600"
                >
                    <X className="w-4 h-4" />
                </button>
            </div>

            {/* 統計 */}
            <div className="mb-3 p-2 bg-white rounded border border-blue-100">
                <div className="flex items-center gap-2 text-sm text-gray-600">
                    <TrendingUp className="w-4 h-4 text-blue-600" />
                    <span>過去24時間で{getRecentActions(actions, 24).length}個の操作を記録</span>
                </div>
            </div>

            {/* 提案リスト */}
            <div className="space-y-2">
                {suggestions.map((suggestion, index) => (
                    <div
                        key={index}
                        className="p-3 bg-white rounded border border-blue-200 hover:border-blue-400 transition-colors"
                    >
                        <p className="text-sm text-gray-700 mb-2">{suggestion}</p>
                        <div className="flex gap-2">
                            <button
                                onClick={() => {
                                    // 提案を適用
                                    console.log('Applying suggestion:', suggestion);
                                    const newSuggestions = suggestions.filter((_, i) => i !== index);
                                    setSuggestions(newSuggestions);
                                }}
                                className="flex-1 px-3 py-1 bg-blue-600 text-white text-sm rounded hover:bg-blue-700"
                            >
                                適用
                            </button>
                            <button
                                onClick={() => {
                                    const newSuggestions = suggestions.filter((_, i) => i !== index);
                                    setSuggestions(newSuggestions);
                                }}
                                className="flex-1 px-3 py-1 bg-gray-200 text-gray-700 text-sm rounded hover:bg-gray-300"
                            >
                                却下
                            </button>
                        </div>
                    </div>
                ))}
            </div>

            {/* ヒント */}
            <div className="mt-3 text-xs text-gray-500">
                あなたの操作パターンを学習して、より効率的なワークフローを提案します。
            </div>
        </div>
    );
};

export default AdaptiveUIManager;
