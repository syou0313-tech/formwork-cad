/**
 * UI Panel Manager Hook
 * パネルの排他制御とトグル動作を管理
 */

import { useState, useEffect } from 'react';

interface PanelState {
    showPageSelector: boolean;
    showScaleCalibration: boolean;
    showLayerManager: boolean;
    showDrawingSelector: boolean;
    showSettings: boolean;
    showSummary: boolean;
    showMeasurement: boolean;
    showHistory: boolean;
    showVoiceCommand: boolean;
}

export const usePanelManager = () => {
    const [panelState, setPanelState] = useState<PanelState>({
        showPageSelector: false,
        showScaleCalibration: false,
        showLayerManager: false,
        showDrawingSelector: false,
        showSettings: false,
        showSummary: false,
        showMeasurement: false,
        showHistory: false,
        showVoiceCommand: false
    });

    // 全てのパネルを閉じる
    const closeAllPanels = () => {
        setPanelState({
            showPageSelector: false,
            showScaleCalibration: false,
            showLayerManager: false,
            showDrawingSelector: false,
            showSettings: false,
            showSummary: false,
            showMeasurement: false,
            showHistory: false,
            showVoiceCommand: false
        });
    };

    // パネルを開く(排他制御+トグル)
    const openPanel = (panelName: keyof PanelState) => {
        // 同じパネルが既に開いている場合はトグル(閉じる)
        if (panelState[panelName]) {
            closeAllPanels();
            return;
        }

        // 全てのパネルを閉じてから、指定されたパネルを開く
        setPanelState({
            showPageSelector: false,
            showScaleCalibration: false,
            showLayerManager: false,
            showDrawingSelector: false,
            showSettings: false,
            showSummary: false,
            showMeasurement: false,
            showHistory: false,
            showVoiceCommand: false,
            [panelName]: true
        });
    };

    // ESCキーで全てのパネルを閉じる
    useEffect(() => {
        const handleEscape = (e: KeyboardEvent) => {
            if (e.key === 'Escape') {
                closeAllPanels();
            }
        };
        window.addEventListener('keydown', handleEscape);
        return () => window.removeEventListener('keydown', handleEscape);
    }, []);

    return {
        ...panelState,
        closeAllPanels,
        openPanel,
        setShowPageSelector: (show: boolean) => setPanelState(prev => ({ ...prev, showPageSelector: show })),
        setShowScaleCalibration: (show: boolean) => setPanelState(prev => ({ ...prev, showScaleCalibration: show })),
        setShowLayerManager: (show: boolean) => setPanelState(prev => ({ ...prev, showLayerManager: show })),
        setShowDrawingSelector: (show: boolean) => setPanelState(prev => ({ ...prev, showDrawingSelector: show })),
        setShowSettings: (show: boolean) => setPanelState(prev => ({ ...prev, showSettings: show })),
        setShowSummary: (show: boolean) => setPanelState(prev => ({ ...prev, showSummary: show })),
        setShowMeasurement: (show: boolean) => setPanelState(prev => ({ ...prev, showMeasurement: show })),
        setShowHistory: (show: boolean) => setPanelState(prev => ({ ...prev, showHistory: show })),
        setShowVoiceCommand: (show: boolean) => setPanelState(prev => ({ ...prev, showVoiceCommand: show }))
    };
};
