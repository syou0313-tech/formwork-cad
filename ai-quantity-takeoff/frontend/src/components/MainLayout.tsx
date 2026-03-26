/**
 * メインレイアウトコンポーネント
 * 
 * ValidationPanelとZoneQuantitiesPanelを統合
 */

import React, { useState } from 'react';
import ValidationPanel from './ValidationPanel';
import ZoneQuantitiesPanel from './ZoneQuantitiesPanel';
import { Tabs, TabsContent, TabsList, TabsTrigger } from './ui/tabs';

interface MainLayoutProps {
    projectId: string;
}

export default function MainLayout({ projectId }: MainLayoutProps) {
    const [activeTab, setActiveTab] = useState('validation');

    return (
        <div className="h-screen flex flex-col">
            {/* ヘッダー */}
            <header className="bg-white border-b px-4 py-3">
                <h1 className="text-xl font-bold">AI Quantity Takeoff System</h1>
                <p className="text-sm text-gray-600">Neuro-Symbolic AI積算システム</p>
            </header>

            {/* メインコンテンツ */}
            <div className="flex-1 flex">
                {/* CADエディタエリア */}
                <div className="flex-1 bg-gray-100">
                    {/* ここにFabricCanvasなどのCADエディタを配置 */}
                    <div className="h-full flex items-center justify-center text-gray-400">
                        CAD Editor Area
                    </div>
                </div>

                {/* サイドパネル */}
                <div className="w-96 bg-white border-l overflow-y-auto">
                    <Tabs value={activeTab} onValueChange={setActiveTab}>
                        <TabsList className="w-full">
                            <TabsTrigger value="validation" className="flex-1">
                                検証
                            </TabsTrigger>
                            <TabsTrigger value="zones" className="flex-1">
                                区画別積算
                            </TabsTrigger>
                        </TabsList>

                        <TabsContent value="validation" className="p-4">
                            <ValidationPanel projectId={projectId} />
                        </TabsContent>

                        <TabsContent value="zones" className="p-4">
                            <ZoneQuantitiesPanel projectId={projectId} />
                        </TabsContent>
                    </Tabs>
                </div>
            </div>

            {/* フッター */}
            <footer className="bg-white border-t px-4 py-2 text-sm text-gray-600">
                <div className="flex justify-between">
                    <span>Phase 1-3 完了 | Neuro-Symbolic AI</span>
                    <span>Project ID: {projectId}</span>
                </div>
            </footer>
        </div>
    );
}
