import React from 'react';

interface ProgressBarProps {
    progress: number; // 0-100
    message?: string;
}

export default function ProgressBar({ progress, message }: ProgressBarProps) {
    return (
        <div className="w-full">
            <div className="flex justify-between mb-1">
                <span className="text-sm text-gray-600">{message || '処理中...'}</span>
                <span className="text-sm text-gray-600">{progress}%</span>
            </div>
            <div className="w-full bg-gray-200 rounded-full h-2">
                <div
                    className="bg-blue-600 h-2 rounded-full transition-all duration-300"
                    style={{ width: `${progress}%` }}
                />
            </div>
        </div>
    );
}
