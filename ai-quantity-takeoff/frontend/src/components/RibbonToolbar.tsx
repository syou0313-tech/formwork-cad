/**
 * RibbonToolbar - 上部ツールバー(リボン形式)
 * 
 * 機能:
 * - 図面アップロード
 * - 保存
 * - エクスポート
 * - 図面選択
 * - ページ選択
 * - スケール校正
 * - レイヤー管理
 * - 設定
 */

'use client';

import React, { useState } from 'react';
import {
    Upload,
    Save,
    Download,
    FileText,
    Layers,
    Ruler,
    Settings,
    ChevronDown,
    Calculator,
    Box, // 3D Icon
    Book, // Master Icon
    Share2, // Graph Icon
} from 'lucide-react';

import { ViewMode } from '@/types/3d';

interface RibbonToolbarProps {
    projectId: string;
    onSave?: () => void;
    onExport?: () => void;
    onUpload?: () => void;
    onOpenDrawingSelector?: () => void;
    onOpenPageSelector?: () => void;
    onOpenScaleCalibration?: () => void;
    onOpenLayerManager?: () => void;
    onOpenSettings?: () => void;
    onOpenSummary?: () => void;
    onOpenMemberMaster?: () => void;
    viewMode?: ViewMode;
    onViewModeChange?: (mode: ViewMode) => void;
    isGraphMode?: boolean;
    onGraphModeChange?: (enabled: boolean) => void;
}

interface ToolButton {
    id: string;
    label: string;
    icon: React.ReactNode;
    onClick?: () => void;
    dropdown?: DropdownItem[];
    isActive?: boolean;
}

interface DropdownItem {
    label: string;
    onClick: () => void;
}

export const RibbonToolbar: React.FC<RibbonToolbarProps> = ({
    projectId,
    onSave,
    onExport,
    onUpload,
    onOpenDrawingSelector,
    onOpenPageSelector,
    onOpenScaleCalibration,
    onOpenLayerManager,
    onOpenSettings,
    onOpenSummary,
    onOpenMemberMaster,
    viewMode = '2d',
    onViewModeChange,
    isGraphMode = false,
    onGraphModeChange,
}) => {
    const [activeDropdown, setActiveDropdown] = useState<string | null>(null);

    // ツールボタンの定義
    const tools: ToolButton[] = [
        {
            id: 'upload',
            label: 'アップロード',
            icon: <Upload className="w-5 h-5" />,
            onClick: onUpload,
        },
        {
            id: 'save',
            label: '保存',
            icon: <Save className="w-5 h-5" />,
            onClick: onSave,
        },
        {
            id: 'summary',
            label: '積算',
            icon: <Calculator className="w-5 h-5" />,
            onClick: onOpenSummary,
        },
        {
            id: 'master',
            label: 'マスター',
            icon: <Book className="w-5 h-5" />,
            onClick: onOpenMemberMaster,
        },
        {
            id: 'view-mode',
            label: viewMode === '2d' ? '3D表示' : '2D表示',
            icon: <Box className={`w-5 h-5 ${viewMode === '3d' ? 'text-blue-600' : ''}`} />,
            onClick: () => onViewModeChange?.(viewMode === '2d' ? '3d' : '2d'),
        },
        {
            id: 'graph-mode',
            label: 'グラフ',
            icon: <Share2 className={`w-5 h-5 ${isGraphMode ? 'text-green-600' : ''}`} />,
            onClick: () => onGraphModeChange?.(!isGraphMode),
            isActive: isGraphMode,
        },
        {
            id: 'export',
            label: 'エクスポート',
            icon: <Download className="w-5 h-5" />,
            dropdown: [
                {
                    label: 'PDF出力',
                    onClick: () => {
                        console.log('PDF export');
                        onExport?.();
                    },
                },
                {
                    label: 'Excel出力',
                    onClick: () => {
                        console.log('Excel export');
                        onExport?.();
                    },
                },
                {
                    label: 'JACIC形式',
                    onClick: () => {
                        console.log('JACIC export');
                        onExport?.();
                    },
                },
            ],
        },
        {
            id: 'drawing',
            label: '図面選択',
            icon: <FileText className="w-5 h-5" />,
            onClick: onOpenDrawingSelector,
        },
        {
            id: 'page',
            label: 'ページ',
            icon: <FileText className="w-5 h-5" />,
            onClick: onOpenPageSelector,
        },
        {
            id: 'scale',
            label: 'スケール',
            icon: <Ruler className="w-5 h-5" />,
            onClick: onOpenScaleCalibration,
        },
        {
            id: 'layers',
            label: 'レイヤー',
            icon: <Layers className="w-5 h-5" />,
            onClick: onOpenLayerManager,
        },
        {
            id: 'settings',
            label: '設定',
            icon: <Settings className="w-5 h-5" />,
            onClick: onOpenSettings,
        },
    ];

    // ドロップダウンのトグル
    const toggleDropdown = (toolId: string) => {
        setActiveDropdown(prev => (prev === toolId ? null : toolId));
    };

    // ドロップダウン外クリックで閉じる
    React.useEffect(() => {
        const handleClickOutside = () => setActiveDropdown(null);
        if (activeDropdown) {
            document.addEventListener('click', handleClickOutside);
            return () => document.removeEventListener('click', handleClickOutside);
        }
    }, [activeDropdown]);

    return (
        <div className="h-16 bg-white border-b border-gray-200 flex items-center px-4 gap-2">
            {/* プロジェクト名 */}
            <div className="mr-4 pr-4 border-r border-gray-300">
                <h1 className="text-sm font-semibold text-gray-700">型枠積算CAD</h1>
                <p className="text-xs text-gray-500">プロジェクト: {projectId.slice(0, 8)}</p>
            </div>

            {/* ツールボタン */}
            <div className="flex items-center gap-1">
                {tools.map(tool => (
                    <div key={tool.id} className="relative">
                        <button
                            onClick={(e) => {
                                e.stopPropagation();
                                if (tool.dropdown) {
                                    toggleDropdown(tool.id);
                                } else {
                                    tool.onClick?.();
                                }
                            }}
                            className={`flex flex-col items-center justify-center px-3 py-2 rounded transition-colors group ${tool.isActive ? 'bg-blue-50 border border-blue-200' : 'hover:bg-gray-100'
                                }`}
                            title={tool.label}
                        >
                            <div className={`text-gray-700 group-hover:text-blue-600 ${tool.isActive ? 'text-blue-600' : ''}`}>
                                {tool.icon}
                            </div>
                            <span className="text-xs text-gray-600 mt-1">{tool.label}</span>
                            {tool.dropdown && (
                                <ChevronDown className="w-3 h-3 text-gray-400 absolute top-1 right-1" />
                            )}
                        </button>

                        {/* ドロップダウンメニュー */}
                        {tool.dropdown && activeDropdown === tool.id && (
                            <div className="absolute top-full left-0 mt-1 bg-white border border-gray-200 rounded shadow-lg z-50 min-w-[150px]">
                                {tool.dropdown.map((item, index) => (
                                    <button
                                        key={index}
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            item.onClick();
                                            setActiveDropdown(null);
                                        }}
                                        className="w-full text-left px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 first:rounded-t last:rounded-b"
                                    >
                                        {item.label}
                                    </button>
                                ))}
                            </div>
                        )}
                    </div>
                ))}
            </div>

            {/* 右側の余白 */}
            <div className="flex-1" />

            {/* ヘルプ・ユーザーメニュー(将来的に追加) */}
            <div className="flex items-center gap-2">
                <button className="px-3 py-1.5 text-sm text-gray-600 hover:text-gray-800 hover:bg-gray-100 rounded">
                    ヘルプ
                </button>
            </div>
        </div>
    );
};

export default RibbonToolbar;
