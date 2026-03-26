/**
 * 問題詳細パネル
 * 
 * 3Dビューの問題マーカーをクリックした時に表示される詳細パネル
 * 修正提案と対処方法を表示
 */

'use client';

import React, { useMemo } from 'react';
import {
    type Problem3DMarkerProps,
    type ProblemType,
    type ProblemSeverity,
    getProblemIcon,
    getProblemLabel,
    calculateProblemSummary
} from '@/components/3d/Problem3DMarker';

interface ProblemDetailPanelProps {
    /** 選択された問題 */
    selectedProblem?: Problem3DMarkerProps | null;
    /** 全問題リスト */
    problems?: Problem3DMarkerProps[];
    /** 問題選択時のコールバック */
    onProblemSelect?: (problem: Problem3DMarkerProps) => void;
    /** パネルを閉じる時のコールバック */
    onClose?: () => void;
    /** パネル表示/非表示 */
    visible?: boolean;
}

/**
 * 問題タイプごとの修正提案
 */
const PROBLEM_SUGGESTIONS: Record<ProblemType, {
    cause: string;
    suggestions: string[];
    priority: string;
}> = {
    floating: {
        cause: '部材がスラブや梁に接続されていない、または支持がない状態',
        suggestions: [
            '部材の高さ（Z座標）を確認',
            '接続先の梁やスラブが存在するか確認',
            '設計図面と照合して配置を修正'
        ],
        priority: '🔴 即時対応推奨'
    },
    penetration: {
        cause: '部材同士が不正に交差・貫通している',
        suggestions: [
            '2つの部材の位置関係を確認',
            '控除計算が正しく行われているか確認',
            '設計図の断面図と照合'
        ],
        priority: '🟠 要確認'
    },
    dimension_error: {
        cause: '部材の寸法が規格外または設計基準外',
        suggestions: [
            '設計図の部材リストと照合',
            'AI検出結果のサイズを手動修正',
            '類似部材の寸法と比較'
        ],
        priority: '🟡 チェック推奨'
    },
    overlap: {
        cause: '同じ位置に複数の部材が配置されている',
        suggestions: [
            '片方の部材を削除',
            'AI検出の重複を確認',
            'レイヤー分離を確認'
        ],
        priority: '🟠 要確認'
    },
    missing_support: {
        cause: '梁や壁が柱に接続されていない',
        suggestions: [
            '支持構造の配置を確認',
            '柱の位置を調整',
            '設計図と照合'
        ],
        priority: '🔴 即時対応推奨'
    }
};

/**
 * 深刻度に応じたスタイル
 */
const SEVERITY_STYLES: Record<ProblemSeverity, {
    bg: string;
    border: string;
    text: string;
    icon: string;
}> = {
    error: {
        bg: 'bg-red-900/30',
        border: 'border-red-500',
        text: 'text-red-400',
        icon: '🔴'
    },
    warning: {
        bg: 'bg-orange-900/30',
        border: 'border-orange-500',
        text: 'text-orange-400',
        icon: '🟠'
    },
    info: {
        bg: 'bg-blue-900/30',
        border: 'border-blue-500',
        text: 'text-blue-400',
        icon: '🔵'
    }
};

export default function ProblemDetailPanel({
    selectedProblem,
    problems = [],
    onProblemSelect,
    onClose,
    visible = true
}: ProblemDetailPanelProps) {
    const summary = useMemo(() => calculateProblemSummary(problems), [problems]);

    if (!visible) return null;

    return (
        <div className="bg-gray-800 rounded-lg shadow-lg p-4 w-80 max-h-[80vh] overflow-hidden flex flex-col">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <h3 className="text-white font-semibold flex items-center gap-2">
                    <span>⚠️</span>
                    問題検出
                </h3>
                {onClose && (
                    <button
                        onClick={onClose}
                        className="text-gray-400 hover:text-red-400 text-lg"
                    >
                        ×
                    </button>
                )}
            </div>

            {/* サマリー */}
            <div className="bg-gray-700 rounded p-2 mb-3 text-sm">
                <div className="flex justify-between text-gray-300">
                    <span>検出された問題:</span>
                    <span className={`font-bold ${summary.totalCount > 0 ? 'text-yellow-400' : 'text-green-400'}`}>
                        {summary.totalCount}件
                    </span>
                </div>
                {summary.totalCount > 0 && (
                    <div className="flex gap-3 mt-2 text-xs">
                        {summary.errorCount > 0 && (
                            <span className="text-red-400">🔴 {summary.errorCount}</span>
                        )}
                        {summary.warningCount > 0 && (
                            <span className="text-orange-400">🟠 {summary.warningCount}</span>
                        )}
                        {summary.infoCount > 0 && (
                            <span className="text-blue-400">🔵 {summary.infoCount}</span>
                        )}
                    </div>
                )}
            </div>

            {/* 選択中の問題詳細 */}
            {selectedProblem && (
                <div className={`${SEVERITY_STYLES[selectedProblem.severity].bg} border ${SEVERITY_STYLES[selectedProblem.severity].border} rounded-lg p-3 mb-3`}>
                    <div className="flex items-center gap-2 mb-2">
                        <span className="text-xl">
                            {getProblemIcon(selectedProblem.problemType)}
                        </span>
                        <span className={`font-semibold ${SEVERITY_STYLES[selectedProblem.severity].text}`}>
                            {getProblemLabel(selectedProblem.problemType)}
                        </span>
                    </div>

                    <p className="text-white text-sm mb-3">
                        {selectedProblem.message}
                    </p>

                    {selectedProblem.memberId && (
                        <div className="text-gray-400 text-xs mb-3">
                            部材ID: <code className="bg-gray-700 px-1 rounded">{selectedProblem.memberId}</code>
                        </div>
                    )}

                    {/* 位置情報 */}
                    <div className="text-gray-400 text-xs mb-3">
                        位置: ({selectedProblem.position[0].toFixed(2)}, {selectedProblem.position[1].toFixed(2)}, {selectedProblem.position[2].toFixed(2)})
                    </div>

                    {/* 原因と修正提案 */}
                    {PROBLEM_SUGGESTIONS[selectedProblem.problemType] && (
                        <div className="space-y-2">
                            <div>
                                <p className="text-gray-400 text-xs mb-1">推定原因:</p>
                                <p className="text-gray-300 text-sm">
                                    {PROBLEM_SUGGESTIONS[selectedProblem.problemType].cause}
                                </p>
                            </div>

                            <div>
                                <p className="text-gray-400 text-xs mb-1">修正提案:</p>
                                <ul className="list-disc list-inside text-gray-300 text-sm space-y-1">
                                    {PROBLEM_SUGGESTIONS[selectedProblem.problemType].suggestions.map((s, i) => (
                                        <li key={i}>{s}</li>
                                    ))}
                                </ul>
                            </div>

                            <div className="pt-2 border-t border-gray-600">
                                <span className="text-sm">
                                    {PROBLEM_SUGGESTIONS[selectedProblem.problemType].priority}
                                </span>
                            </div>
                        </div>
                    )}
                </div>
            )}

            {/* 問題一覧 */}
            <div className="flex-1 overflow-y-auto">
                <p className="text-gray-400 text-xs mb-2">問題一覧 ({problems.length}件)</p>

                {problems.length === 0 ? (
                    <div className="text-center text-gray-400 py-8">
                        <div className="text-4xl mb-2">✅</div>
                        <p>問題は検出されていません</p>
                    </div>
                ) : (
                    <div className="space-y-2">
                        {problems.map((problem, index) => {
                            const isSelected = selectedProblem === problem;
                            const styles = SEVERITY_STYLES[problem.severity];

                            return (
                                <div
                                    key={`${problem.memberId}-${index}`}
                                    onClick={() => onProblemSelect?.(problem)}
                                    className={`p-2 rounded cursor-pointer transition-colors ${isSelected
                                            ? `${styles.bg} ${styles.border} border`
                                            : 'bg-gray-700 hover:bg-gray-600'
                                        }`}
                                >
                                    <div className="flex items-center gap-2">
                                        <span>{styles.icon}</span>
                                        <span className="flex-1 text-white text-sm truncate">
                                            {getProblemLabel(problem.problemType)}
                                        </span>
                                        {problem.memberId && (
                                            <span className="text-gray-400 text-xs">
                                                #{problem.memberId.slice(-6)}
                                            </span>
                                        )}
                                    </div>
                                    <p className="text-gray-400 text-xs truncate mt-1">
                                        {problem.message}
                                    </p>
                                </div>
                            );
                        })}
                    </div>
                )}
            </div>

            {/* 問題タイプ別の内訳 */}
            {problems.length > 0 && (
                <div className="mt-3 pt-3 border-t border-gray-700">
                    <p className="text-gray-400 text-xs mb-2">タイプ別内訳</p>
                    <div className="flex flex-wrap gap-2">
                        {Object.entries(summary.byType)
                            .filter(([_, count]) => count > 0)
                            .map(([type, count]) => (
                                <span
                                    key={type}
                                    className="bg-gray-700 text-gray-300 px-2 py-0.5 rounded text-xs"
                                >
                                    {getProblemLabel(type as ProblemType)}: {count}
                                </span>
                            ))}
                    </div>
                </div>
            )}
        </div>
    );
}
