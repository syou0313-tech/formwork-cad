'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

interface UsageStats {
    total_users: number;
    active_users_30d: number;
    total_projects: number;
    total_members: number;
    total_calculations: number;
    calculations_today: number;
}

interface UserItem {
    id: string;
    email: string;
    full_name: string | null;
    role: string;
    is_active: boolean;
    last_login_at: string | null;
    organization_name: string;
}

interface SystemSettings {
    access_token_expire_minutes: number;
    refresh_token_expire_days: number;
    ai_prompt_template: string;
    calculation_formula_notes: string;
}

interface AiConfigStatus {
    configured: boolean;
    source: string;          // "organization" | "environment" | "none"
    masked: string | null;
}

export default function AdminPage() {
    const router = useRouter();
    const [stats, setStats] = useState<UsageStats | null>(null);
    const [users, setUsers] = useState<UserItem[]>([]);
    const [settings, setSettings] = useState<SystemSettings | null>(null);
    const [aiPrompt, setAiPrompt] = useState('');
    const [activeTab, setActiveTab] = useState<'stats' | 'users' | 'settings' | 'master' | 'ai' | 'prices'>('ai');

    // 単価マスタ（2026-07-28 フェーズ1-5）
    type PriceRow = { item_key: string; label: string; unit: string; price: number | null };
    const [priceRows, setPriceRows] = useState<PriceRow[]>([]);
    const [priceDraft, setPriceDraft] = useState<Record<string, string>>({});
    const [savingPrices, setSavingPrices] = useState(false);
    const [priceMessage, setPriceMessage] = useState<string | null>(null);

    const loadPrices = async () => {
        try {
            const res = await fetch('/api/admin/unit-prices', { credentials: 'include' });
            if (!res.ok) return;
            const data = await res.json();
            setPriceRows(data.items ?? []);
            const draft: Record<string, string> = {};
            for (const it of data.items ?? []) draft[it.item_key] = it.price != null ? String(it.price) : '';
            setPriceDraft(draft);
        } catch { /* 取得失敗は表示のみ */ }
    };
    useEffect(() => { if (activeTab === 'prices') loadPrices(); }, [activeTab]);  // eslint-disable-line react-hooks/exhaustive-deps

    const savePrices = async () => {
        setSavingPrices(true);
        setPriceMessage(null);
        try {
            const items = priceRows.map(r => ({
                item_key: r.item_key,
                label: r.label,
                unit: r.unit,
                price: priceDraft[r.item_key] === '' || priceDraft[r.item_key] == null
                    ? null : parseFloat(priceDraft[r.item_key]),
            }));
            const bad = items.find(i => i.price != null && (Number.isNaN(i.price) || i.price < 0));
            if (bad) { setPriceMessage(`数値を確認してください: ${bad.item_key}`); return; }
            const res = await fetch('/api/admin/unit-prices', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ items }),
            });
            const data = await res.json();
            setPriceMessage(res.ok ? data.message : (data.detail || '保存に失敗しました'));
            if (res.ok) await loadPrices();
        } catch {
            setPriceMessage('保存に失敗しました');
        } finally {
            setSavingPrices(false);
        }
    };
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    // AI設定（Gemini APIキー）
    const [aiConfig, setAiConfig] = useState<AiConfigStatus | null>(null);
    const [apiKeyInput, setApiKeyInput] = useState('');
    const [savingKey, setSavingKey] = useState(false);
    const [testing, setTesting] = useState(false);
    const [keyMessage, setKeyMessage] = useState<{ ok: boolean; text: string } | null>(null);

    useEffect(() => {
        fetchData();
    }, []);

    const fetchData = async () => {
        try {
            setLoading(true);
            setError(null);

            // 統計情報取得
            const statsRes = await fetch('/api/admin/stats', { credentials: 'include' });
            if (statsRes.status === 403) {
                setError('管理者権限が必要です');
                return;
            }
            if (statsRes.ok) {
                setStats(await statsRes.json());
            }

            // ユーザー一覧取得
            const usersRes = await fetch('/api/admin/users', { credentials: 'include' });
            if (usersRes.ok) {
                setUsers(await usersRes.json());
            }

            // システム設定取得
            const settingsRes = await fetch('/api/admin/settings', { credentials: 'include' });
            if (settingsRes.ok) {
                setSettings(await settingsRes.json());
            }

            // AIプロンプト取得
            const aiRes = await fetch('/api/admin/ai-prompt', { credentials: 'include' });
            if (aiRes.ok) {
                const data = await aiRes.json();
                setAiPrompt(data.prompt);
            }

            // AI設定（Gemini APIキー）状態取得
            const cfgRes = await fetch('/api/admin/ai-config', { credentials: 'include' });
            if (cfgRes.ok) {
                setAiConfig(await cfgRes.json());
            }
        } catch {
            setError('データの取得に失敗しました');
        } finally {
            setLoading(false);
        }
    };

    const refreshAiConfig = async () => {
        const cfgRes = await fetch('/api/admin/ai-config', { credentials: 'include' });
        if (cfgRes.ok) setAiConfig(await cfgRes.json());
    };

    const handleSaveApiKey = async () => {
        if (!apiKeyInput.trim()) {
            setKeyMessage({ ok: false, text: 'APIキーを貼り付けてください。' });
            return;
        }
        setSavingKey(true);
        setKeyMessage(null);
        try {
            const res = await fetch('/api/admin/ai-config', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ api_key: apiKeyInput.trim() }),
            });
            const data = await res.json();
            if (res.ok) {
                setApiKeyInput('');
                await refreshAiConfig();
                setKeyMessage({ ok: true, text: 'APIキーを保存しました。「接続テスト」で確認できます。' });
            } else {
                setKeyMessage({ ok: false, text: data.detail || data.error?.message || '保存に失敗しました。' });
            }
        } catch {
            setKeyMessage({ ok: false, text: '保存に失敗しました。通信状況をご確認ください。' });
        } finally {
            setSavingKey(false);
        }
    };

    const handleTestApiKey = async () => {
        setTesting(true);
        setKeyMessage(null);
        try {
            const res = await fetch('/api/admin/ai-config/test', {
                method: 'POST',
                credentials: 'include',
            });
            const data = await res.json();
            setKeyMessage({ ok: data.success, text: data.message });
        } catch {
            setKeyMessage({ ok: false, text: '接続テストに失敗しました。' });
        } finally {
            setTesting(false);
        }
    };

    const handleDeleteApiKey = async () => {
        if (!confirm('登録済みのAPIキーを削除します。よろしいですか？')) return;
        try {
            await fetch('/api/admin/ai-config', { method: 'DELETE', credentials: 'include' });
            await refreshAiConfig();
            setKeyMessage({ ok: true, text: 'APIキーを削除しました。' });
        } catch {
            setKeyMessage({ ok: false, text: '削除に失敗しました。' });
        }
    };

    const handleSaveSettings = async () => {
        if (!settings) return;
        try {
            await fetch('/api/admin/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify(settings),
            });
            alert('設定を保存しました');
        } catch {
            alert('設定の保存に失敗しました');
        }
    };

    const handleSaveAiPrompt = async () => {
        try {
            await fetch('/api/admin/ai-prompt', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ prompt: aiPrompt }),
            });
            alert('AIプロンプトを保存しました');
        } catch {
            alert('AIプロンプトの保存に失敗しました');
        }
    };

    if (loading) {
        return (
            <div className="min-h-screen bg-gray-900 flex items-center justify-center">
                <div className="text-white text-xl">読み込み中...</div>
            </div>
        );
    }

    if (error) {
        return (
            <div className="min-h-screen bg-gray-900 flex items-center justify-center">
                <div className="text-center">
                    <div className="text-red-400 text-xl mb-4">{error}</div>
                    <button
                        onClick={() => router.push('/projects')}
                        className="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700"
                    >
                        プロジェクト一覧へ戻る
                    </button>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-gray-900 text-white">
            <header className="bg-gray-800 border-b border-gray-700 p-4">
                <div className="max-w-7xl mx-auto flex justify-between items-center">
                    <h1 className="text-2xl font-bold text-amber-400">管理者ダッシュボード</h1>
                    <button
                        onClick={() => router.push('/projects')}
                        className="px-4 py-2 text-sm bg-gray-700 hover:bg-gray-600 rounded"
                    >
                        ← プロジェクト一覧
                    </button>
                </div>
            </header>

            <div className="max-w-7xl mx-auto p-6">
                {/* タブ */}
                <div className="flex space-x-2 mb-6 border-b border-gray-700 pb-2">
                    {[
                        { key: 'stats', label: '📊 統計' },
                        { key: 'users', label: '👥 ユーザー' },
                        { key: 'settings', label: '⚙️ 設定' },
                        { key: 'master', label: '📋 マスター' },
                        { key: 'ai', label: '🤖 AI' },
                        { key: 'prices', label: '💴 単価' },
                    ].map((tab) => (
                        <button
                            key={tab.key}
                            onClick={() => setActiveTab(tab.key as typeof activeTab)}
                            className={`px-4 py-2 rounded-t ${activeTab === tab.key
                                ? 'bg-gray-700 text-amber-400 border-b-2 border-amber-400'
                                : 'text-gray-400 hover:text-white'
                                }`}
                        >
                            {tab.label}
                        </button>
                    ))}
                </div>

                {/* 統計タブ */}
                {activeTab === 'stats' && stats && (
                    <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
                        <StatCard title="総ユーザー数" value={stats.total_users} icon="👥" />
                        <StatCard title="30日間アクティブ" value={stats.active_users_30d} icon="🟢" />
                        <StatCard title="総プロジェクト" value={stats.total_projects} icon="📁" />
                        <StatCard title="総部材数" value={stats.total_members.toLocaleString()} icon="🧱" />
                        <StatCard title="総積算回数" value={stats.total_calculations} icon="📐" />
                        <StatCard title="今日の積算" value={stats.calculations_today} icon="📈" />
                    </div>
                )}

                {/* ユーザータブ */}
                {activeTab === 'users' && (
                    <div className="bg-gray-800 rounded-lg overflow-hidden">
                        <table className="w-full">
                            <thead className="bg-gray-700">
                                <tr>
                                    <th className="px-4 py-3 text-left text-sm">メール</th>
                                    <th className="px-4 py-3 text-left text-sm">名前</th>
                                    <th className="px-4 py-3 text-left text-sm">組織</th>
                                    <th className="px-4 py-3 text-left text-sm">権限</th>
                                    <th className="px-4 py-3 text-left text-sm">状態</th>
                                    <th className="px-4 py-3 text-left text-sm">最終ログイン</th>
                                </tr>
                            </thead>
                            <tbody>
                                {users.map((user) => (
                                    <tr key={user.id} className="border-t border-gray-700 hover:bg-gray-750">
                                        <td className="px-4 py-3 text-sm">{user.email}</td>
                                        <td className="px-4 py-3 text-sm">{user.full_name || '-'}</td>
                                        <td className="px-4 py-3 text-sm">{user.organization_name}</td>
                                        <td className="px-4 py-3 text-sm">
                                            <span className={`px-2 py-1 rounded text-xs ${user.role === 'admin' ? 'bg-amber-600' : 'bg-gray-600'
                                                }`}>
                                                {user.role}
                                            </span>
                                        </td>
                                        <td className="px-4 py-3 text-sm">
                                            {user.is_active ? (
                                                <span className="text-green-400">有効</span>
                                            ) : (
                                                <span className="text-red-400">無効</span>
                                            )}
                                        </td>
                                        <td className="px-4 py-3 text-sm text-gray-400">
                                            {user.last_login_at
                                                ? new Date(user.last_login_at).toLocaleString('ja-JP')
                                                : '-'}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}

                {/* 設定タブ */}
                {activeTab === 'settings' && settings && (
                    <div className="bg-gray-800 rounded-lg p-6 space-y-6">
                        <div>
                            <label className="block text-sm font-medium mb-2">
                                セッション有効時間（分）
                            </label>
                            <input
                                type="number"
                                value={settings.access_token_expire_minutes}
                                onChange={(e) =>
                                    setSettings({ ...settings, access_token_expire_minutes: parseInt(e.target.value) })
                                }
                                className="w-full px-4 py-2 bg-gray-700 rounded border border-gray-600"
                            />
                            <p className="text-sm text-gray-400 mt-1">
                                ※変更後はサーバー再起動が必要です
                            </p>
                        </div>

                        <div>
                            <label className="block text-sm font-medium mb-2">
                                リフレッシュトークン有効日数
                            </label>
                            <input
                                type="number"
                                value={settings.refresh_token_expire_days}
                                onChange={(e) =>
                                    setSettings({ ...settings, refresh_token_expire_days: parseInt(e.target.value) })
                                }
                                className="w-full px-4 py-2 bg-gray-700 rounded border border-gray-600"
                            />
                        </div>

                        <button
                            onClick={handleSaveSettings}
                            className="px-6 py-2 bg-amber-600 hover:bg-amber-700 rounded font-medium"
                        >
                            設定を保存
                        </button>
                    </div>
                )}

                {/* マスタータブ */}
                {activeTab === 'master' && (
                    <div className="space-y-6">
                        <div className="bg-gray-800 rounded-lg p-6">
                            <h3 className="text-lg font-medium mb-4">部材タイプ</h3>
                            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                                {[
                                    { key: 'COL', value: '柱', priority: 1 },
                                    { key: 'GIR', value: '大梁', priority: 2 },
                                    { key: 'BEM', value: '小梁', priority: 3 },
                                    { key: 'WAL', value: '壁', priority: 4 },
                                    { key: 'SLB', value: 'スラブ', priority: 7 },
                                    { key: 'STR', value: '階段', priority: 5 },
                                    { key: 'PIT', value: 'ピット', priority: 6 },
                                ].map((mt) => (
                                    <div key={mt.key} className="bg-gray-700 p-3 rounded">
                                        <div className="font-mono text-amber-400">{mt.key}</div>
                                        <div className="text-sm">{mt.value}</div>
                                        <div className="text-xs text-gray-400">優先度: {mt.priority}</div>
                                    </div>
                                ))}
                            </div>
                        </div>

                        <div className="bg-gray-800 rounded-lg p-6">
                            <h3 className="text-lg font-medium mb-4">計算式</h3>
                            <div className="space-y-2">
                                <div className="flex justify-between p-3 bg-gray-700 rounded">
                                    <span>型枠面積</span>
                                    <span className="font-mono text-amber-400">周長 × 高さ</span>
                                </div>
                                <div className="flex justify-between p-3 bg-gray-700 rounded">
                                    <span>コンクリート体積</span>
                                    <span className="font-mono text-amber-400">幅 × 奥行 × 高さ</span>
                                </div>
                                <div className="flex justify-between p-3 bg-gray-700 rounded">
                                    <span>開口控除</span>
                                    <span className="font-mono text-amber-400">0.5㎡超のみ控除</span>
                                </div>
                            </div>
                        </div>
                    </div>
                )}

                {/* 単価マスタタブ（2026-07-28 フェーズ1-5） */}
                {activeTab === 'prices' && (
                    <div className="bg-gray-800 rounded-lg p-6 space-y-4 max-w-3xl">
                        <div className="flex items-center justify-between">
                            <h3 className="text-lg font-bold text-amber-400">単価マスタ（内訳書に自動記入）</h3>
                            <button
                                onClick={savePrices}
                                disabled={savingPrices}
                                className="px-6 py-2 bg-amber-600 hover:bg-amber-700 disabled:bg-gray-600 rounded font-medium"
                            >
                                {savingPrices ? '保存中…' : '保存'}
                            </button>
                        </div>
                        <p className="text-sm text-gray-300">
                            ここで登録した単価が内訳書Excelの「単価」列に自動で入ります（金額は数量×単価で自動計算）。
                            空欄のままの項目は従来どおりExcel上で手入力できます。出力後の手修正も可能です。
                        </p>
                        {priceMessage && (
                            <div className="text-sm px-3 py-2 rounded bg-gray-700/70 border border-gray-600">{priceMessage}</div>
                        )}
                        <table className="w-full text-sm">
                            <thead>
                                <tr className="text-left text-gray-400 border-b border-gray-600">
                                    <th className="py-2">項目</th>
                                    <th className="py-2 w-20">単位</th>
                                    <th className="py-2 w-40">単価（円）</th>
                                </tr>
                            </thead>
                            <tbody>
                                {priceRows.map(r => (
                                    <tr key={r.item_key} className="border-b border-gray-700/60">
                                        <td className="py-1.5">{r.label}</td>
                                        <td className="py-1.5 text-gray-400">{r.unit}</td>
                                        <td className="py-1.5">
                                            <input
                                                inputMode="decimal"
                                                value={priceDraft[r.item_key] ?? ''}
                                                onChange={(e) => setPriceDraft({ ...priceDraft, [r.item_key]: e.target.value })}
                                                placeholder="未設定"
                                                className="w-32 px-2 py-1 bg-gray-700 border border-gray-600 rounded text-right"
                                            />
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}

                {/* AIタブ */}
                {activeTab === 'ai' && (
                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                        {/* Gemini APIキー設定（左2カラム・主役） */}
                        <div className="lg:col-span-2 bg-gray-800 rounded-lg p-6 space-y-4">
                            <div className="flex items-center justify-between">
                                <h3 className="text-lg font-bold text-amber-400">図面AI読み取りの設定（APIキー）</h3>
                                {aiConfig?.configured ? (
                                    <span className="px-3 py-1 rounded-full text-sm bg-green-700 text-green-100">
                                        ● 設定済み
                                    </span>
                                ) : (
                                    <span className="px-3 py-1 rounded-full text-sm bg-gray-600 text-gray-200">
                                        ○ 未設定
                                    </span>
                                )}
                            </div>

                            <p className="text-sm text-gray-300 leading-relaxed">
                                図面（PDF）をAIで自動読み取りするには、Google「Gemini」のAPIキー（合鍵）が必要です。
                                取得方法は配布の「AI図面読み取りのご利用準備」ガイドをご覧ください。
                                ここに貼り付けて保存すると、すぐにご利用いただけます。
                            </p>

                            {aiConfig?.configured && (
                                <div className="text-sm bg-gray-700/60 border border-gray-600 rounded px-4 py-2">
                                    現在のキー: <span className="font-mono text-amber-300">{aiConfig.masked}</span>
                                    {aiConfig.source === 'environment' && (
                                        <span className="ml-2 text-gray-400">（システム既定値）</span>
                                    )}
                                </div>
                            )}

                            <div>
                                <label className="block text-sm font-medium mb-2">
                                    APIキーを貼り付け（「AIza」または「AQ.」で始まる文字列）
                                </label>
                                <input
                                    type="password"
                                    value={apiKeyInput}
                                    onChange={(e) => setApiKeyInput(e.target.value)}
                                    autoComplete="off"
                                    placeholder="AIza•••••••••••••••• / AQ.••••••••••••••••"
                                    className="w-full px-4 py-3 bg-gray-700 rounded border border-gray-600 font-mono text-sm tracking-wide"
                                />
                            </div>

                            <div className="flex flex-wrap gap-3">
                                <button
                                    onClick={handleSaveApiKey}
                                    disabled={savingKey}
                                    className="px-6 py-2 bg-amber-600 hover:bg-amber-700 disabled:bg-gray-600 rounded font-medium"
                                >
                                    {savingKey ? '保存中…' : 'キーを保存'}
                                </button>
                                <button
                                    onClick={handleTestApiKey}
                                    disabled={testing || !aiConfig?.configured}
                                    className="px-6 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 rounded font-medium"
                                >
                                    {testing ? 'テスト中…' : '接続テスト'}
                                </button>
                                {aiConfig?.configured && aiConfig.source === 'organization' && (
                                    <button
                                        onClick={handleDeleteApiKey}
                                        className="px-4 py-2 text-sm text-red-300 hover:text-red-200 border border-red-800 rounded"
                                    >
                                        削除
                                    </button>
                                )}
                            </div>

                            {keyMessage && (
                                <div className={`text-sm rounded px-4 py-3 ${keyMessage.ok
                                    ? 'bg-green-900/40 border border-green-700 text-green-200'
                                    : 'bg-red-900/40 border border-red-700 text-red-200'
                                    }`}>
                                    {keyMessage.ok ? '✓ ' : '⚠ '}{keyMessage.text}
                                </div>
                            )}
                        </div>

                        {/* 手順カード（右1カラム・檀社長向けの道しるべ） */}
                        <div className="bg-gray-800 rounded-lg p-6 space-y-3">
                            <h4 className="font-bold text-amber-400">かんたん3ステップ</h4>
                            <ol className="text-sm text-gray-300 space-y-3 list-none">
                                <li className="flex gap-2">
                                    <span className="flex-none w-6 h-6 rounded-full bg-amber-600 text-white flex items-center justify-center text-xs font-bold">1</span>
                                    <span>Google AI Studio で合鍵（APIキー）を発行（ガイド参照・無料）</span>
                                </li>
                                <li className="flex gap-2">
                                    <span className="flex-none w-6 h-6 rounded-full bg-amber-600 text-white flex items-center justify-center text-xs font-bold">2</span>
                                    <span>左の欄に貼り付けて「キーを保存」</span>
                                </li>
                                <li className="flex gap-2">
                                    <span className="flex-none w-6 h-6 rounded-full bg-amber-600 text-white flex items-center justify-center text-xs font-bold">3</span>
                                    <span>「接続テスト」で✓が出れば完了。図面のAI読み取りが使えます</span>
                                </li>
                            </ol>
                            <div className="text-xs text-gray-400 border-t border-gray-700 pt-3 mt-2">
                                うまくいかない場合は担当者までご連絡ください。お電話・ご訪問でお手伝いします。
                            </div>
                        </div>

                        {/* AIプロンプト（社内用・下段に格納） */}
                        <details className="lg:col-span-3 bg-gray-800 rounded-lg p-6">
                            <summary className="cursor-pointer text-sm text-gray-400">
                                AIプロンプトテンプレート（上級者向け設定）
                            </summary>
                            <div className="mt-4 space-y-3">
                                <textarea
                                    value={aiPrompt}
                                    onChange={(e) => setAiPrompt(e.target.value)}
                                    rows={10}
                                    className="w-full px-4 py-2 bg-gray-700 rounded border border-gray-600 font-mono text-sm"
                                    placeholder="AIへの指示を入力..."
                                />
                                <button
                                    onClick={handleSaveAiPrompt}
                                    className="px-6 py-2 bg-amber-600 hover:bg-amber-700 rounded font-medium"
                                >
                                    プロンプトを保存
                                </button>
                            </div>
                        </details>
                    </div>
                )}
            </div>
        </div>
    );
}

function StatCard({ title, value, icon }: { title: string; value: number | string; icon: string }) {
    return (
        <div className="bg-gray-800 rounded-lg p-6">
            <div className="flex items-center justify-between">
                <div>
                    <div className="text-sm text-gray-400">{title}</div>
                    <div className="text-3xl font-bold mt-1">{value}</div>
                </div>
                <div className="text-4xl">{icon}</div>
            </div>
        </div>
    );
}
