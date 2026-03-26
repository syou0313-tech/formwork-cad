/**
 * CalculationMethodSelector - 計算方法選択コンポーネント
 * 
 * 機能:
 * - 複数の計算方法を選択
 * - PostGIS / Manifold-3d / 手動計算の切り替え
 * - 計算結果の比較表示
 * - 計算方法の説明表示
 */

'use client';

import React, { useState } from 'react';
import { Calculator, Info, CheckCircle } from 'lucide-react';

export type CalculationMethod = 'postgis' | 'manifold' | 'manual';

interface CalculationMethodInfo {
    id: CalculationMethod;
    name: string;
    description: string;
    icon: string;
    pros: string[];
    cons: string[];
    available: boolean;
}

interface CalculationMethodSelectorProps {
    /** 現在選択されている計算方法 */
    selectedMethod: CalculationMethod;
    /** 計算方法変更時のコールバック */
    onMethodChange: (method: CalculationMethod) => void;
    /** 計算実行時のコールバック */
    onCalculate?: () => void;
    /** 計算中かどうか */
    isCalculating?: boolean;
}

// 計算方法の情報
const CALCULATION_METHODS: CalculationMethodInfo[] = [
    {
        id: 'postgis',
        name: 'PostGIS (サーバー側)',
        description: 'PostgreSQL/PostGISを使用した高精度な空間計算',
        icon: '🗄️',
        pros: [
            '高精度な空間演算',
            'サーバー側で処理',
            '大量データに対応',
            '標準的な計算方法'
        ],
        cons: [
            'ネットワーク通信が必要',
            'サーバー負荷がかかる'
        ],
        available: true
    },
    {
        id: 'manifold',
        name: 'Manifold-3D (クライアント側)',
        description: 'ブラウザ上で動作する3D幾何計算エンジン',
        icon: '🌐',
        pros: [
            'オフラインで動作',
            'リアルタイム計算',
            'サーバー負荷なし',
            'ダブルチェックに最適'
        ],
        cons: [
            'ブラウザの性能に依存',
            '大量データには不向き'
        ],
        available: false // 将来実装
    },
    {
        id: 'manual',
        name: '手動計算',
        description: 'ユーザーが手動で入力した値を使用',
        icon: '✏️',
        pros: [
            '柔軟な調整が可能',
            '特殊なケースに対応',
            '即座に反映'
        ],
        cons: [
            '手作業が必要',
            'ヒューマンエラーのリスク'
        ],
        available: true
    }
];

export const CalculationMethodSelector: React.FC<CalculationMethodSelectorProps> = ({
    selectedMethod,
    onMethodChange,
    onCalculate,
    isCalculating = false,
}) => {
    const [showDetails, setShowDetails] = useState(false);

    const selectedMethodInfo = CALCULATION_METHODS.find(m => m.id === selectedMethod);

    return (
        <div className="bg-white rounded-lg shadow border border-gray-200 p-4">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                    <Calculator className="w-5 h-5 text-blue-600" />
                    <h3 className="text-lg font-semibold text-gray-800">計算方法</h3>
                </div>
                <button
                    onClick={() => setShowDetails(!showDetails)}
                    className="p-1 text-gray-400 hover:text-blue-600 rounded hover:bg-gray-100"
                    title="詳細を表示"
                >
                    <Info className="w-4 h-4" />
                </button>
            </div>

            {/* 計算方法選択 */}
            <div className="space-y-2 mb-4">
                {CALCULATION_METHODS.map((method) => (
                    <button
                        key={method.id}
                        onClick={() => method.available && onMethodChange(method.id)}
                        disabled={!method.available}
                        className={`w-full p-3 rounded border-2 transition-all ${selectedMethod === method.id
                                ? 'border-blue-500 bg-blue-50'
                                : method.available
                                    ? 'border-gray-200 hover:border-gray-300 hover:bg-gray-50'
                                    : 'border-gray-100 bg-gray-50 cursor-not-allowed opacity-50'
                            }`}
                    >
                        <div className="flex items-center justify-between">
                            <div className="flex items-center gap-3">
                                <span className="text-2xl">{method.icon}</span>
                                <div className="text-left">
                                    <div className="font-medium text-gray-800 flex items-center gap-2">
                                        {method.name}
                                        {selectedMethod === method.id && (
                                            <CheckCircle className="w-4 h-4 text-blue-600" />
                                        )}
                                    </div>
                                    <div className="text-xs text-gray-500">{method.description}</div>
                                </div>
                            </div>
                            {!method.available && (
                                <span className="text-xs text-gray-400 bg-gray-200 px-2 py-1 rounded">
                                    準備中
                                </span>
                            )}
                        </div>
                    </button>
                ))}
            </div>

            {/* 詳細情報 */}
            {showDetails && selectedMethodInfo && (
                <div className="border-t border-gray-200 pt-4 space-y-3">
                    <h4 className="font-semibold text-gray-800 text-sm">
                        {selectedMethodInfo.icon} {selectedMethodInfo.name}
                    </h4>

                    <div>
                        <h5 className="text-xs font-semibold text-green-700 mb-1">✅ メリット</h5>
                        <ul className="text-xs text-gray-600 space-y-1">
                            {selectedMethodInfo.pros.map((pro, index) => (
                                <li key={index} className="flex items-start gap-1">
                                    <span className="text-green-600">•</span>
                                    <span>{pro}</span>
                                </li>
                            ))}
                        </ul>
                    </div>

                    <div>
                        <h5 className="text-xs font-semibold text-orange-700 mb-1">⚠️ デメリット</h5>
                        <ul className="text-xs text-gray-600 space-y-1">
                            {selectedMethodInfo.cons.map((con, index) => (
                                <li key={index} className="flex items-start gap-1">
                                    <span className="text-orange-600">•</span>
                                    <span>{con}</span>
                                </li>
                            ))}
                        </ul>
                    </div>
                </div>
            )}

            {/* 計算実行ボタン */}
            {onCalculate && (
                <div className="mt-4">
                    <button
                        onClick={onCalculate}
                        disabled={isCalculating}
                        className="w-full py-3 bg-blue-600 text-white font-medium rounded hover:bg-blue-700 disabled:bg-gray-400 disabled:cursor-not-allowed transition-colors"
                    >
                        {isCalculating ? (
                            <span className="flex items-center justify-center gap-2">
                                <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                                計算中...
                            </span>
                        ) : (
                            <span className="flex items-center justify-center gap-2">
                                <Calculator className="w-4 h-4" />
                                {selectedMethodInfo?.name}で計算
                            </span>
                        )}
                    </button>
                </div>
            )}

            {/* ヒント */}
            <div className="mt-4 p-3 bg-blue-50 border border-blue-200 rounded text-xs text-blue-800">
                <p className="font-semibold mb-1">💡 推奨設定</p>
                <p>
                    通常はPostGIS計算を使用してください。
                    {CALCULATION_METHODS.find(m => m.id === 'manifold')?.available && (
                        <>Manifold-3Dは結果の検証用として併用できます。</>
                    )}
                </p>
            </div>
        </div>
    );
};

export default CalculationMethodSelector;
