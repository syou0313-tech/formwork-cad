/**
 * プライバシーポリシーページ
 */
import Link from 'next/link';

export default function PrivacyPage() {
    return (
        <div className="min-h-screen bg-background text-foreground">
            <header className="h-12 bg-card border-b border-border flex items-center px-6">
                <Link href="/" className="hover:opacity-80 transition-opacity">
                    <h1 className="font-semibold text-lg tracking-tight">
                        <span className="text-blue-500">型枠</span>積算CAD
                    </h1>
                </Link>
            </header>

            <main className="max-w-3xl mx-auto px-6 py-12">
                <h2 className="text-2xl font-bold mb-2">プライバシーポリシー</h2>
                <p className="text-sm text-muted-foreground mb-8">最終更新日: 2026年4月21日</p>

                <section className="space-y-8 text-sm leading-7 text-foreground/90">
                    <div>
                        <h3 className="font-semibold text-base mb-2">1. 取得する情報</h3>
                        <p>当社は以下の情報を取得します:</p>
                        <ul className="list-disc pl-5 mt-2 space-y-1">
                            <li>アカウント情報（メールアドレス、氏名、組織名）</li>
                            <li>プロジェクト・部材データ（CAD図面・積算データ）</li>
                            <li>利用ログ（操作履歴、アクセスログ）</li>
                            <li>技術情報（ブラウザ種別、IPアドレス）</li>
                        </ul>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">2. 情報の利用目的</h3>
                        <ul className="list-disc pl-5 space-y-1">
                            <li>本サービスの提供・運営・改善</li>
                            <li>サポート対応・問い合わせへの回答</li>
                            <li>不正利用の検知・防止</li>
                            <li>法令に基づく開示（裁判所命令等）</li>
                        </ul>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">3. 第三者提供</h3>
                        <p>当社は、法令に基づく場合または事前にユーザーの同意を得た場合を除き、取得した個人情報を第三者に提供しません。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">4. 外部サービス</h3>
                        <p>本サービスは以下の外部サービスを利用する場合があります:</p>
                        <ul className="list-disc pl-5 mt-2 space-y-1">
                            <li>Anthropic Claude / Google Gemini API（設定された提供元でAI図面解析）</li>
                            <li>Amazon Web Services（インフラ。日本リージョン）</li>
                        </ul>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">5. データの保管・セキュリティ</h3>
                        <p>取得したデータは暗号化した上で国内データセンターに保管します。アクセスは最小権限の原則に従い管理し、定期的にセキュリティ監査を実施します。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">6. データの削除</h3>
                        <p>ユーザーは当社窓口（下記）にご連絡いただくことで、アカウントおよび関連データの削除を請求できます。削除は受付から30営業日以内に対応します。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">7. Cookie</h3>
                        <p>本サービスは認証に必要な Cookie を使用します。ブラウザ設定で Cookie を無効にした場合、一部機能が利用できなくなります。</p>
                    </div>

                    <div>
                        <h3 className="font-semibold text-base mb-2">8. お問い合わせ</h3>
                        <p>プライバシーに関するお問い合わせは、サービス内のサポートフォームよりご連絡ください。</p>
                    </div>
                </section>

                <div className="mt-12 pt-8 border-t border-border flex gap-4 text-sm">
                    <Link href="/terms" className="text-blue-500 hover:underline">利用規約</Link>
                    <Link href="/login" className="text-muted-foreground hover:underline">ログインに戻る</Link>
                </div>
            </main>
        </div>
    );
}
