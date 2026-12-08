'use client';

import { notifyApiError } from '@/constants/errorMessages';
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { adminApi, apiErrorMessage, apiErrorStatus } from '@/services/api';
import { AiCostPanel } from '@/features/admin/AiCostPanel';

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
    provider?: string;
    expires_at?: string | null;
    status?: 'valid' | 'not_configured' | 'expired' | 'invalid_expiry';
    expires_soon?: boolean;
    source: string;          // "organization" | "environment" | "none"
    masked: string | null;
    // S11: 組織別モデル名上書き（null=未設定＝既定へフォールバック）
    model_pro: string | null;
    model_flash: string | null;
    default_model_pro: string;
    default_model_flash: string;
}

/** 管理画面の読み込みは 1 本失敗しても他のタブを出す。複数失敗しても通知は 1 件にまとめる */
function notifyAdminPartialLoadError(e: unknown) {
    notifyApiError(e, { message: '管理情報の一部を取得できませんでした', id: 'admin-partial-load' });
}

export default function AdminPage() {
    const router = useRouter();
    const [stats, setStats] = useState<UsageStats | null>(null);
    const [users, setUsers] = useState<UserItem[]>([]);
    const [settings, setSettings] = useState<SystemSettings | null>(null);
    const [aiPrompt, setAiPrompt] = useState('');
    // 開くタブは URL で指定できる（例 /admin?tab=prices）。2026-08-11 UX検査:
    // 内訳書の「単価未設定」警告から直しに来られる導線が1つも無く、
    // 利用者は管理画面のどのタブへ行けばよいか自力で探すしかなかった
    const [activeTab, setActiveTab] = useState<'stats' | 'users' | 'settings' | 'master' | 'ai' | 'prices'>('ai');
    useEffect(() => {
        const t = new URLSearchParams(window.location.search).get('tab');
        if (t && ['stats', 'users', 'settings', 'master', 'ai', 'prices'].includes(t)) {
            setActiveTab(t as typeof activeTab);
        }
    }, []);

    // 単価マスタ（2026-07-28 フェーズ1-5）
    type PriceRow = { item_key: string; label: string; unit: string; price: number | null; labor_ratio: number | null; productivity: number | null };
    const [priceRows, setPriceRows] = useState<PriceRow[]>([]);
    const [priceDraft, setPriceDraft] = useState<Record<string, string>>({});
    // 労務比率（2026-08-03 段階3-5）。材工共単価のうち労務費が占める割合 0〜1。
    // **既定値を持たない**（入っていなければ内訳書は法定福利費を計上せず
    // 「労務比率未設定」と出す。ここで 0.5 等を初期表示すると、誰も決めていない
    // 比率が入力済みに見えて金額が動く）
    const [ratioDraft, setRatioDraft] = useState<Record<string, string>>({});
    // 歩掛（2026-08-12 G-3）。その単位 1 あたりに要る人工（人日）。
    // 制度（国交省）が労務費の基本の算出式としているのは
    // 「技能者の労務の単価 × 歩掛 × 作業量」。労務比率と同じく **既定値を持たない**
    const [productivityDraft, setProductivityDraft] = useState<Record<string, string>>({});
    const [savingPrices, setSavingPrices] = useState(false);
    const [priceMessage, setPriceMessage] = useState<string | null>(null);
    // 表示の絞り込み（2026-08-03 段階3-1 で部位別の行が増えたため）。
    // **保存は絞り込みに影響されない**（savePrices は priceRows 全件を送る）。
    // 絞り込んだ行だけ保存すると、画面に出ていない行の単価が消える
    const [priceFilter, setPriceFilter] = useState('');

    const loadPrices = async () => {
        try {
            const data = await adminApi.getUnitPrices<{ items?: PriceRow[] }>();
            setPriceRows(data.items ?? []);
            const draft: Record<string, string> = {};
            const ratios: Record<string, string> = {};
            const productivities: Record<string, string> = {};
            for (const it of data.items ?? []) {
                draft[it.item_key] = it.price != null ? String(it.price) : '';
                ratios[it.item_key] = it.labor_ratio != null ? String(it.labor_ratio) : '';
                productivities[it.item_key] =
                    it.productivity != null ? String(it.productivity) : '';
            }
            setPriceDraft(draft);
            setRatioDraft(ratios);
            setProductivityDraft(productivities);
        } catch (e) { notifyApiError(e, { fallback: '単価の一覧を取得できませんでした' }); }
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
                labor_ratio: ratioDraft[r.item_key] === '' || ratioDraft[r.item_key] == null
                    ? null : parseFloat(ratioDraft[r.item_key]),
                productivity: productivityDraft[r.item_key] === ''
                    || productivityDraft[r.item_key] == null
                    ? null : parseFloat(productivityDraft[r.item_key]),
            }));
            const bad = items.find(i => i.price != null && (Number.isNaN(i.price) || i.price < 0));
            if (bad) { setPriceMessage(`数値を確認してください: ${bad.item_key}`); return; }
            // 労務比率は 0〜1。丸めて通さない（0.9 のつもりの 90 を 1 に丸めると
            // 入力ミスが確定値として法定福利費に効く）。サーバも同じ範囲で 400 を返す
            const badRatio = items.find(i => i.labor_ratio != null
                && (Number.isNaN(i.labor_ratio) || i.labor_ratio < 0 || i.labor_ratio > 1));
            if (badRatio) {
                setPriceMessage(`労務比率は 0〜1 で入力してください: ${badRatio.item_key}`);
                return;
            }
            // 歩掛は 0〜10 人日/単位。上限は実務値ではなく「桁の打ち間違い」の打ち止め
            // （型枠工事はおおむね 0.1〜0.5 人日/m² の桁）。サーバも同じ範囲で 400 を返す
            const badProductivity = items.find(i => i.productivity != null
                && (Number.isNaN(i.productivity) || i.productivity < 0 || i.productivity > 10));
            if (badProductivity) {
                setPriceMessage(
                    `歩掛は 0〜10（人日/単位）で入力してください: ${badProductivity.item_key}`);
                return;
            }
            const data = await adminApi.saveUnitPrices<{ message?: string }>(items);
            setPriceMessage(data.message ?? '単価を保存しました');
            await loadPrices();
        } catch (err) {
            setPriceMessage(apiErrorMessage(err, '保存に失敗しました'));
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
    // S11: モデル名上書き（「上限日は pro を外して flash 固定」の運用レバー）
    const [modelProInput, setModelProInput] = useState('');
    const [modelFlashInput, setModelFlashInput] = useState('');
    const [savingModels, setSavingModels] = useState(false);
    const [modelMessage, setModelMessage] = useState<{ ok: boolean; text: string } | null>(null);
    const [testing, setTesting] = useState(false);
    const [keyMessage, setKeyMessage] = useState<{ ok: boolean; text: string } | null>(null);

    useEffect(() => {
        fetchData();
    }, []);

    const fetchData = async () => {
        try {
            setLoading(true);
            setError(null);

            // 統計情報取得（403 = 権限不足はここで打ち切り。以降は個別に失敗を許容する）
            try {
                setStats(await adminApi.stats<UsageStats>());
            } catch (err) {
                if (apiErrorStatus(err) === 403) {
                    setError('管理者権限が必要です');
                    return;
                }
                throw err;
            }

            // 以降は1本失敗しても他のタブは表示できるようにする（旧 fetch の res.ok 判定と同じ許容）
            // ユーザー一覧取得
            try { setUsers(await adminApi.users<UserItem[]>()); } catch (e) { notifyAdminPartialLoadError(e); }

            // システム設定取得
            try { setSettings(await adminApi.getSettings<SystemSettings>()); } catch (e) { notifyAdminPartialLoadError(e); }

            // AIプロンプト取得
            try {
                const data = await adminApi.getAiPrompt<{ prompt: string }>();
                setAiPrompt(data.prompt);
            } catch (e) { notifyAdminPartialLoadError(e); }

            // AI設定（Gemini APIキー・モデル上書き）状態取得
            await refreshAiConfig();
        } catch {
            setError('データの取得に失敗しました');
        } finally {
            setLoading(false);
        }
    };

    const refreshAiConfig = async () => {
        try {
            const cfg = await adminApi.getAiConfig<AiConfigStatus>();
            setAiConfig(cfg);
            // S11: 入力欄は保存済みの上書き値で初期化（未設定は空欄＝既定を使う）
            setModelProInput(cfg.model_pro ?? '');
            setModelFlashInput(cfg.model_flash ?? '');
        } catch (e) { notifyAdminPartialLoadError(e); /* 表示は直前のまま */ }
    };

    const handleSaveModels = async () => {
        setSavingModels(true);
        setModelMessage(null);
        try {
            await adminApi.updateAiModels(modelProInput.trim(), modelFlashInput.trim());
            await refreshAiConfig();
            setModelMessage({ ok: true, text: 'モデル設定を保存しました。次回の取込から反映されます。' });
        } catch (e) {
            setModelMessage({
                ok: false,
                text: apiErrorMessage(e, 'モデル設定の保存に失敗しました'),
            });
        } finally {
            setSavingModels(false);
        }
    };

    const handleSaveApiKey = async () => {
        if (!apiKeyInput.trim()) {
            setKeyMessage({ ok: false, text: 'APIキーを貼り付けてください。' });
            return;
        }
        setSavingKey(true);
        setKeyMessage(null);
        try {
            await adminApi.saveAiConfig(apiKeyInput.trim());
            setApiKeyInput('');
            await refreshAiConfig();
            setKeyMessage({ ok: true, text: 'APIキーを保存しました。「接続テスト」で確認できます。' });
        } catch (err) {
            setKeyMessage({
                ok: false,
                text: apiErrorMessage(err, '保存に失敗しました。通信状況をご確認ください。'),
            });
        } finally {
            setSavingKey(false);
        }
    };

    const handleTestApiKey = async () => {
        setTesting(true);
        setKeyMessage(null);
        try {
            const data = await adminApi.testAiConfig<{ success: boolean; message: string }>();
            setKeyMessage({ ok: data.success, text: data.message });
        } catch (err) {
            setKeyMessage({ ok: false, text: apiErrorMessage(err, '接続テストに失敗しました。') });
        } finally {
            setTesting(false);
        }
    };

    const handleDeleteApiKey = async () => {
        if (!confirm('登録済みのAPIキーを削除します。よろしいですか？')) return;
        try {
            await adminApi.deleteAiConfig();
            await refreshAiConfig();
            setKeyMessage({ ok: true, text: 'APIキーを削除しました。' });
        } catch (err) {
            setKeyMessage({ ok: false, text: apiErrorMessage(err, '削除に失敗しました。') });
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
                                readOnly
                                aria-readonly="true"
                                className="w-full px-4 py-2 bg-gray-800 text-gray-400 rounded border border-gray-700 cursor-not-allowed"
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
                                readOnly
                                aria-readonly="true"
                                className="w-full px-4 py-2 bg-gray-800 text-gray-400 rounded border border-gray-700 cursor-not-allowed"
                            />
                        </div>

                        {/* 2026-08-11 是正: このタブは保存先が無い（サーバは 501 を返す）。
                            旧実装は保存されないのに「設定を保存しました」と出しており、
                            利用者は再読込で元に戻って初めて気づいた＝黙って嘘をつく口だった。
                            トークン有効期限の正典はサーバ設定(.env)。二重管理を作らないため
                            保存先は用意せず、ここでは現在値の表示に留める */}
                        <p className="text-sm text-amber-300 bg-amber-950/40 border border-amber-800/50 rounded p-3">
                            この画面は現在の設定値の<b>表示のみ</b>です。
                            トークンの有効期限はサーバ設定で管理しており、変更が必要な場合は開発担当へご連絡ください。
                        </p>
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
                                    <span className="font-mono text-amber-400">既定0.5㎡超を控除（案件設定による）</span>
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
                        <p className="text-sm text-gray-400">
                            まず「（部位共通）」の6項目を入れれば内訳書の全行に金額が出ます。
                            部位ごとに単価が違う場合だけ、その部位の行を入れてください（入れた部位が優先されます）。
                        </p>
                        {/* 支保工の階高区分（2026-08-03 段階3-2）。刻みが未確定であることを明記する。
                            具体的な刻みは各行の名前（「階高〜3.5m（仮）」）に出るので、
                            ここに数値を書き写さない（設定を変えたとき文言だけ古くなる） */}
                        <p className="text-sm text-amber-300/90">
                            ⚠ 「階高〜◯m（仮）」の行は支保工の階高区分です。
                            <span className="font-bold">刻みは仮の値</span>です。下の行の名前が今の刻みで、システムの設定で変更できます。
                            入れなければ部位別 → 部位共通の単価が使われ、内訳書の備考にどの単価を適用したかが出ます。
                            階高が未入力の階は区分を推測せず「階高未設定」として警告します。
                        </p>
                        {/* 労務比率（2026-08-03 段階3-5）。法定福利費の課税標準を作る値なので、
                            未入力＝金額が出ない、を先に言い切る（0 円で黙って通さない） */}
                        <p className="text-sm text-amber-300/90">
                            ⚠ 「労務比率」は材工共の単価のうち<span className="font-bold">労務費が占める割合</span>（0〜1）です。
                            法定福利費は <span className="font-bold">労務費合計 × 率</span> で計上するため、
                            この列が1つでも空だと内訳書は法定福利費を計上せず「労務比率未設定」と表示します
                            （0 円で黙って合計に入れないため）。
                            <span className="font-bold">労務比率は単価と違ってフォールバックしません</span>
                            ——「単価が実際に当たった行」の比率だけを使うため、
                            補助項目・特殊型枠・打込み金物、および部位別／階高別の単価を入れた行には
                            「（部位共通）」に入れた比率は効きません。
                            <span className="font-bold">どの行に入れれば直るかは内訳書の画面と Excel が名指しで表示します</span>
                            （「単価マスタの次の行に労務比率を入力してください: …」）。その行をこの表で絞り込んで入力してください。
                            <span className="font-bold">既定の値は入れていません</span>。自社の値を入力してください。
                        </p>
                        {/* 歩掛（2026-08-12 G-3 訂正3）。制度が基本とする算出式なので、
                            「あると良い列」ではないことを先に言い切る */}
                        <p className="text-sm text-amber-300/90">
                            ⚠ 「歩掛」はその単位 1 あたりに要る<span className="font-bold">人工（人日）</span>です。
                            国土交通省の資料は、見積書に内訳明示する労務費を
                            <span className="font-bold">「技能者の労務の単価 × 歩掛 × 作業量」</span>で算出することを基本とし、
                            歩掛を併記することも求めています（労務比率方式は制度の形ではありません）。
                            歩掛を入れた行は<span className="font-bold">その行だけ</span>この式に切り替わり、
                            入れていない行は従来どおり「金額 × 労務比率」のままです
                            （＝既存案件の金額は動きません）。
                            歩掛を使うには、この表の先頭にある
                            <span className="font-bold">「労務単価」（円/人日）</span>も入れてください。
                            そこが空だと歩掛のある行の労務費は出ません（0 円で合計に入れないため）。
                            内訳書には歩掛と延べ人工（歩掛 × 数量）の列が出ます。
                            <span className="font-bold">既定の値は入れていません</span>。自社の値を入力してください。
                        </p>
                        {priceMessage && (
                            <div className="text-sm px-3 py-2 rounded bg-gray-700/70 border border-gray-600">{priceMessage}</div>
                        )}
                        <div className="flex items-center gap-2">
                            <input
                                value={priceFilter}
                                onChange={(e) => setPriceFilter(e.target.value)}
                                placeholder="項目名で絞り込み（例: 柱 / 打放 / 部位共通 / 階高）"
                                className="flex-1 px-3 py-1.5 bg-gray-700 border border-gray-600 rounded text-sm"
                            />
                            <span className="text-xs text-gray-400 whitespace-nowrap">
                                {priceRows.filter(r => !priceFilter
                                    || r.label.includes(priceFilter)
                                    || r.item_key.toUpperCase().includes(priceFilter.toUpperCase())).length}
                                {' / '}{priceRows.length} 件表示（保存は絞り込みに関係なく全件）
                            </span>
                        </div>
                        <table className="w-full text-sm">
                            <thead>
                                <tr className="text-left text-gray-400 border-b border-gray-600">
                                    <th className="py-2">項目</th>
                                    <th className="py-2 w-20">単位</th>
                                    <th className="py-2 w-40">単価（円・材工共）</th>
                                    <th className="py-2 w-40">労務比率（0〜1）</th>
                                    <th className="py-2 w-40">歩掛（人日/単位）</th>
                                </tr>
                            </thead>
                            <tbody>
                                {priceRows.filter(r => !priceFilter
                                    || r.label.includes(priceFilter)
                                    || r.item_key.toUpperCase().includes(priceFilter.toUpperCase())).map(r => (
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
                                        <td className="py-1.5">
                                            <input
                                                inputMode="decimal"
                                                value={ratioDraft[r.item_key] ?? ''}
                                                onChange={(e) => setRatioDraft({ ...ratioDraft, [r.item_key]: e.target.value })}
                                                placeholder="未設定"
                                                className="w-32 px-2 py-1 bg-gray-700 border border-gray-600 rounded text-right"
                                            />
                                        </td>
                                        {/* 歩掛（2026-08-12 G-3）。入れた行だけ制度の式
                                            （労務単価 × 歩掛 × 数量）に切り替わる */}
                                        <td className="py-1.5">
                                            <input
                                                inputMode="decimal"
                                                value={productivityDraft[r.item_key] ?? ''}
                                                onChange={(e) => setProductivityDraft({ ...productivityDraft, [r.item_key]: e.target.value })}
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
                                {aiConfig?.status === 'expired' ? (
                                    <span className="px-3 py-1 rounded-full text-sm bg-red-700 text-red-100">
                                        ● 期限切れ
                                    </span>
                                ) : aiConfig?.status === 'invalid_expiry' ? (
                                    <span className="px-3 py-1 rounded-full text-sm bg-red-700 text-red-100">
                                        ● 期限の設定が不正
                                    </span>
                                ) : aiConfig?.configured ? (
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
                                図面をAIで自動読み取りするには、{aiConfig?.provider === 'anthropic' ? 'Anthropic「Claude」' : 'Google「Gemini」'}のAPIキーが必要です。
                                {aiConfig?.provider === 'anthropic'
                                    ? 'この組織の専用キーを保存してください。未設定時にシステム既定キーへは切り替わりません。'
                                    : 'ここに貼り付けて保存すると、すぐにご利用いただけます。'}
                            </p>
                            {aiConfig?.expires_at && (
                                <p className="text-sm text-amber-300">
                                    システム既定キーの期限: {new Date(aiConfig.expires_at).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })} JST
                                    {aiConfig.status === 'expired' && '（期限切れのため AI の読み取りは止まっています）'}
                                    {aiConfig.expires_soon && '（14 日以内に切れます。更新してください）'}
                                </p>
                            )}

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
                                    APIキーを貼り付け（{aiConfig?.provider === 'anthropic' ? '「sk-ant-」' : '「AIza」または「AQ.」'}で始まる文字列）
                                </label>
                                <input
                                    type="password"
                                    value={apiKeyInput}
                                    onChange={(e) => setApiKeyInput(e.target.value)}
                                    autoComplete="off"
                                    placeholder={aiConfig?.provider === 'anthropic' ? 'sk-ant-••••••••' : 'AIza•••••••• / AQ.••••••••'}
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
                                    <span>{aiConfig?.provider === 'anthropic' ? 'Anthropic Console でAPIキーを発行' : 'Google AI Studio でAPIキーを発行'}</span>
                                </li>
                                <li className="flex gap-2">
                                    <span className="flex-none w-6 h-6 rounded-full bg-amber-600 text-white flex items-center justify-center text-xs font-bold">2</span>
                                    <span>左の欄に貼り付けて「キーを保存」</span>
                                </li>
                                <li className="flex gap-2">
                                    <span className="flex-none w-6 h-6 rounded-full bg-amber-600 text-white flex items-center justify-center text-xs font-bold">3</span>
                                    <span>「接続テスト」で疎通を確認し、その後テスト用の図面1ページで読み取りを確認</span>
                                </li>
                            </ol>
                            <div className="text-xs text-gray-400 border-t border-gray-700 pt-3 mt-2">
                                うまくいかない場合は担当者までご連絡ください。お電話・ご訪問でお手伝いします。
                            </div>
                        </div>

                        <AiCostPanel />

                        {/* S11: モデル設定（運用レバー・上級者向けに格納）。
                            「無料枠の上限日は pro を外して flash 固定」をデプロイ無しで行う */}
                        <details className="lg:col-span-3 bg-gray-800 rounded-lg p-6">
                            <summary className="cursor-pointer text-sm text-gray-400">
                                AIモデル設定（上級者向け）
                            </summary>
                            <div className="mt-4 space-y-3">
                                <p className="text-sm text-gray-300">
                                    通常は空欄のまま使います。部材・寸法抽出には高精度モデル、ページ分類には標準モデルを使います。
                                    空欄に戻して保存すると既定へ戻ります。
                                </p>
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div>
                                        <label className="block text-sm font-medium mb-2">
                                            高精度モデル（既定: <span className="font-mono">{aiConfig?.default_model_pro || '—'}</span>）
                                        </label>
                                        <input
                                            value={modelProInput}
                                            onChange={(e) => setModelProInput(e.target.value)}
                                            placeholder={aiConfig?.default_model_pro || 'gemini-pro-latest'}
                                            className="w-full px-4 py-2 bg-gray-700 rounded border border-gray-600 font-mono text-sm"
                                        />
                                    </div>
                                    <div>
                                        <label className="block text-sm font-medium mb-2">
                                            標準モデル（既定: <span className="font-mono">{aiConfig?.default_model_flash || '—'}</span>）
                                        </label>
                                        <input
                                            value={modelFlashInput}
                                            onChange={(e) => setModelFlashInput(e.target.value)}
                                            placeholder={aiConfig?.default_model_flash || 'gemini-flash-latest'}
                                            className="w-full px-4 py-2 bg-gray-700 rounded border border-gray-600 font-mono text-sm"
                                        />
                                    </div>
                                </div>
                                <button
                                    onClick={handleSaveModels}
                                    disabled={savingModels}
                                    className="px-6 py-2 bg-amber-600 hover:bg-amber-700 disabled:bg-gray-600 rounded font-medium"
                                >
                                    {savingModels ? '保存中…' : 'モデル設定を保存'}
                                </button>
                                {modelMessage && (
                                    <div className={`text-sm rounded px-4 py-3 ${modelMessage.ok
                                        ? 'bg-green-900/40 border border-green-700 text-green-200'
                                        : 'bg-red-900/40 border border-red-700 text-red-200'
                                        }`}>
                                        {modelMessage.ok ? '✓ ' : '⚠ '}{modelMessage.text}
                                    </div>
                                )}
                            </div>
                        </details>

                        {/* AIプロンプト（社内用・下段に格納） */}
                        <details className="lg:col-span-3 bg-gray-800 rounded-lg p-6">
                            <summary className="cursor-pointer text-sm text-gray-400">
                                AIプロンプトテンプレート（上級者向け設定）
                            </summary>
                            <div className="mt-4 space-y-3">
                                {/* 2026-08-11 是正: 取込で実際に使うプロンプトは ai_vision_service が持ち、
                                    ここで保存した値を読む箇所は無い（grep 0件）。旧実装は保存されないのに
                                    「AIプロンプトを保存しました」と出していた */}
                                <p className="text-sm text-amber-300 bg-amber-950/40 border border-amber-800/50 rounded p-3">
                                    参考表示です。図面取込で実際に使う指示文はシステム側で固定されており、
                                    ここからは変更できません（変更のご要望は開発担当へ）。
                                </p>
                                <textarea
                                    value={aiPrompt}
                                    readOnly
                                    aria-readonly="true"
                                    rows={10}
                                    className="w-full px-4 py-2 bg-gray-800 text-gray-400 rounded border border-gray-700 font-mono text-sm cursor-not-allowed"
                                />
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
