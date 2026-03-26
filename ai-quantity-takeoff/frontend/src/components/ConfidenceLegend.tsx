/**
 * Confidence Scoreレジェンドコンポーネント
 * AI認識の信頼度を色分けで表示する凡例
 */

import React from 'react';
import { CONFIDENCE_LEGEND } from '@/utils/confidenceUtils';

interface ConfidenceLegendProps {
    className?: string;
}

export default function ConfidenceLegend({ className = '' }: ConfidenceLegendProps) {
    return (
        <div className={`confidence-legend ${className}`}>
            <h4 className="text-sm font-semibold mb-2">🎯 AI認識信頼度</h4>

            <div className="space-y-2">
                {CONFIDENCE_LEGEND.map((item) => (
                    <div key={item.level} className="flex items-start gap-2">
                        {/* 色インジケーター */}
                        <div
                            className="w-4 h-4 rounded mt-0.5 flex-shrink-0"
                            style={{ backgroundColor: item.color }}
                        />

                        {/* 説明 */}
                        <div className="flex-1">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-sm">{item.label}</span>
                                <span className="text-xs text-gray-500">({item.range})</span>
                            </div>
                            <p className="text-xs text-gray-600 mt-0.5">{item.description}</p>
                        </div>
                    </div>
                ))}
            </div>

            {/* 使い方のヒント */}
            <div className="mt-3 pt-3 border-t border-gray-200">
                <p className="text-xs text-gray-500">
                    💡 <strong>ヒント:</strong> 赤色のオブジェクトは要確認です。
                    図面上でクリックして修正できます。
                </p>
            </div>
        </div>
    );
}
