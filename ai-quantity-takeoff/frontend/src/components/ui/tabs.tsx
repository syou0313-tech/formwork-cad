/**
 * Tabsコンポーネント（シンプル実装）
 */

import React, { createContext, useContext, useState } from 'react';

interface TabsContextType {
    value: string;
    onValueChange: (value: string) => void;
}

const TabsContext = createContext<TabsContextType | undefined>(undefined);

export function Tabs({
    value,
    onValueChange,
    children
}: {
    value: string;
    onValueChange: (value: string) => void;
    children: React.ReactNode;
}) {
    return (
        <TabsContext.Provider value={{ value, onValueChange }}>
            <div className="tabs">{children}</div>
        </TabsContext.Provider>
    );
}

export function TabsList({ children, className = '' }: { children: React.ReactNode; className?: string }) {
    return (
        <div className={`flex border-b ${className}`}>
            {children}
        </div>
    );
}

export function TabsTrigger({
    value,
    children,
    className = ''
}: {
    value: string;
    children: React.ReactNode;
    className?: string;
}) {
    const context = useContext(TabsContext);
    if (!context) throw new Error('TabsTrigger must be used within Tabs');

    const isActive = context.value === value;

    return (
        <button
            onClick={() => context.onValueChange(value)}
            className={`
        px-4 py-2 font-medium transition-colors
        ${isActive
                    ? 'border-b-2 border-blue-600 text-blue-600'
                    : 'text-gray-600 hover:text-gray-900'
                }
        ${className}
      `}
        >
            {children}
        </button>
    );
}

export function TabsContent({
    value,
    children,
    className = ''
}: {
    value: string;
    children: React.ReactNode;
    className?: string;
}) {
    const context = useContext(TabsContext);
    if (!context) throw new Error('TabsContent must be used within Tabs');

    if (context.value !== value) return null;

    return <div className={className}>{children}</div>;
}
