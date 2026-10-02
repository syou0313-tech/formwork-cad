# 底受け面積の実装検証（2026-10-02）

続報：承認済みのNext 15・React 19・Fabric 7移行を実施。本番依存監査0件、CAD操作・底受け表示を確認。最新のfrontend検証は[移行記録](../2026-10-02-frontend-migration/README.md)を参照。以下は移行前の履歴と保存数量の照合記録。

## 堅牢化・実データの読取照合

`read_saved_quantities.py`はPostgreSQLのREAD ONLYトランザクションで、
固定正解データに対応する検証案件をメタデータから一意に選ぶ。
部材名・アカウント・案件UUIDを出力せず、再計算・外部API送信も行わない。
実行結果は`saved-quantities-result.json`。

開発環境の既定DB構成で再現（リポジトリルートから実行。キーは検証用ダミー）：

```sh
docker run --rm --network formwork-cad_default --entrypoint python \
  -e DATABASE_URL=postgresql+asyncpg://postgres:postgres@db:5432/formwork_dev \
  -e JWT_SECRET_KEY=read-only-verification-local-dummy-secret \
  -e REDIS_URL=redis://redis:6379/0 -e DEBUG=false \
  -e AI_PROVIDER=gemini -e GEMINI_API_KEY= -e ANTHROPIC_API_KEY= \
  -v "$PWD:/repo:ro" -w /repo/backend formwork-cad-backend \
  /repo/docs/verification/2026-10-02-bottom-formwork/read_saved_quantities.py
```

staleや不一致があれば終了1となる。今回の終了1はstaleによるもの。

- 364部材（FND 96 / COL 96 / FGB 172）の部材集合が固定正解と一致。
- 積算Aは11,607.07㎡、体積5,967.848㎥。部材別不一致0件。
- 保存採用数量は11,462.59㎡。QuantityReadServiceとquantity_snapshotの部材別読取が一致。
- 案件には「階高の変更」によるstaleがあるため、検証の総合判定は`passed=false`。
  数量一致だけで最新の確定値とは宣言しない。
- 底受けは364件未確定（根拠欠損363 / 手動ロック1）、全体合計はnull。
  既知分小計0㎡を「底受け不要の確定0㎡」と解釈しない。
  再計算・ロック解除・承認変更は行わない。

AI受信境界では、JSONとして読めてもイベントやdeltaが辞書でない応答を失敗として返す。
文字列でないtext_delta、完了イベント前の通信断も成功にしない。
frontendは`ignoreBuildErrors`を撤去し、ビルド時に型エラーがあれば停止する。
CIにもfrontend全体テストと本番ビルドを追加。既存lintのcontinue-on-errorは維持。

### 依存監査と残る更新判断

ロックファイルはnpm 11で再生成し、既存package.jsonの範囲内で更新。
axios 1.20.0、PostCSS 8.5.28、Vitest 4.1.11へ互換更新した。
Next.js 14.2.35 / React 18.3.1 / Fabric.js 6.9.1は維持。
DockerとCIはサポート中のNode 22 LTSへ統一。Node 20はサポート終了のため使用しない。
Alpineのmuslではcanvas 3の配布バイナリが無く、ソースビルドに必要なPython/C++/Cairo/Pango等を
builderへ追加する。standaloneイメージにcanvasが含まれないことを確認し、
runnerへ不要なCairo/Pangoライブラリは追加しない。
[Node.jsサポート状況](https://nodejs.org/en/about/previous-releases)、
[canvas 3.2.3のビルド要件](https://github.com/Automattic/node-canvas/blob/v3.2.3/Readme.md)を確認。
`dependency-audit.json`にパッケージ名・範囲・公開アドバイザリを保存。
実キー・認証設定・顧客原本はスキャン入力や外部送信に使わない。

本番依存の通知は12件から6件（critical 2 / high 4）へ減少。
開発依存を含め11件（critical 2 / high 7 / moderate 2）が残る。
監査件数は依存パッケージ数であり、固有の脆弱性件数や実際の攻撃可能性とは区別する。

残る更新の具体案：Next.js / eslint-config-nextを15.5.27、React / React DOMと型を19系、
Fabric.jsを7.4.0へ移す。Next.js 16へ飛ばす案より移行範囲を抑える。
移行はfrontend内で行い、次の互換対応を同時に検証する。

1. `src/app/projects/[id]/page.tsx`のparamsを非同期引数契約へ対応。
2. `useFabricCanvas.ts`と`FabricCanvas.tsx`の図形原点を現行left/topへ明示し、
   右・中ボタン通知と選択順の既定変更を制御。
3. 型検査・全frontendテスト・本番ビルドと、2D描画／選択／移動／ズーム／開口の
   ブラウザー検証を通す。監査残件を再評価してから開発環境へ反映。
4. ExcelJSの開発依存uuid通知は別途互換性確認。強制overrideでメジャー版を差し替えない。

根拠：
[Next.js公式移行手順](https://nextjs.org/docs/app/guides/upgrading/version-15)、
[画像最適化の修正版アドバイザリ](https://github.com/vercel/next.js/security/advisories/GHSA-2xp9-vwfh-vxw4)、
[Fabric.js公式移行手順](https://www.fabricjs.com/docs/upgrading/upgrading-to-fabric-70/)。
Fabricの原点変更はCAD表示位置へ影響するため、依存だけを強制更新しない。

---

## 底受け実装時点の検証（再開前）

| 検証 | 結果 |
|---|---|
| backend関連14ファイル | 350 passed / 0 failed |
| 底受けパネル・既存内訳パネル | 27 passed / 0 failed |
| frontendローカルビルド | 成功 |
| frontend最終Dockerビルド | 成功・稼働devへ反映 |
| 実ブラウザー・合成案件 | タブ、部分小計、階絞込、部材選択が合格。ページ例外・API更新なし |
| 稼働API | bottom-formworkルートとレスポンス型の登録、healthのDB接続を確認 |
| Celery | 再起動後にpong |
| 全体TypeScript検査 | 既存のE2E依存不足・BreakdownPanel旧テスト・UndoRedo/storeの診断で未通過。今回変更ファイルの診断なし |

backend対象：`test_bottom_formwork.py`、`test_estimation_service.py`、
`test_spatial_calculation_v2.py`、`test_internal_breakdown_export.py`、`test_export_api.py`、
`test_v5_correction_layer.py`、`test_bottom_face_policy.py`、`test_edge_face_policy.py`、
`test_calculation_task_lifecycle.py`、`test_snapshot_restore.py`、`test_calculation.py`、
`test_org_scope.py`、`test_estimation_precision.py`、`test_audit_service.py`。

手計算の受入値：梁0.3×4mの下面1.20㎡（側面を含めない）、
4×5mのスラブに対象開口1㎡で下面19.00㎡、幅2m・斜長5m・踊り場2㎡の階段下面12.00㎡。
接触・開口閾値の境界、控除上限、不明接触、A式フォールバック、旧計算のキャッシュ迂回、
完全消滅0、承認後の係数適用前根拠保持、GET前後の行バージョン・根拠ID不変を検証した。

`browser-smoke.cjs` は既存の検証用Puppeteer/Chromiumを使う環境依存スクリプト。
合成Cookieと合成案件を使い、APIをブラウザー側で置き換える。更新リクエストは中断する。
実ユーザーへのログイン・実案件の数量更新は行っていない。
画像は最終稼働frontendの合成データ表示で、実案件の数量を表すものではない。

![底受けタブの合成データ表示](bottom-formwork.png)

実装時点の検証には全backend suiteの再実行と実案件原本を使う精度検証を含めていなかった。
後続の全体検証は末尾の堅牢化結果を参照。

## 通信中断後の再開検証（2026-10-02）

上の表は底受け実装時の記録。再開後、型検査の未通過を修復し、次を確認した。

| 検証 | 再開後の実測結果 |
|---|---|
| `npx tsc --noEmit --pretty false` | 終了0 |
| `npm test -- --run` | 142 passed / 5 skipped（18ファイル合格・1ファイルskip） |
| `npm run build` | 成功 |
| `docker compose -f docker-compose.dev.yml build frontend` | 成功。Node 20・`npm ci` |
| 反映後のfrontend | Node v20.20.2。合成案件browser-smokeが6項目合格 |
| `pytest tests/ -q` 初回全体実行 | 1595 passed / 5 failed / 16 skipped、1185.33秒 |
| 修正後のAI設定・Anthropic・底受け3ファイル | devコンテナで84 passed / 16 skipped、22.04秒 |
| `/repo:ro`を見せた別コンテナで同じ3ファイル | 100 passed / 0 skipped、30.21秒 |
| 稼働backend | health=`healthy`、DB=`connected`。底受けルート登録あり |
| `git diff --check` | 終了0 |

全体初回の失敗5件はすべて`test_ai_config.py`で、Gemini前提のテストが
Anthropicの開発環境設定を継承していた。AI設定テストのローカルfixtureで提供元と
ダミーキーを固定し、偽キーの接続失敗をモックすることで環境・外部APIへの依存を除いた。
修正後の3ファイルに失敗5件が含まれ、再検証で合格している。
16件のskipはリポジトリ根が見えない構成検証であり、読み取り専用mountで合格を確認した。
修正後に全体スイートを再度一括実行した結果ではない。

frontend修正はE2E用devDependencies、既存Member/Project型の使用、Map/Set列挙、
BreakdownPanelテストの必須引数。直接の本番用依存13件はHEADと同じ版を維持している。
frontendだけを`up -d --no-deps frontend`で反映し、backend/Celery/DB/ngrokは再作成していない。
実案件へのログイン・数量更新・原本の外部送信・本番配備は実施していない。

別課題：`npm audit --omit=dev`は本番依存12件（critical 2 / high 9 / moderate 1）を報告。
Next/Fabricを含む大幅更新の提案が出ており、今回の再開検証では対応していない。

## 堅牢化時の検査済み結果

| 検証 | 結果 |
|---|---|
| 訂正後のbackend全体（root可視・uploadは一時tmpfs） | 1622 passed / 0 failed / 0 skipped、1118.91秒 |
| Anthropicの受信境界（ネットワークなし） | 26 passed、4.27秒 |
| 互換依存更新後のfrontend全体 | 142 passed / 5 skipped、19.71秒 |
| 独立TypeScript型検査 | 終了0 |
| 型検査を有効にしたNext本番ビルド | 成功 |
| 稼働backend / Celery（修正反映後） | health healthy/db connected、worker pong |


backend分離検証の初回全体は1606 passed / 10 failed、1051.28秒。
9件はreadonlyマウントを図面保存先へ使ったこと、1件は開発DBを読むbaselineテストへ
test DBを指定したことによる検証環境の失敗だった。
訂正後は`DATABASE_URL=formwork_dev`（baselineのみ保存値を読取）、conftestで
通常テストを`formwork_test_dev`へ分離、`/app/uploads`は一時tmpfsで再検証する。
再計算／baseline更新フラグは指定せず、顧客図面・保存数量へ書き込まない。

変更対象frontend5ファイルのlintは終了0。adminの既存useEffect依存警告1件は残る。

開発frontendの反映前イメージを`formwork-cad-frontend:before-robust-20261002`へタグ付けして保持。
反映後に不具合があれば、旧タグをlatestへ戻してfrontendだけ再作成できる。

```sh
docker image tag formwork-cad-frontend:before-robust-20261002 formwork-cad-frontend:latest
docker compose -f docker-compose.dev.yml up -d --no-deps frontend
```

| 反映検証 | 結果 |
|---|---|
| 最終Dockerビルド | 成功・Node 22 LTS・型検査有効 |
| 更新後の稼働frontend | Node v22.23.3、合成案件の6チェック合格 |

`browser-result.json`と更新後の`bottom-formwork.png`に結果を保存。

訂正後の全件再実行は終了0。構成検証16件と追加受信境界6件を含め合格。
既存google.generativeaiの非推奨警告1件は残る。
集計結果は`verification-summary.json`。保存数量の照合はstaleのためpassed=falseであり、
テストスイートの合格とは別の判定として保持する。
