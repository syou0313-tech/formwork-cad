'use client';

import React, { useState, useEffect, useRef } from 'react';
import dynamic from 'next/dynamic';
import { Loader2, Save, Download, ArrowLeft, Upload } from 'lucide-react';
import { useRouter } from 'next/navigation';
import EstimationPanel, { EstimationPanelRef } from '@/components/EstimationPanel';
import { createClient } from '@/utils/supabase/client';

// Dynamic import to avoid SSR issues with Fabric.js
const FabricCanvas = dynamic(
    () => import('@/components/FabricCanvas'),
    {
        ssr: false,
        loading: () => (
            <div className="flex items-center justify-center h-screen bg-gray-900">
                <div className="text-center">
                    <Loader2 className="w-12 h-12 text-blue-500 animate-spin mx-auto mb-4" />
                    <p className="text-white text-lg">Loading CAD Engine...</p>
                </div>
            </div>
        )
    }
);

export default function CADEditorPage() {
    const router = useRouter();
    const [imageUrl, setImageUrl] = useState('');
    const [annotations, setAnnotations] = useState<any[]>([]);
    const [loading, setLoading] = useState(false);
    const [projectId] = useState('00000000-0000-0000-0000-000000000001'); // Default project ID
    const [saving, setSaving] = useState(false);
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const fileInputRef = useRef<HTMLInputElement>(null);

    const [uploading, setUploading] = useState(false);

    // Upload file to Supabase Storage
    const uploadToStorage = async (file: File): Promise<string> => {
        const supabase = createClient();

        // Generate unique filename
        const fileExt = file.name.split('.').pop();
        const fileName = `${Date.now()}_${Math.random().toString(36).substring(7)}.${fileExt}`;
        const filePath = `${fileName}`;

        // Upload to Supabase Storage
        const { data, error } = await supabase.storage
            .from('blueprints')
            .upload(filePath, file, {
                cacheControl: '3600',
                upsert: false
            });

        if (error) {
            console.error('Upload error:', error);
            throw new Error(`アップロードに失敗しました: ${error.message}`);
        }

        // Get public URL
        const { data: { publicUrl } } = supabase.storage
            .from('blueprints')
            .getPublicUrl(filePath);

        return publicUrl;
    };

    // Save drawing info to database
    const saveToDatabase = async (filename: string, storageUrl: string) => {
        const supabase = createClient();
        const projectId = '00000000-0000-0000-0000-000000000001'; // Demo project ID

        const { data, error } = await supabase
            .from('drawings')
            .insert({
                project_id: projectId,
                filename: filename,
                storage_path: storageUrl,
                scale: 1.0
            })
            .select()
            .single();

        if (error) {
            console.error('Database save error:', error);
            throw new Error(`データベース保存に失敗しました: ${error.message}`);
        }

        return data;
    };

    // Load latest drawing on page load
    useEffect(() => {
        const loadLatestDrawing = async () => {
            try {
                const supabase = createClient();
                const projectId = '00000000-0000-0000-0000-000000000001';

                const { data, error } = await supabase
                    .from('drawings')
                    .select('*')
                    .eq('project_id', projectId)
                    .order('created_at', { ascending: false })
                    .limit(1)
                    .maybeSingle(); // Use maybeSingle() instead of single() to avoid error when no data

                if (data && !error) {
                    setImageUrl(data.storage_path);
                    console.log('✅ Loaded latest drawing:', data.filename);
                } else if (error) {
                    console.error('Failed to load drawing:', error);
                } else {
                    console.log('ℹ️ No drawings found for this project');
                }
            } catch (error) {
                console.error('Error loading drawing:', error);
            }
        };

        loadLatestDrawing();
    }, []);

    // Handle file selection
    const handleFileSelect = async (event: React.ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file) return;

        // Validate file type
        const validTypes = ['image/png', 'image/jpeg', 'image/jpg'];
        if (!validTypes.includes(file.type)) {
            alert('PNG, JPG, JPEG形式の画像のみアップロードできます');
            return;
        }

        // Validate file size (max 10MB)
        const maxSize = 10 * 1024 * 1024; // 10MB
        if (file.size > maxSize) {
            alert('ファイルサイズは10MB以下にしてください');
            return;
        }

        setSelectedFile(file);
        setLoading(true);

        try {
            // First, show preview using Data URL
            const reader = new FileReader();
            reader.onload = async (e) => {
                const dataUrl = e.target?.result as string;
                setImageUrl(dataUrl);
                setLoading(false);

                // Then upload to Supabase Storage in background
                setUploading(true);
                try {
                    const publicUrl = await uploadToStorage(file);
                    console.log('✅ Uploaded to Supabase Storage:', publicUrl);

                    // Save to database
                    const drawing = await saveToDatabase(file.name, publicUrl);
                    console.log('✅ Saved to database:', drawing);

                    // Update image URL to use Supabase URL
                    setImageUrl(publicUrl);
                    setUploading(false);

                    alert(`図面のアップロードが完了しました！\nファイル名: ${file.name}\nID: ${drawing.id}`);
                } catch (uploadError: any) {
                    console.error('Upload failed:', uploadError);
                    setUploading(false);
                    alert(uploadError.message || 'アップロードに失敗しました');
                }
            };
            reader.onerror = () => {
                alert('ファイルの読み込みに失敗しました');
                setLoading(false);
            };
            reader.readAsDataURL(file);
        } catch (error) {
            console.error('Error:', error);
            setLoading(false);
            alert('エラーが発生しました');
        }
    };

    // Trigger file input click
    const handleUploadClick = () => {
        fileInputRef.current?.click();
    };

    const handleAnnotationUpdate = async (id: string, newPoints: number[]) => {
        // Update local state immediately for smooth UX
        setAnnotations(prev =>
            prev.map(ann => ann.id === id ? { ...ann, points: newPoints } : ann)
        );

        // Send feedback to backend (debounced in production)
        try {
            await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085'}/api/feedback`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    annotation_id: id,
                    action: 'update',
                    new_points: newPoints,
                    timestamp: new Date().toISOString()
                })
            });
        } catch (error) {
            console.error('Failed to send feedback:', error);
        }
    };

    const handleSave = async () => {
        setSaving(true);
        try {
            // Save annotations to backend
            await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085'}/api/annotations/save`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ annotations })
            });

            alert('保存しました！');
        } catch (error) {
            console.error('Save failed:', error);
            alert('保存に失敗しました');
        } finally {
            setSaving(false);
        }
    };

    const handleExport = async () => {
        try {
            // Prepare payload matching backend ExportRequest schema
            const payload = {
                project_name: "Demo Project",
                annotations: annotations.map(ann => ({
                    id: ann.id || 'unknown',
                    label: ann.label || 'No Label',
                    type: ann.type || 'unknown',
                    confidence: ann.confidence,
                    // Map Fabric fields to backend schema
                    left: ann.points && ann.type === 'rectangle' ? ann.points[0] : 0,
                    top: ann.points && ann.type === 'rectangle' ? ann.points[1] : 0,
                    width: ann.points && ann.type === 'rectangle' ? ann.points[2] : 0,
                    height: ann.points && ann.type === 'rectangle' ? ann.points[3] : 0,
                    scaleX: 1, // Normalized in current logic
                    scaleY: 1  // Normalized in current logic
                }))
            };

            const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085'}/api/export/preview`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(payload),
            });

            if (!response.ok) {
                throw new Error('Export failed');
            }

            // Handle blob download
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'estimation_preview.xlsx';
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);

        } catch (error) {
            console.error('Export error:', error);
            alert('エクスポートに失敗しました');
        }
    };

    // State for canvas dimensions
    const [canvasDims, setCanvasDims] = useState({ width: 0, height: 0 });
    const PANEL_WIDTH = 350;

    // Shared selection state for Bidirectional Interaction
    const [selectedId, setSelectedId] = useState<string | null>(null);

    // Ref for Auto-Quantification
    const estimationPanelRef = useRef<EstimationPanelRef>(null);

    // Auto-Quantification Handler
    const handleMeasure = (id: string, measurements: { area: number; unit: string }) => {
        // Link logic: The annotation ID matches the Estimation Item's source_id
        if (estimationPanelRef.current) {
            estimationPanelRef.current.updateItemBySourceId(id, { quantity: measurements.area });
        }
    };

    // Estimation Item Added Handler
    const handleEstimationAdded = () => {
        // Refresh EstimationPanel when a new item is added
        if (estimationPanelRef.current) {
            // Force reload by calling the internal loadItems method
            // Since EstimationPanel doesn't expose a refresh method, we'll trigger a re-render
            setSelectedId(null); // Reset selection to trigger update
        }
    };

    useEffect(() => {
        // Initial sizing
        setCanvasDims({
            width: window.innerWidth - PANEL_WIDTH,
            height: window.innerHeight
        });

        const handleResize = () => {
            setCanvasDims({
                width: window.innerWidth - PANEL_WIDTH,
                height: window.innerHeight
            });
        };

        window.addEventListener('resize', handleResize);
        return () => window.removeEventListener('resize', handleResize);
    }, []);

    if (loading) {
        return (
            <div className="flex items-center justify-center h-screen bg-gray-900">
                <div className="text-center">
                    <Loader2 className="w-12 h-12 text-blue-500 animate-spin mx-auto mb-4" />
                    <p className="text-white text-lg">Loading blueprint...</p>
                </div>
            </div>
        );
    }

    return (
        <div className="flex h-screen overflow-hidden bg-gray-900">
            {/* Main Canvas Area */}
            <div className="flex-1 relative h-full">
                {/* Top Action Bar */}
                <div className="absolute top-4 left-1/2 transform -translate-x-1/2 z-20 bg-white px-6 py-3 rounded-lg shadow-xl border border-gray-200 flex items-center gap-4">
                    <button
                        onClick={() => router.push('/')}
                        className="flex items-center gap-2 px-4 py-2 bg-gray-100 hover:bg-gray-200 rounded transition-colors"
                    >
                        <ArrowLeft className="w-4 h-4" />
                        <span>戻る</span>
                    </button>

                    <div className="w-px h-8 bg-gray-300"></div>

                    {/* Upload Button */}
                    <button
                        onClick={handleUploadClick}
                        className="flex items-center gap-2 px-4 py-2 bg-purple-600 hover:bg-purple-700 text-white rounded transition-colors"
                    >
                        <Upload className="w-4 h-4" />
                        <span>図面アップロード</span>
                    </button>

                    {/* Hidden File Input */}
                    <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/png,image/jpeg,image/jpg"
                        onChange={handleFileSelect}
                        className="hidden"
                    />

                    <div className="w-px h-8 bg-gray-300"></div>

                    <button
                        onClick={handleSave}
                        disabled={saving}
                        className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded transition-colors disabled:opacity-50"
                    >
                        {saving ? (
                            <Loader2 className="w-4 h-4 animate-spin" />
                        ) : (
                            <Save className="w-4 h-4" />
                        )}
                        <span>保存</span>
                    </button>

                    <button
                        onClick={handleExport}
                        className="flex items-center gap-2 px-4 py-2 bg-green-600 hover:bg-green-700 text-white rounded transition-colors"
                    >
                        <Download className="w-4 h-4" />
                        <span>エクスポート</span>
                    </button>
                </div>

                {/* CAD Canvas */}
                <FabricCanvas
                    imageUrl={imageUrl}
                    annotations={annotations}
                    onAnnotationUpdate={handleAnnotationUpdate}
                    onAnnotationAdd={(ann: any) => setAnnotations(prev => [...prev, ann])}
                    onAnnotationDelete={(id: string) => setAnnotations(prev => prev.filter(a => a.id !== id))}
                    selectedId={selectedId}
                    onSelect={setSelectedId}
                    onMeasure={handleMeasure}
                    projectId={projectId}
                    onEstimationAdded={handleEstimationAdded}
                    width={canvasDims.width}
                    height={canvasDims.height}
                />
            </div>

            {/* Right Side Panel */}
            <div className="w-[350px] flex-shrink-0 h-full">
                {/* Use a fixed ID for now, in future pass dynamic ID from route/state */}
                <EstimationPanel
                    ref={estimationPanelRef}
                    projectId="00000000-0000-0000-0000-000000000001"
                    selectedItemId={selectedId}
                    onItemSelect={setSelectedId}
                />
            </div>
        </div>
    );
}
