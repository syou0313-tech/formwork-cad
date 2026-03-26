import React, { useEffect, useState } from 'react';
import { CheckCircle, AlertTriangle, RefreshCw, Loader2, Maximize } from 'lucide-react';

interface IntegrityStats {
    columns: number;
    beams: number;
    walls: number;
    slabs: number;
    stairs: number;
    total: number;
}


interface IntegrityMonitorProps {
    canvasObjectCount: number;
    isCanvasLoaded: boolean;
    onFitView?: () => void;
    onInspect?: () => void;
}

const IntegrityMonitor: React.FC<IntegrityMonitorProps> = ({ canvasObjectCount, isCanvasLoaded, onFitView, onInspect }) => {
    const [projectId, setProjectId] = useState<string | null>(null);

    useEffect(() => {
        // Basic URL parsing for Project ID: /projects/[uuid]
        const parts = window.location.pathname.split('/');
        const projectsIndex = parts.indexOf('projects');
        if (projectsIndex !== -1 && parts[projectsIndex + 1]) {
            setProjectId(parts[projectsIndex + 1]);
        }
    }, []);

    const [dbStats, setDbStats] = useState<IntegrityStats | null>(null);
    const [loading, setLoading] = useState<boolean>(true);
    const [error, setError] = useState<string | null>(null);

    const fetchStats = async () => {
        if (!projectId) return;
        try {
            setLoading(true);
            const apiUrl = `http://localhost:8000/api/spatial/projects/${projectId}/stats`;
            const response = await fetch(apiUrl);
            if (!response.ok) throw new Error("Failed to fetch stats");
            const data = await response.json();
            setDbStats(data);
            setError(null);
        } catch (err) {
            setError("Conn Error");
            console.error(err);
        } finally {
            setLoading(false);
        }
    };

    // Poll every 5 seconds
    useEffect(() => {
        if (projectId) {
            fetchStats();
            const interval = setInterval(fetchStats, 5000);
            return () => clearInterval(interval);
        }
    }, [projectId]);

    if (!dbStats) return null;

    const isSynced = dbStats.total === canvasObjectCount;

    // Status Logic
    let statusColor = '#22c55e'; // Green-500
    let statusIcon = <CheckCircle size={16} />;
    let statusText = "SYNCED";

    if (!isCanvasLoaded) {
        statusColor = '#f97316'; // Orange-500
        statusIcon = <Loader2 size={16} className="animate-spin" />;
        statusText = "LOADING";
    } else if (!isSynced) {
        statusColor = '#ef4444'; // Red-500
        statusIcon = <AlertTriangle size={16} />;
        statusText = "SYNC ERROR";
    }

    return (
        <div style={{
            position: 'absolute',
            bottom: '16px',
            right: '16px',
            padding: '12px 16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
            backgroundColor: 'rgba(255, 255, 255, 0.95)',
            backdropFilter: 'blur(4px)',
            zIndex: 1000,
            borderRadius: '8px',
            boxShadow: '0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06)',
            border: `1px solid ${statusColor}`,
            borderLeft: `4px solid ${statusColor}`,
            fontFamily: 'ui-sans-serif, system-ui, sans-serif',
            fontSize: '12px',
            color: '#374151'
        }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: statusColor, fontWeight: 'bold' }}>
                    {statusIcon}
                    <span>{statusText}</span>
                </div>
                <div style={{ display: 'flex', gap: '8px' }}>
                    <div
                        onClick={onFitView}
                        style={{ cursor: 'pointer', color: '#6b7280', display: 'flex', alignItems: 'center' }}
                        title="Fit View"
                    >
                        <Maximize size={14} />
                    </div>
                    {onInspect && (
                        <div
                            onClick={onInspect}
                            style={{ cursor: 'pointer', color: '#6b7280', display: 'flex', alignItems: 'center' }}
                            title="Inspect Canvas"
                        >
                            <span style={{ fontSize: '10px', border: '1px solid #ccc', padding: '0 4px', borderRadius: '4px' }}>BUG?</span>
                        </div>
                    )}
                    <div
                        onClick={fetchStats}
                        style={{ cursor: 'pointer', color: '#9ca3af', display: 'flex', alignItems: 'center' }}
                        title="Force Refresh"
                    >
                        <RefreshCw size={14} />
                    </div>
                </div>
            </div>

            <div style={{ fontWeight: 500 }}>
                DB: <span style={{ fontSize: '14px' }}>{dbStats.total}</span> / Canvas: <span style={{ fontSize: '14px' }}>{canvasObjectCount}</span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '4px 12px', color: '#6b7280' }}>
                <div>Cols: {dbStats.columns}</div>
                <div>Walls: {dbStats.walls}</div>
                <div>Beams: {dbStats.beams}</div>
                <div>Slabs: {dbStats.slabs}</div>
            </div>

            <div style={{ borderTop: '1px solid #e5e7eb', marginTop: '4px', paddingTop: '4px', fontSize: '10px', color: '#9ca3af' }}>
                Scale: 1m = 100px (Canvas)
            </div>
        </div>
    );
};

export default IntegrityMonitor;
