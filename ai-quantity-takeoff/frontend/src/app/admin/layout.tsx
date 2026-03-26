import Link from 'next/link';
import { LayoutDashboard, Database, Settings, LogOut } from 'lucide-react';

export default function AdminLayout({
    children,
}: {
    children: React.ReactNode;
}) {
    return (
        <div className="flex h-screen bg-slate-100">
            {/* Sidebar */}
            <aside className="w-64 bg-slate-900 text-white flex flex-col">
                <div className="p-6 border-b border-slate-800">
                    <h1 className="text-xl font-bold tracking-tight">AI積算 Admin</h1>
                </div>

                <nav className="flex-1 p-4 space-y-2">
                    <Link href="/projects" className="flex items-center gap-3 px-4 py-3 text-slate-300 hover:bg-slate-800 hover:text-white rounded-lg transition-colors">
                        <LayoutDashboard className="w-5 h-5" />
                        <span>プロジェクト一覧</span>
                    </Link>

                    <Link href="/admin/master-data" className="flex items-center gap-3 px-4 py-3 bg-blue-600 text-white rounded-lg shadow-lg shadow-blue-900/50">
                        <Database className="w-5 h-5" />
                        <span>マスタ管理</span>
                    </Link>

                    <Link href="/admin/settings" className="flex items-center gap-3 px-4 py-3 text-slate-300 hover:bg-slate-800 hover:text-white rounded-lg transition-colors">
                        <Settings className="w-5 h-5" />
                        <span>システム設定</span>
                    </Link>
                </nav>

                <div className="p-4 border-t border-slate-800">
                    <button className="flex items-center gap-2 text-slate-400 hover:text-white transition-colors w-full px-4 py-2">
                        <LogOut className="w-4 h-4" />
                        <span>ログアウト</span>
                    </button>
                </div>
            </aside>

            {/* Main Content */}
            <main className="flex-1 overflow-auto">
                <div className="p-8">
                    {children}
                </div>
            </main>
        </div>
    );
}
