# 型枠CADを別のパソコンで再開する

2026年12月10日、日本時間の引き継ぎ。対象ブランチは `finish/cad-acceptance`。アプリ本体の検証対象は `58620029a026daabaa133a2fcd97c9eb61cf940e`。この版は、空の環境で最初の利用者が組織を管理できるローカル版。現場のデータは各パソコンで管理する。

## 取り出して起動する

WindowsではWSLのLinux端末で行う。今回の確認環境はDocker Engine、Docker Compose 5.7.0、Git、OpenSSL、flockを使用した。DockerはWSL内の `/var/run/docker.sock` で利用可能にする。Composeには `!reset` と `!override` の対応が必要。初回ビルドには依存パッケージのダウンロードが必要になる。

```bash
git clone --single-branch --branch finish/cad-acceptance https://github.com/syou0313-tech/formwork-cad.git
cd formwork-cad
git rev-parse HEAD
./scripts/local-cad start
./scripts/local-cad admin
```

最後のコマンドは初回だけ実行する。組織名、メールアドレス、自分で決めたパスワードを端末に入力する。パスワードは非表示。登録後は同じパソコンのブラウザで `http://127.0.0.1:3840/login` を開く。すでに組織や利用者がいるデータベースでは初期登録を拒否する。

起動状態は `./scripts/local-cad status` で確認する。利用を終えるときは `./scripts/local-cad stop`、再開は `./scripts/local-cad start`。案件と原本はこの構成専用のDockerボリュームに保存される。既存案件が入った現PCで再開する場合は、稼働中の試験をそのまま継続する。

## 環境変数と保存先

通常の起動に手入力する環境変数はない。起動スクリプトが `POSTGRES_PASSWORD`、`JWT_SECRET_KEY`、`CORS_ORIGINS`、`INVITATION_BASE_URL` を準備する。保存先は `${XDG_STATE_HOME:-$HOME/.local/state}/formwork-cad-local/local.env`。既存データの復旧時には、そのデータと対になる設定が必要になる。

外部AIを利用する場合の提供元設定名は `AI_PROVIDER`、`ANTHROPIC_API_KEY`、`GEMINI_API_KEY`。ローカル起動時は別環境の契約キーを引き継がない。図面の外部AI読取は、この案件で利用を認められた組織の設定と対象図面を確認してから行う。PDFの文字による資料判定、DXFの取込、編集、積算、帳票確認は外部AIの鍵なしで実行できる。

## 別PCでの検証

1. ログインして試験案件を作る。「図面を保管する」で `frontend/e2e/fixtures/material-plan.pdf` を選び、「資料の種類・頁を確認」を開く。2頁分が表示され、伏図と人による確認が必要な頁を区別できる。このPDFは文字見出しだけで作った人工資料。
2. 寸法が0.8×0.8×3.5 mと0.5×0.5×3.0 mの独立した柱2本を間隔を空けて置く。型枠面積は17.20㎡、コンクリート体積は2.99㎥。面積の安全率を1.10にして承認すると18.92㎡。画面、CSV明細の合計、Excel、根拠書PDFで照合する。
3. 画面側の自動試験はNode.js 22を使い、次の順に実行する。

```bash
cd frontend
npm ci
npx next typegen
npx tsc --noEmit --incremental false
npm run lint
npm test -- --run
npm run build
```

サーバー試験はリポジトリルートの `.github/workflows/ci.yml` の `backend-test` と同じ構成を使う。Python 3.11、PostgreSQL 17とPostGIS 3.5、Redis 7を用意し、開発・本番・3840番の利用者用データベースと分ける。使い捨てPostGISに `postgis` と `postgis_sfcgal` を有効化する。データベース作成と移行コマンドは同ジョブの `Run migrations` と `Create isolated test databases` にある。

```bash
cd backend
pip install -r requirements.txt -c constraints.txt
pytest tests/ -q --tb=short
```

サーバー用の試験接続は `DATABASE_URL`、`REDIS_URL`、`IMPORT_LOOP_TEST_DATABASE_URL`。最後の変数には、テスト専用のホスト名 `auditdb` とデータベース名 `formwork_test_import_loop` が必要。リポジトリ全体を参照できる作業場所で実行する。

実ブラウザ試験は、専用の空の試験環境でAPI、Redis、Celery、ビルドした画面を起動し、合成アカウントを作ってから行う。設定名は `PLAYWRIGHT_BASE_URL`、`E2E_EMAIL`、`E2E_PASSWORD`。表編集68件には `E2E_API_URL` も必要。実通信の画面統合試験には `FORMWORK_RUN_INTEGRATION`、`FORMWORK_TEST_API_BASE_URL`、`FORMWORK_TEST_EMAIL`、`FORMWORK_TEST_PASSWORD` を使う。実通信の明示的な有効化方法は `frontend/src/__tests__/integration/spatial_api.test.ts` を参照する。

```bash
cd frontend
npx playwright install --with-deps --only-shell chromium
npx playwright test e2e/drawing-plan.spec.ts --project=chromium --retries=0
```

主要操作一式のコマンドは同じCIファイルの `Verify editing, calculation, approval and reports in Chromium` にある。GitHubの設定ではこの作業ブランチへのpushだけで当該ジョブは起動しない。

## 確認済みの結果

| 対象 | 実行結果 |
| --- | --- |
| ローカル起動・初回登録 | 5サービスの正常起動と、WSL・Windowsの両方からログイン画面の応答200を確認。配布イメージの対話端末で初回登録成功、2回目の登録拒否、認証成功を確認。組織所有者の初回登録・ログイン・組織名変更に関する11件成功。 |
| 数量と帳票 | 独立柱2本の18.92㎡、2.99㎥を手計算と照合。CSV・Excel・PDFの出力を開いて明細を照合。 |
| 開口のある壁の積算 | 直交壁の矩形開口で修正前63.90㎡、修正後62.98㎡。修正後は手計算と一致。接触・体積・数量根拠など関連88件成功。 |
| 図面の取込・読取 | 配列を使ったDXFの柱6本を、中心座標と日本語を保って再出力。人工PDFの失敗時の通知、再試行、部材確認から内訳書保存まで確認。資料判定・読取関連104件成功。 |
| 画面操作 | 配布ビルドで平面・立体、表編集、進捗復帰、積算、承認、提出帳票の6件成功。表編集68件は初回57件と接続断後の同一11件の再実行で成功。2種類の画面幅で管理画面等18操作、画面例外0件、意図しない書き込み0件。 |
| 画面側の自動試験 | 資料確認画面追加前の全体試験は112ファイル・1,595件成功。追加後は取込ウィザード38件、型検査、配布ビルド成功。配布イメージ上のChromiumで、ログイン・案件作成・PDF保管・キーボードでの2頁確認を通す試験も1件成功（7.7秒）。 |

## 継続中・次の着手箇所

1. サーバー全体試験は `2b8d13efe3481e0733153e58e97090e46fcd17d5` を固定し、440ファイルを4分割して現PCで実行中。各組の終了値と成功・失敗・省略・想定失敗の件数を集計する。最初の全体試験で不合格だった1件は合成アカウント設定の修正後、対象44件で成功。以前の想定失敗16件については資料判定・開口の個別試験で解消を確認した。全体の最終判定は別に行う。
2. 保存済み基準との数量照合は、壁の修正を含む `7cc9e21a2270e9fe5060af0f41ff95076e4dd4c3` の6件を、外向き通信を遮断した環境で再計算中。日本時間06時19分に3件終了。1件目と3件目は保存値との差0件、2件目は5部材で保存数量に差があった。完走した3件の独立手計算・証跡の不一致は0件。まず5部材の差の原因と残り3件を確認する。
3. 完走結果を現PCで確認する場合、サーバー側は `/tmp/cad-handover-full-{0,1,2,3}.log` と `/tmp/cad-handover-exit-{0,1,2,3}`。数量照合は今回の専用作業場所にある `inspect-counts.py` と完走時の `counts.json` で集計だけを確認する。別PCではリポジトリだけで合成試験を再現できる。保存済み基準の再計算には、そのPCにも利用を認められた非公開入力・基準・依存イメージが必要。
4. 実図面に対する外部AIの読取精度は未測定。DXFの円弧付き閉輪郭は取込が理由付きで停止する。今回の公開範囲はソースと合成試験までで、本番反映は別途判断する。
