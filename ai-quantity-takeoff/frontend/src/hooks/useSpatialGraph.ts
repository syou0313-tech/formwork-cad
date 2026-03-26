
import { useState, useEffect, useCallback } from 'react';

// API Base URL
// API Base URL
const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

export interface SpatialNode {
    id: string;
    x: number;
    y: number;
    z: number;
    is_fixed: boolean;
    floor?: string | null;
}

export interface SpatialEdge {
    id: string;
    start_node_id: string;
    end_node_id: string;
    type: string;
    properties: Record<string, any>;
}

interface GraphData {
    nodes: SpatialNode[];
    edges: SpatialEdge[];
}

export function useSpatialGraph(projectId: string | null) {
    const [graphData, setGraphData] = useState<GraphData>({ nodes: [], edges: [] });
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    // Fetch Graph Data
    const fetchGraph = useCallback(async () => {
        if (!projectId) return;

        setIsLoading(true);
        try {
            // Updated endpoint to match backend: /api/projects/{id}/graph
            const res = await fetch(`${API_BASE}/api/projects/${projectId}/graph`);
            if (!res.ok) throw new Error(`Failed to fetch spatial graph: ${res.statusText}`);

            const data = await res.json();
            setGraphData(data);
            setError(null);
            console.log('📊 Graph Data Loaded:', data);
        } catch (err: any) {
            setError(err.message);
            console.error('Error fetching graph:', err);
        } finally {
            setIsLoading(false);
        }
    }, [projectId]);

    // Initial Fetch
    useEffect(() => {
        fetchGraph();
    }, [fetchGraph]);

    // Move Node Action (Optimistic UI Update)
    const moveNode = async (nodeId: string, x: number, y: number, z: number) => {
        // Optimistic Update (Local State)
        const previousData = { ...graphData };

        setGraphData(prev => ({
            ...prev,
            nodes: prev.nodes.map(n => n.id === nodeId ? { ...n, x, y, z } : n)
        }));

        try {
            // Updated endpoint: /api/nodes/{node_id}/move
            const res = await fetch(`${API_BASE}/api/nodes/${nodeId}/move`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ x, y, z })
            });

            if (!res.ok) {
                throw new Error(`Move failed: ${res.statusText}`);
            }

            const updatedNode: SpatialNode = await res.json();

            // Confirm update with server response (Consistency Check)
            setGraphData(prev => ({
                ...prev,
                nodes: prev.nodes.map(n => n.id === nodeId ? updatedNode : n)
            }));

        } catch (err) {
            console.error('Move failed, reverting optimistic update:', err);
            // Revert on error
            setGraphData(previousData);
            // Optionally trigger re-fetch to ensure sync
            // fetchGraph(); 
        }
    };

    return {
        graphData,
        isLoading,
        error,
        fetchGraph,
        moveNode
    };
}
