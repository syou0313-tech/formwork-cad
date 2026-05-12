/**
 * 利用規約ページ
 */
import Link from 'next/link';

export default function TermsPage() {
    return (
        <div className="min-h-screen bg-background text-foreground">
            <header className="h-12 bg-card border-b border-border flex items-center px-6">
                <Link href="/" className="hover:opacity-80 transition-opacity">
                    <h1 className="font-semibold text-lg tracking-tight">
                        <span className="text-blue-500">Antigravity</span> CAD
                    </h1>
                </Link>
            </header>

            <main className="max-w-3xl mx-auto px-6 py-12">
                <h2 className="text-2xl font-bold mb-2">利用規約</h2>
                <p className="text-sm text-muted-foreground mb-8">最終更新日: 2026年4月21日</p>

                <section className="space-y-8 text-sm leading-7 text-foreground/90">
                    <div>
                        <h3 className="font-semibold text-base mb-2">第1条（適用）</h3>
                        <p>本利用規約（以下「本規約」）は、Antigravity CAD（以下「本サービス」）の利用に関する条件を定めるものです。ユーザーは本規約に同意した上で本サービスを利用するものとします。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第2条（サービス内容）</h3>
                        <p>本サービスは、型枠工事の数量積算を支援するクラウド型CADアプリケーションです。公共建築数量積算基準（令和5年改定）に準拠した計算機能を提供します。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第3条（アカウント）</h3>
                        <p>ユーザーは正確な情報を用いてアカウントを登録するものとします。アカウント情報の管理はユーザーの責任において行うものとし、不正利用が判明した場合は直ちに当社に通知するものとします。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第4条（禁止事項）</h3>
                        <ul className="list-disc pl-5 space-y-1">
                            <li>法令または公序良俗に反する行為</li>
                            <li>本サービスのリバースエンジニアリング・逆コンパイル</li>
                            <li>他のユーザーのアカウントへの不正アクセス</li>
                            <li>本サービスの運営を妨害する行為</li>
                            <li>当社の知的財産権を侵害する行為</li>
                        </ul>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第5条（免責事項）</h3>
                        <p>本サービスの計算結果は参考値です。実際の施工・積算においては、有資格者による確認を行うものとします。当社は本サービスの利用により生じた損害について、法令の定める範囲を超えた責任を負わないものとします。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第6条（サービスの変更・停止）</h3>
                        <p>当社は、ユーザーへの事前通知をもって本サービスの内容を変更または停止することができます。緊急のセキュリティ対応等の場合は事前通知なく対応することがあります。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">第7条（準拠法・管轄）</h3>
                        <p>本規約は日本法に準拠します。本規約に関する紛争は、東京地方裁判所を第一審の専属的合意管轄裁判所とします。</p>
                    </div>
                </section>

                <div className="mt-12 pt-8 border-t border-border flex gap-4 text-sm">
                    <Link href="/privacy" className="text-blue-500 hover:underline">プライバシーポリシー</Link>
                    <Link href="/login" className="text-muted-foreground hover:underline">ログインに戻る</Link>
                </div>
            </main>
        </div>
    );
}
