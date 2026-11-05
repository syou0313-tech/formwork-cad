# 監査報告（担当: sec-auth）認証・セッション・公開面の入口

- 対象: `/home/syou/Projects/formwork-cad`（branch `codex/cad-preflight-bottom-audit` の作業ツリー）
- 実施日: 2026-11-05
- 方法: コード読解と、監査専用の隔離環境（画面 `http://127.0.0.1:3811`／API 直 `http://127.0.0.1:8811`）での実測。稼働中の試用環境（3800 / 8800 / 公開 URL）へは一切送信していません。
- 使用した合成アカウント: 組織 c・d のみ。接続元ヘッダは `198.51.100.11`（制限の実証は `203.0.113.x`）。外部 AI は呼んでいません。
- 秘密情報の扱い: 署名鍵・パスワード・トークン・顧客のメールアドレスと利用者 ID の値は本書に書いていません（ファイル名と行番号で示します）。

用語の言い換え（初出のみ）:
署名付きトークン（JWT）／更新トークン（リフレッシュトークン＝ログイン状態を延長するための長寿命トークン）／クッキー（cookie）／接続制限（レートリミット＝一定時間あたりの回数上限）／接続元の転送ヘッダ（X-Forwarded-For）／別配信元からの呼び出し許可（CORS）／偽造リクエスト（CSRF＝別サイトから利用者のブラウザに操作を送らせる攻撃）／スクリプト注入（クロスサイトスクリプティング）／サービス妨害（大量・細工した要求で止める攻撃）／公開接尾辞リスト（ブラウザが「同じサイトか」を判定する公式の一覧）。

---

## 概要

認証の骨格（HttpOnly クッキー、SameSite=Lax、毎リクエストの DB 照合、更新トークンの回転、アルゴリズム固定、未処理例外の定型化、認証なし API が 8 本だけ）は堅実で、実測でも崩れませんでした。一方で、**試用が開発構成（DEBUG=true・署名鍵が既定値）のまま公開されている**ことと、**入口まわりの手書き部品（ログイン画面の戻り先・Next 側の手書き認証プロキシ・招待の役割検査）**に、実際に成立する問題が集中しています。

最優先は次の 4 点です（いずれも隔離環境で成立を確認済み）。

1. 署名鍵が既定値のため、利用者 ID さえ分かればパスワードなしで本人になれる。顧客アカウントの利用者 ID は push 済みの `HANDOFF.md` に記載があり、組織内の誰でも他人の ID を一覧で取得できる。
2. ログイン画面の戻り先（`redirect`）に `javascript:` や外部 URL を入れたリンクを踏ませてログインさせると、被害者の権限でスクリプトが動く／外部へ飛ばせる。
3. 画面経由のログインは全利用者が 1 つの接続制限枠（10 回/分）を共有しており、誰でも 10 回の誤ログインで全員をログイン不能にできる。逆に他の経路の制限は転送ヘッダの付け替えで回避できる。
4. 管理者（admin）が招待で所有者（owner）を作れ、作られた owner は製品の画面・API からは誰も外せない。

業務の流れを止めないために、アカウント管理（パスワード変更・再設定、停止、役割変更、削除）を画面だけで完結させる整備を、防止策の積み増しより優先して推奨します。

---

## 良い点（根拠つき）

1. **役割・所属・削除は DB が正で、即時に効く。** トークン内の役割・組織を書き換えても無視されました（member-d を「role=owner・他組織」で自作 → `/api/auth/me` は DB どおり member／組織 d）。利用者を削除すると、発行済みのアクセストークンは直後に 401「ユーザーが見つかりません」、更新トークンも 401（`backend/src/api/deps.py:52-67`、実測）。削除された利用者が作った案件は組織に残りました。
2. **トークン検証は固く、既知の抜け道は通らない。** 署名なし（alg none）、別アルゴリズム（HS384/HS512）、鍵違い、空の鍵、期限切れ、期限なし、種別違い（更新用を認証用に提示）はすべて 401（実測 9 通り）。`backend/src/core/security.py:109` が `algorithms=["HS256"]` に固定。python-jose 3.3.0 の既知脆弱性（公開鍵を共通鍵として使わせる混同、暗号化トークンの展開爆弾）は、共通鍵＋アルゴリズム固定＋`jwt.decode` のみ使用（`grep` で `jwe` の利用 0 件）のため該当しません。
3. **トークンはブラウザのスクリプトから読めない。** ログイン状態の Chromium で `document.cookie` は空、localStorage は 0 件、sessionStorage は起動演出の印 1 件だけ（実測）。
4. **別サイトからの操作は通らない。** クッキーは `HttpOnly; SameSite=lax; Path=/`。Chromium で別サイトのページから資格情報つき取得を試すとクッキーは付かず（`cookieSent:false`）、同一オリジンでは付く（対照）。JSON 以外の本文は backend が 422 で拒否（PUT `/api/organizations/current` を text/plain で送って確認）。GET ルート 47 本のハンドラを機械走査し、書込らしき呼び出しがあったのは積算の進捗配信 1 本だけで、中身は読取用の commit でした（呼び出し先の処理の中までは追っていません）。
5. **認証なしで届く API は 8 本だけ。** 全 119 ルートの依存関係を機械走査（`/`、`/api/health`、`/api/master-data`、`/api/auth/login`、`/api/auth/refresh`、`/api/invitations/verify|accept|accept-transfer`）。API 仕様の画面（`/docs`・`/redoc`・`/openapi.json`）は公開経路相当（3811）からは届かず、パスの細工 5 通りでも 307（ログインへ）か 404。旧い静的ファイル（`test.html` 等）も配信されません。
6. **DEBUG=true でも内部情報は応答に出ない。** 未処理例外 2 種（UUID でない利用者 ID、DB の桁あふれ）とも `{"error":{"code":"INTERNAL_ERROR","message":"内部エラーが発生しました"}}` だけ（スタックトレース・SQL・パスなし）。
7. **更新トークンは回転し、旧トークンは即失効。** 回転後の旧トークン再提示は 401、ログアウトで提示分は DB から削除（実測）。
8. **招待トークンは十分に強い。** 64 文字（384 ビットの乱数）、24 時間、1 回限り（再受諾は 400）。招待の検証 API は有効なトークンを持つ人にだけメール・組織名・役割を返し、使用済み・不在は理由だけ。
9. **パスワードは bcrypt（コスト 12）。** 隔離 DB の全 28 件が `$2b$12$`。
10. **ログイン（https 経由）ではクッキーに Secure が付く。** 手書きプロキシ経由でも `X-Forwarded-Proto: https` で `Secure` 付与を確認（2026-08-16 の是正は有効）。
11. **本番構成には既定鍵での起動拒否が実装済み。** `backend/src/config.py:183-190` と `validate_production_settings`（DEBUG=false の時だけ発火）。仕組みはあるのに、試用が開発構成で動いているため効いていない、というのが現状です。
12. **CORS の正規表現は完全一致。** `https://<公開URL>.evil.example.com` や http は許可されませんでした。
13. **画面の入口の番人（middleware）が破られても、データは出ない。** 未ログインで `/projects`・`/admin`・`/settings/users` を開くと 307 でログイン画面へ。でたらめなクッキー（`access_token=x`）を付けると画面の殻（約 8KB の HTML）は返りますが、データは API が 401 で拒否します（守りの本体は backend 側にあります）。
14. Backend テストは 2,212 passed / 18 skipped（終了 0）。認証・招待・越権のテスト（`test_auth.py`、`test_invitations.py`、`test_security_hardening.py`）があります。ただし接続制限はテストで無効化されており（`tests/conftest.py:32`）、Next を通る経路は自動試験の外です（指摘 03 が見逃された理由）。

---

## 指摘（重大度順）

### sec-auth-01【critical】署名鍵が既定値のまま公開されており、利用者 ID だけで本人になれる

**根拠**
- 稼働スタックの署名鍵は `backend/src/config.py:20` の定数 `DEFAULT_JWT_SECRET_KEY` と一致（与件）。原因は `backend/.env` の `JWT_SECRET_KEY` の値そのものが既定値と同じ文字列であること（値は出さず真偽だけ確認: 「項目あり: True／既定値と一致: True」）。backend は作業ディレクトリ `/app`（＝bind mount された `backend/`）の `.env` を pydantic が読むため、この項目は実際に効いていますが、中身が既定値なので結果は同じです。DEBUG=true のため起動時の検証（`config.py:139-140`）は走りません。
- 隔離環境（同じ鍵条件: `JWT_SECRET_KEY == DEFAULT: True`）で、ログインもパスワードも使わずに、標準ライブラリだけで自作したトークンを提示 → `GET http://127.0.0.1:3811/api/auth/me` が **200**（owner-d 本人として応答）。利用者一覧・案件一覧も 200。期限を 10 年後にしたトークンも 200。
- 必要なのは `sub`（利用者 ID）だけ。`org_id`・`role` は何でもよい（DB を引くため）。
- 鍵が当たっているかは外から 1 回で確かめられます: 鍵違いは「無効なトークンです」、鍵が正しく ID が不在なら「ユーザーが見つかりません」（どちらも 401・文言が違う。実測）。
- 利用者 ID の入手経路:
  - 組織内の誰でも: `GET /api/organizations/current/users` は役割検査がなく（`backend/src/api/organizations.py:103-128`）、最下位の member-c で全員の ID・メール・役割を取得できました。その ID で owner-c のトークンを自作し、owner 専用の組織名変更が **200**（本物の member-c では 403）。変更は元に戻しました。
  - リポジトリを読める人: `HANDOFF.md` 440〜449 行に、顧客アカウントのメールアドレスと利用者 ID（`users.id`）が SQL の形で記載され、`origin/main` と `origin/feat/jww-tiled-import` に push 済み（`git grep` で各 1 件）。鍵（`config.py`）も同じリポジトリにあります。リポジトリは非公開（`gh repo view`: PRIVATE）。
  - 未認証の第三者が API から ID を得る経路は見つかりませんでした（認証なし 8 本を確認）。ID は乱数（uuid4）で総当たりは不可能です。
- 同じ鍵から組織別 AI キーの暗号鍵も導出されます（`backend/src/core/crypto.py:21`）。鍵が既定値である以上、DB やバックアップを見られる人には暗号化が効きません。

**影響**
- リポジトリの閲覧権を持つ人・ツール、組織内の利用者、過去に在籍した人は、パスワードを知らなくても顧客（owner）を含む任意の利用者として公開 URL に入れます。パスワードを変えても、利用者を消しても（残っている別の利用者の ID で）止まりません。止める手段は鍵の交換だけです。
- 図面・数量・単価・帳票の閲覧と改ざん、招待の発行による居座りが可能になります。
- 「未認証の第三者」が成立させるには利用者 ID の入手が要る、という条件つきです（ID は秘密として設計されておらず、ログ・応答・文書に普通に出る識別子です）。

**調整案（推奨の順）**
1. 【即時・稼働反映＝承認と計画が要る領域】稼働スタックの署名鍵を乱数に替える。`backend/.env` の `JWT_SECRET_KEY` を `openssl rand -hex 32` の出力に置き換え、worker の実行中タスクが 0 であることを確認してから backend と celery-worker を再起動。副作用は 2 つ: 全員が再ログインになる／`organization_settings` に保存済みの組織別 AI キー・モデル名は復号できなくなり再入力が要る（事前に件数を確認）。
2. 【恒久】既定鍵のままでは DEBUG の値に関係なく起動を拒否する（ローカル開発だけ `ALLOW_INSECURE_DEV_KEY=true` で明示許可）。`config.py` の検証を DEBUG 分岐の外へ出す。
3. 暗号鍵を署名鍵から分ける（`SECRETS_ENCRYPTION_KEY` を新設し、旧鍵でも復号できる移行期間を MultiFernet で持つ）。以後は署名鍵を気軽に交換できます。
4. 利用者ごとの失効番号（`users.token_version`）をトークンに入れ、個人単位で全トークンを無効にできるようにする（スキーマ変更＝承認と計画が要る領域）。
5. `HANDOFF.md` の該当行から利用者 ID を消す（履歴には残るため、1 が本筋）。今後は利用者 ID・メールを引き継ぎ文書に書かない。
6. 試用を本番構成（`docker-compose.prod.yml`・DEBUG=false）へ移す（指摘 08 と同じ対処）。

**目安**: M（1 だけなら S。ただし稼働反映の承認が要る）

---

### sec-auth-02【high】ログイン画面の戻り先に細工したリンクで、ログイン直後に被害者の権限でスクリプトが動く／外部へ飛ぶ

**根拠**
- `frontend/src/app/login/page.tsx:13` `const redirect = searchParams.get('redirect') || '/projects';`、同 35 行 `window.location.href = redirect;`、同 24 行 `router.push(redirect);`。値の検査がありません。
- Chromium（隔離環境 3811）で `/login?redirect=javascript:fetch('/api/organizations/current/users',…)` を開き、通常どおりログイン → 注入したスクリプトが実行され、被害者（owner-c）の権限で利用者一覧 4 件を読み取り（`marker: "read 4 users as 127.0.0.1"`、`title: "INJECTED-SCRIPT-RAN"`）。画面はログイン画面のままで、利用者からは何も起きていないように見えます（`shots/sec-auth-login-redirect-javascript.png`）。
- `redirect=https://phish.example.invalid/relogin` と `redirect=//phish.example.invalid/relogin` では、ログイン直後にその外部 URL へ遷移しようとしました（要求は試験側で中止）。

**影響**
- 攻撃者は「本物のサイトのリンク」を送るだけで済みます。利用者がいつもどおりログインすると、その人の権限で案件・図面・数量の読み出しと変更、招待の発行（＝攻撃者のアカウント作成）ができます。クッキーは読めなくても、同じ画面の中から API を呼べるためです。
- 外部誘導では「セッションが切れました。もう一度入力してください」という偽画面でパスワードを取られます。

**調整案**
- `frontend/src/app/login/page.tsx` に戻り先の検査関数を入れる（推奨）: `new URL(value, window.location.origin)` で origin が自サイトと一致し、`/` で始まり `//`・`/\` で始まらないものだけを採用し、`pathname + search + hash` だけを使う。不合格は `/projects`。遷移は `router.replace()` に一本化し、`window.location.href = redirect` を撤去。`javascript:`、`https://…`、`//host`、`/\host`、空、通常パスの単体試験を足す。
- あわせて応答ヘッダで Content-Security-Policy を配信し、`javascript:` の実行を二重に止める（指摘 14）。

**目安**: S

---

### sec-auth-03【high】画面経由のログインは全員が 1 つの制限枠を共有（10 回/分で全員ログイン不能）。他の経路の制限は転送ヘッダの付け替えで回避できる

**根拠**
- `frontend/src/app/api/auth/login/route.ts:42-49` は backend へ `Content-Type` と `x-forwarded-proto/host` だけを渡し、接続元の転送ヘッダを渡しません。`backend/src/core/rate_limit.py:26-36` は転送ヘッダが無ければ接続元（＝frontend コンテナ）を鍵にします。
- 実測（3811・手書きログインプロキシ）: 毎回ちがう接続元ヘッダで誤ログインを連投 → 10 回は 401、**11 回目が 429**。その直後、正しい資格情報（owner-c）でも **429**（`{"error":"Rate limit exceeded: 10 per 1 minute"}`）。同じ瞬間、backend 直（8811）は通常どおり 401。＝画面経由のログインは世界中で 1 分 10 回の共有枠です。
- `frontend/src/app/api/auth/me/route.ts:7-11` と `logout/route.ts:7-12` も cookie しか渡さないため、同じ理由で「全員共有の 300 回/分」になります（コード読解。他担当の画面試験を巻き込むため枯渇の実行は見送り。3811 の `/api/auth/me` が手書きプロキシで応答していることは本文 `null` で確認）。`me` プロキシは backend の 429 を 401 に変換するので、枯渇中は全員が「未ログイン」と判定されログイン画面へ戻されます。
- 逆方向（回避）: rewrite を通る経路では、利用者が付けた転送ヘッダがそのまま backend に届き、左端の値が鍵になります。3811 で `/api/auth/refresh`（30 回/分）を同じ値で 31 連投 → 31 回目 429、**値を変えると 401**、「偽の値, 元の値」の形でも 401。転籍受諾（5 回/分）も同じ（同じ値は 6 回目から 429、値を回すと 7 回すべて通過）。backend 直（8811）のログインも同じ（11 回目 429 → 値を変えると 401）。
- ngrok の公式文書: 既存の `X-Forwarded-For` があれば「末尾に追記する」「末尾の値を使うこと」。backend は先頭を使う（`rate_limit.py:33`）ため、公開経路でも左端は攻撃者が決められます（ngrok 実経路では未実測）。
- 429 の応答は統一エラー形式ではなく英語の文字列で、画面には「ログインに失敗しました」としか出ません（指摘 11）。

**影響**
- 第三者が 1 分に 10 回の要求を送り続けるだけで、顧客を含む全員がログインできません。5 回/秒で `/api/auth/me` を叩けば、ログイン済みの人も画面を開くたびにログイン画面へ戻されます。試用の体験を外から止められます。
- 一方で、総当たり対策としての接続制限は、ログイン以外では実質効いていません。

**調整案（推奨: 1〜3 をまとめて実施）**
1. 手書きプロキシ 3 本（`frontend/src/app/api/auth/{login,logout,me}/route.ts`）を撤去し、他の API と同じ rewrite に一本化する（`/api/auth/refresh` は既に rewrite で Set-Cookie まで動いています）。ログアウト時の「クッキーを必ず消す」は backend へ移す（指摘 06）。これで指摘 12 も同時に解消します。
2. `rate_limit.py` の鍵を「信頼する中継の段数ぶん右から数えた値」に変える（設定 `TRUSTED_PROXY_HOPS`。ngrok 経由は 1）。`tests/test_security_hardening.py` の `TestClientIpKey` を更新し、Next を通した結合試験を 1 本足す。
3. 接続元に頼らない防御を足す: メールアドレス単位の失敗回数（Redis。5 回で 15 分、以後は段階的に延長）と、失敗ログインの記録（`org_audit_logs` か専用ログ）。現状、失敗ログインはアクセスログの 1 行以外に残りません。
4. 429 を統一エラー形式・日本語・`Retry-After` つきにする（`backend/src/main.py:54` の既定ハンドラを自前に差し替え）。

**目安**: M

---

### sec-auth-04【high】管理者（admin）が招待で所有者（owner）を作れる。作られた owner は製品からは外せない

**根拠**
- `backend/src/api/invitations.py:245-258` は「作成者が admin 以上か」と「役割名が有効か」しか見ません。受諾は招待の役割をそのまま付けます（同 584 行）。
- 実測: admin-c が `{"role":"owner"}` の招待を作成 → 200。受諾 → `role: owner` のアカウントが成立。その owner で owner 専用 API の権限判定を通過。
- 元の owner-c がその owner を削除 → 400「オーナーを削除することはできません」（`backend/src/api/organizations.py:165-169`）。役割を変える API はありません（`grep` で `.role =` の書込は転籍受諾だけ）。
- 画面の選択肢は「管理者・メンバー・閲覧者」だけですが（`frontend/src/app/settings/users/page.tsx:222-224`）、API は owner を受け付けます。

**影響**
- 管理者に任命された従業員（または管理者のセッションを奪った者）が、自分や外部の人を owner にできます。owner は利用者の削除と組織名の変更ができ、かつ誰からも削除されないため、顧客は自力で元に戻せません（DB の直接操作が必要）。

**調整案**
- `create_invitation` に「招待できる役割は作成者の役割まで。owner の招待は owner だけ」の検査を入れる（`ROLE_HIERARCHY` を使う 3 行ほど。転籍招待にも同じ検査）。試験を足す。
- あわせて、owner の交代と役割変更の API・画面を用意する（最後の owner は降格不可）。指摘 05 と同じ整備の中で行うのが効率的です。

**目安**: S（検査のみ）／役割変更の画面まで含めると M

---

### sec-auth-05【medium】アカウント管理が製品の中で完結しない（パスワード変更・再設定・停止・役割変更が無い。削除は画面に無く、条件により 500）

**根拠**
- パスワードを書き込む API は招待の受諾だけ（`grep get_password_hash` → `invitations.py:582` のみ）。変更・再設定の経路はありません。にもかかわらず案内文は「パスワードの再設定をご案内ください」（`invitations.py:277-278`）。
- 利用者の停止（`is_active`）と役割を変える API はありません（書込箇所 0）。
- 削除 API はありますが画面に入口がありません（`frontend/src/services/api.ts` の `organizationsApi` は取得と組織名更新だけ。画面実測で削除ボタン 0 個）。
- 削除が 500 になる条件を実測: 一時管理者が組織の AI モデル設定を保存 → owner-d がその管理者を削除 → **500「内部エラーが発生しました」**（ログ: `organization_settings_updated_by_fkey` の外部キー違反）。設定を解除すると削除できました。`import_sessions.created_by` も削除禁止（RESTRICT）で定義されています（現状このテーブルへの書込はコード上に無く 0 件）。
- 顧客へ渡した導入シート `docs/customer-materials/handover/onboarding-sheet.html`（と同 PDF。`.gitignore:87` で管理外・git 履歴にも無いことを確認）に、公開 URL・ログイン用メール・パスワードが平文で残っています。シートには「パスワードの変更をご希望の際は担当までご連絡ください」とあります。
- 組織の無効化フラグ（`organizations.is_active`）は認証で参照されていません（`deps.py`・`auth.py` に検査なし）。

**影響**
- パスワードが漏れた・忘れた時に、顧客も管理者も自分では直せません（DB の直接操作が必要）。運営が発行した初期パスワードが恒久のパスワードになり、運営側の平文の控えが残り続けます。
- 退職者の利用停止が確実にできません（停止機能なし、削除は画面に無く、条件により失敗）。契約終了した組織を止める手段もありません。

**調整案（推奨: 画面だけで完結させる）**
- 本人のパスワード変更（現在のパスワードを確認し、成功時に他の端末の更新トークンを失効）。
- 管理者による再設定リンクの発行（招待と同じ仕組み。24 時間・1 回限り。メール配送が無い現状はリンクを渡す運用）。
- 利用者の停止・再開、役割変更、削除の画面（`/settings/users`）。参照が残って消せない場合は 500 ではなく「停止」に誘導。外部キー 2 本を SET NULL にする（alembic の変更＝承認と計画が要る領域）。
- 初回の受け渡しは「招待リンク」に統一し、本人にパスワードを決めてもらう（平文のパスワードを紙・ファイルに残さない）。現行の導入シートは、本人がパスワードを変更できるようになった時点で破棄。
- `organizations.is_active` をログインと毎リクエストの判定に入れる。

**目安**: L

---

### sec-auth-06【medium】ログアウトしてもサーバ側のログイン状態が残る場合がある（更新トークンは最長 7 日・使うたび延長）

**根拠**
- `backend/src/api/auth.py:203-224` のログアウトは有効なアクセストークンが前提（`Depends(get_current_user)`）。実測: 更新トークンだけを提示（＝アクセストークンが 60 分で切れた後の状態）→ backend は 401。画面経路（`frontend/src/app/api/auth/logout/route.ts:31-35`）は `{"success":true}` を返してブラウザのクッキーだけ消します。**その後も同じ更新トークンで更新が 200**。
- ログアウト後も、発行済みのアクセストークンは期限（60 分）まで 200（実測）。
- 回転済みの旧い更新トークンが再提示されても、その利用者の他のトークンは失効しません（旧トークン再提示の後も最新のトークンで 200）。コードのコメント「使い回し検知の最小実装」（`auth.py:294`）に対し、検知後の処置がありません。
- 更新のたびに新しい 7 日が始まり、絶対的な上限がありません（`auth.py:298-302`）。更新トークンは DB に平文で保存（`refresh_tokens.token`）。「全端末からログアウト」もありません。

**影響**
- 1 時間以上あけてからログアウトした場合（よくある使い方）、利用者は「ログアウトした」と思っていても、盗まれた更新トークンは生き続け、使い続ける限り失効しません。共有の PC や、ログ（指摘 08）・検査画面（指摘 15）からの流出と組み合わさると効きます。

**調整案**
- ログアウトを認証不要にし、提示された更新トークンを DB から消して常にクッキーを削除する（アクセストークンが切れていても失効する）。
- 更新トークン: 再提示を検知したらその利用者の全トークンを失効／絶対寿命（例 30 日）／DB にはハッシュで保存／同時更新のための短い猶予（複数タブで片方だけ失敗して強制的にログイン画面へ戻る事象の予防）。
- アクセストークンを 60 分 → 15 分へ（自動更新が既にあるので体感は変わりません）。「全端末からログアウト」を追加。
- 個人単位の即時失効（指摘 01 の 4）と合わせると、パスワード変更時の全端末ログアウトも実現できます。

**目安**: M（スキーマに触れる部分は承認と計画が要る領域）

---

### sec-auth-07【medium】転籍招待が、他組織の利用者のパスワードを何度でも試せる口になっている

**根拠**（コード内コメントの「是正済み」を現在の実装で再確認）
- どの組織の管理者でも、登録済みの任意のメール宛に転籍招待を作れます（`invitations.py:281-297`。実測: admin-c → 組織 d の owner 宛に 200）。通常招待の応答差（登録済み 409／未登録 200）で、メールの登録有無も分かります（実測）。
- 「招待 1 枚あたり 5 回」は作り直しで戻ります（取り消し → 再作成 → 残り 4 回に復帰。実測）。
- 「5 回/分/接続元」は転送ヘッダの付け替えで越えられます（指摘 03。実測）。
- 相手が組織で唯一の owner の場合、正しいパスワードを入れると **409「唯一の owner のため移せません」** が返り、状態は何も変わりません（判定順: パスワード確認 `:765-790` → 唯一の owner 判定 `:806-823`）。＝副作用なしで正解が分かります（実測。owner-d の所属は不変）。
- 転籍の唯一の記録（`invitations.transferred_from_organization_id`）は、移動先の管理者が招待の取り消しで消せます（使用済み招待の DELETE が 200）。

**影響**
- 顧客組織の owner（多くは 1 人）のパスワードを、別組織の管理者が回数の上限なく試せます。弱いパスワードなら突破され、その組織の全データに届きます。唯一の owner でない利用者は、正解した時点で攻撃者の組織へ移されます（本人は自分の組織に入れなくなる）。

**調整案**
- 判定順を入れ替え、パスワードに依らない拒否理由（唯一の owner・同一組織・無効化）を先に返す。
- 失敗回数を「招待」ではなく「対象の利用者」単位で数え、一定回数で 24 時間受け付けない。同じ宛先への転籍招待の作成数にも上限を置く。
- 根本（翔さんの判断が要る設計論点。コード冒頭の「残っている設計上の論点」に対応）: 転籍は「本人がログイン済みの状態で承諾ボタンを押す」方式にし、未認証の口でパスワードを受けない。
- 使用済み招待は取り消せないようにする（記録の保全）。

**目安**: M

---

### sec-auth-08【medium】開発設定（DEBUG=true）での公開により、ログに招待トークン・パスワードのハッシュ・更新トークンが残る／招待経由のクッキーに Secure が付かない

**根拠**
- `backend/src/db/session.py:20,27` `echo=settings.DEBUG`。隔離 backend のログ（約 20 分で 26,534 行）に、SQL と束縛値が 2 重（テキストと JSON）で出力。`INSERT INTO invitations` の値に招待トークン 64 文字が全文、`INSERT INTO users` の値に bcrypt ハッシュが全文、`refresh_tokens` の値に更新トークンが「先頭 149 文字＋末尾 149 文字」で出ます。省略は 305 文字中 7 文字だけで、位置は組織 ID の途中に当たり（自分の合成トークンで計算）、同じログに組織 ID が出ているため復元できます。
- 招待の検証は `GET /api/invitations/verify/<トークン>` のため、アクセスログにもトークンが残ります。
- ログの回転設定がありません（`docker-compose.dev.yml` に `logging:` なし、`/etc/docker/daemon.json` なし）。ログは無制限に増えます。
- `backend/src/api/invitations.py:632,640,874,882` は `secure=not settings.DEBUG`。実測: `X-Forwarded-Proto: https` を付けて招待を受諾しても、クッキーに Secure が付きません（ログインは付く。`auth.py:56-66` と不統一）。
- `backend/src/main.py:75` の正規表現により、任意の `https://<何でも>.ngrok-free.(app|dev)` を資格情報つきで許可（実測: `Access-Control-Allow-Origin` がそのまま返り、PUT・DELETE の事前確認も 200）。現状は実害に至りません: `ngrok-free.dev` は公開接尾辞リストに載っており（作業ツリーの tldts 7.4.16 で確認）別サイト扱いのため、SameSite=Lax のクッキーは付きません（Chromium 実測）。ただし守りはこの 1 点だけです。
- DEBUG=true のため本番設定の検証（既定鍵の拒否）が走りません（指摘 01 の直接原因）。

**影響**
- ホストのログを読める人・ツール、ログを貼り付けた証跡から、未使用の招待（24 時間）と更新トークン（最長 7 日・延長可）が使えます。パスワードのハッシュはオフラインで試行できます。ログ肥大でディスクが埋まる可能性もあります。
- 招待から入った利用者のクッキーは Secure なし。`.dev` は一般的にはブラウザ側で https が強制されるため実害は限定的ですが、ドメインが変わると効かなくなります。

**調整案**
- 【推奨・稼働反映＝承認と計画が要る領域】試用を本番構成（`docker-compose.prod.yml`・DEBUG=false）へ移す。最低でも試用を出している backend・celery-worker に DEBUG=false を与える（指摘 01 と同時に実施）。
- コード側: SQL の出力を DEBUG から切り離す（`SQL_ECHO`・既定 false）／`_cookie_secure()` を共通化して招待 4 箇所にも使う／ngrok 用の正規表現を撤去し `CORS_ORIGINS` を実際に使う（指摘 16）／compose に `logging`（`max-size: 10m`、`max-file: 5`）。
- 反映時に、未使用の招待を取り消して再発行し、署名鍵の交換（指摘 01）で既存の更新トークンを無効にする。稼働コンテナの過去ログの扱い（保管か破棄か）を決める。

**目安**: M

---

### sec-auth-09【medium・未実行部分あり】未認証の要求が本文の解析まで届く。解析に使う部品に既知のサービス妨害がある

**根拠**
- 実測（3811・クッキーなし・無害な小さい本文）: 図面アップロード口へ境界の壊れた multipart を送ると **400「There was an error parsing the body」**、境界なしは 400「Missing boundary in multipart.」。正常な形だと 401。＝認証より先に本文を解析しています（JSON の口も同じで、未認証の壊れた JSON に 422）。
- 隔離 backend の版: python-multipart 0.0.6／starlette 0.35.1／fastapi 0.109.0。`reports/test-backend-pip-audit.log` に、これらの既知脆弱性が重複を除いて 17 件（fastapi 1・python-multipart 9・starlette 7。例: PYSEC-2024-38 → fastapi 0.109.1／python-multipart 0.0.7、starlette は 0.40.0・0.47.2 ほか）。一般的には、フォーム解析の Content-Type 処理で CPU を使い切らせるもの、ファイル名なしの部品をメモリに溜めさせるもの等です。
- 本文サイズの上限もありません（Next の rewrite・uvicorn とも未設定）。

**影響**
- 公開 URL から未ログインのまま、単一プロセスの backend を止められる可能性があります（積算・取込・画面のすべてが止まる）。

**未実行の範囲**: 妨害そのものは実行していません（共有の隔離環境を止めるため）。確定には、専用の使い捨てスタックで勧告の再現手順を 1 回流す必要があります。

**調整案**
- 依存を修正版へ更新（fastapi・starlette・python-multipart。`requirements.txt`・Dockerfile・CI を同時に更新して全試験。メジャー更新に当たるため計画が要る領域）。
- 入口の前段で止める: 公開 8 経路以外は、有効なアクセストークンのクッキーが無い要求を本文を読む前に 401 にする純 ASGI ミドルウェア＋本文サイズの上限（図面アップロード口だけ大きく、他は 1MB 程度）。

**目安**: M

---

### sec-auth-10【medium】招待リンクが、画面を開き直すと `http://localhost:3000/...` になり相手が開けない。転籍招待は案内だけあって作る画面が無い

**根拠**
- `backend/src/api/invitations.py:217-226` は要求の `Origin` ヘッダから招待 URL を組み立て、無ければ `INVITATION_BASE_URL`（既定 `http://localhost:3000/invite`。`backend/.env` と dev compose に項目なし）。ブラウザは同一オリジンの GET に `Origin` を付けません。
- Chromium 実測（admin-c・`/settings/users`）: 一覧取得の要求に `Origin` なし → 返るリンクは `http://localhost:3000/invite/<token>` → 「リンクをコピー」でクリップボードに入るのも同じ（`shots/sec-auth-settings-users.png`）。作成直後だけ正しいリンクになります。
- 有効期限の表示が 9 時間早い: API は時刻帯なしの協定世界時を返し、画面は `new Date()` でローカル時刻として解釈（`frontend/src/app/settings/users/page.tsx:261`）。実際の期限は表示より 9 時間後です（日本時間の端末）。
- 既存アカウント宛の招待は 409 で「所属を移す招待として作り直してください（allow_transfer=true）」と案内しますが、画面にその操作がありません（`invitationsApi.create` は email と role だけ。画面実測で該当の操作 0 個）。
- `/settings/users` と `/settings/organization` へはアプリ内に導線がありません（相互リンクのみ。コード内コメントにも「URL 直打ちで開く」）。

**影響**
- 管理者が後から招待リンクを送り直すと、相手は開けません（原因が分かりにくい）。転職者の受け入れは、案内どおりに操作できず止まります。

**調整案**
- 招待 URL をサーバで組み立てない（推奨）: API はトークンだけ返し、画面が `window.location.origin + '/invite/' + token` を作る。作成直後と一覧で同じ結果になります。
- 日時は協定世界時であることを明示して返す（末尾 `Z`）。まず招待の期限から直し、他の日時は別途まとめて確認。
- 409 の案内の直下に「所属を移す招待として作り直す」ボタンを置く。`/admin` か案件一覧のヘッダに「利用者管理」への導線を置く。

**目安**: M

---

### sec-auth-11【medium】入口の画面で、失敗の理由が利用者に伝わらない／利用規約・プライバシーポリシーがログイン前に読めない

**根拠**
- `frontend/src/store/useAuthStore.ts:62-74` は `data.detail` を読みますが、backend のエラーは `{"error":{"message":…}}`（`backend/src/core/error_handlers.py:30-41`）。Chromium 実測: 誤パスワード（401）、接続制限（429）、無効化（403）、メール重複（409）のいずれも画面は「ログインに失敗しました」だけ（`shots/sec-auth-login-wrong-password.png`、`sec-auth-login-429.png`）。
- `frontend/src/middleware.ts:9-15` の公開パスに `/terms`・`/privacy` がありません。ログイン画面のフッターの「利用規約」を未ログインで押すと `/login?redirect=%2Fterms` に戻されます（実測。`shots/sec-auth-terms-unauthenticated.png`）。招待の受諾画面には規約へのリンクがありません。`/favicon.svg` も同じ理由で未ログインでは 307。

**影響**
- 接続制限に掛かった人は理由が分からず再試行を繰り返します（指摘 03 の共有枠では全員に波及）。無効化されたアカウントの人もパスワード誤りと区別できません。
- 契約・同意の前提になる規約とプライバシーポリシーが、アカウントを作る前の人には読めません（顧客に最初に見える画面の不具合）。

**調整案**
- `useAuthStore.login` のエラー読み取りを `error.message` 優先に直す（招待ページの `readApiError` を共通化）。429 は「試行回数の上限に達しました。1 分ほど待ってからお試しください」。
- `middleware.ts` の公開パスに `/terms`・`/privacy`・`/favicon.svg` を足し、判定を前方一致から区切り単位の一致へ。招待の受諾画面に規約へのリンクと同意の一文を置く。

**目安**: S

---

### sec-auth-12【low】別サイトのページから、利用者のブラウザを別アカウントに入れ替えられる／強制ログアウトできる

**根拠**
- `frontend/src/app/api/auth/login/route.ts:40` は Content-Type に関係なく本文を JSON として読み、backend へ `application/json` で送り直します。Chromium 実測: 別サイトのページの自動送信フォーム（text/plain）→ owner-c としてログイン中だったブラウザが **member-c に入れ替わり**（`victimBefore: owner-c` → `victimAfter: member-c`）。backend 直なら同じ本文は 422 です。
- `logout/route.ts:31-35` は backend が拒否してもクッキーを消すため、別サイトからのフォーム送信で強制ログアウト（実測: 送信後 `/api/auth/me` が 401）。

**影響**
- 攻撃者が自分のアカウントに被害者を入れ替え、被害者が気づかずに図面をアップロードすると、攻撃者の組織に入ります。強制ログアウトは嫌がらせの範囲です。

**調整案**: 指摘 03 の 1（手書きプロキシの撤去）で解消します。加えて backend で、状態を変える要求の `Origin` が自サイトかを確認する共通の検査を入れると、今後の取りこぼしを防げます。

**目安**: S（指摘 03 と同時）

---

### sec-auth-13【low】登録の有無が応答時間で分かる／パスワード要件が弱い／アカウント単位の締め出しが無い

**根拠**
- 実測（8811・各 3 回）: 未登録のメールは約 8 ミリ秒、登録済み＋誤パスワードは約 240 ミリ秒（文言と状態コードは同一）。`backend/src/api/auth.py:120-126` が利用者の居る時だけ bcrypt を回すため。bcrypt は非同期処理の中で同期的に動きます。
- パスワード要件は 8 文字以上だけ（`invitations.py:557-561`）。`aaaaaaaa` で登録できました。80 文字で登録したパスワードは先頭 72 文字だけでログインでき、71 文字では 401（bcrypt 4.1.2 が 72 バイトで黙って切るため）。
- アカウント単位の失敗回数・締め出しはありません（`User` に該当列なし）。

**影響**: メールアドレスの登録有無を外から調べられます。弱いパスワードの利用者が総当たりに弱くなります（指摘 03・07 と組み合わさる）。

**調整案**: 利用者が居ない時もダミーのハッシュで照合して時間を揃え、bcrypt は別スレッドで実行。パスワードは 12 文字以上＋よく使われる文字列の拒否＋72 バイト超は明示的に拒否。締め出しは指摘 03 の 3。

**目安**: S

---

### sec-auth-14【low】応答に安全系のヘッダが無い／外部フォントを毎回読みに行く

**根拠**: 3811 の `/login` と `/api/health` の応答に、Content-Security-Policy・X-Frame-Options・X-Content-Type-Options・Referrer-Policy・Strict-Transport-Security・Permissions-Policy がいずれも無し。`X-Powered-By: Next.js`、`server: uvicorn` が出ます。`frontend/next.config.mjs` に `headers()` なし。`frontend/src/app/globals.css:1` が `https://fonts.googleapis.com/…` を読み込み（全ページで外部要求を実測。`layout.tsx` は既に `next/font` で同じ書体を同梱）。

**影響**: 指摘 02 のような注入に対する二重の守りが無く、画面の埋め込み（クリック誘導）も防いでいません。外部フォントは表示の遅延要因で、プライバシーポリシーに記載のない第三者への接続です。

**調整案**: `next.config.mjs` の `headers()` で上記ヘッダを配信し、`poweredByHeader: false`。`globals.css` の `@import` を削除して `next/font` に一本化。

**目安**: S

---

### sec-auth-15【low】ホスト内に、認証なしで中身が見える口が複数ある（ngrok の検査画面・backend 直・DB・Redis）

**根拠**
- `docker ps`: 稼働スタックは `0.0.0.0:4041`（ngrok の検査画面）、`0.0.0.0:8800`（backend 直）、`0.0.0.0:5434`（DB）、`0.0.0.0:6379`（Redis）、`0.0.0.0:3800` を公開。`docker-compose.dev.yml` の `ports` に `127.0.0.1:` の指定なし。Redis に認証の指定なし。
- `ngrok.yml` の項目は `version / tunnels.frontend.{proto, addr, description, domain}` だけで、検査の無効化（`inspect: false`）がありません。ngrok の公式文書によると、検査画面は全要求・応答の「ヘッダ、本文」を表示し、再送もできます。＝ログイン要求の本文（平文のパスワード）とクッキーが検査画面に残ります。
- backend 直では `/docs`・`/openapi.json` が 200（隔離環境 8811 で確認）で、転送ヘッダは無条件に信用されます（指摘 03）。
- ngrok コンテナは `env_file: ./backend/.env` で DB 接続文字列・署名鍵・AI キーまで受け取っています。`backend/.env` の権限は 777。ngrok のイメージは `latest` 指定。
- 到達範囲: WSL のネットワークは `nat`（`wslinfo --networking-mode`）のため、既定では同じ PC（Windows と WSL）の中からだけ届きます。Windows 側の転送設定は未確認です。

**影響**: 同じ PC で動く別のプログラムや利用者から、顧客のパスワード・セッション・DB の中身が見えます。PC の設定変更（ネットワーク方式の変更・転送の追加）で社内 LAN に広がります。

**調整案**（稼働反映＝承認と計画が要る領域）: `ports` を `127.0.0.1:` 付きにする（DB と Redis は外に出す必要が無ければ削除）。`ngrok.yml` のトンネルに `inspect: false`。ngrok には `NGROK_AUTHTOKEN` だけを別ファイルで渡す。`chmod 600 backend/.env`。ngrok イメージの版を固定。

**目安**: S

---

### sec-auth-16【low】設定したつもりで効いていない項目がある（CORS_ORIGINS・JWT_ALGORITHM・backend の宛先が 2 系統）

**根拠**
- `backend/src/main.py:64-84` は許可する配信元を固定の一覧（localhost:3000/3001 等）と正規表現で作り、`settings.CORS_ORIGINS` を読みません（`grep` で参照は `config.py` だけ）。実測: 環境変数 `CORS_ORIGINS` の値（`http://localhost:3811`）を名乗っても許可ヘッダは返りません。一方 `config.py:193-196` と `docs/production-deploy.md` は本番でこの値を必須としています。
- `config.py:119` `JWT_ALGORITHM` は未使用（`security.py:16` が固定値）。
- frontend は backend の宛先を 2 つの環境変数で持ちます（rewrite は `BACKEND_INTERNAL_URL`、手書きプロキシは `BACKEND_URL`）。

**影響**: 運用者は「配信元を絞った」と思っても実際は変わりません。片方の環境変数だけ直すと、ログインだけ／API だけ壊れます。

**調整案**: `main.py` で `settings.CORS_ORIGINS` を実際に使い、固定の一覧と ngrok の正規表現を撤去。未使用の `JWT_ALGORITHM` を削除。宛先は指摘 03 のプロキシ撤去で 1 系統になります。

**目安**: S

---

### sec-auth-17【low】利用者一覧が全役割に ID・最終ログイン日時まで返る／稼働確認の口が内部の例外文を返す

**根拠**: `backend/src/api/organizations.py:103-128` に役割検査なし（member-c で全員の `id`・`email`・`role`・`last_login_at` を取得。同種の `/api/admin/users` は 403）。`backend/src/api/health.py:18-23` は DB 障害時に `"error": str(e)` を 200 で返します（未認証で届く口。コード読解）。

**影響**: 指摘 01 の材料（利用者 ID）が誰にでも渡ります。DB 障害時に接続先などの内部情報が外に出る可能性があり、監視も 200 のため異常に気づけません。

**調整案**: 一覧は管理者以上に限定するか、一般の利用者には氏名と役割だけ返す。稼働確認は異常時 503 とし、例外文はログにだけ出す。

**目安**: S

---

### sec-auth-18【info】依存部品の既知脆弱性のうち、入口に関わるものの該当性

**根拠と評価**
- Next.js 15.5.27（`frontend/package.json:18`）。`reports/test-frontend-npm-audit.log` の 2 件について、公式勧告によると: 画像最適化の遠隔コード実行は「glibc 系の Linux」で「sharp が 0.35.5 未満」の時（作業ツリーの lock は sharp 0.35.5、`frontend/Dockerfile` は `node:22-alpine`）、Server Actions のサービス妨害は「Server Action を 1 つ以上使うアプリ」だけ（`'use server'` は 0 件）。＝現状は条件を満たさない見立てです。稼働イメージ内の sharp の版は未確認。`/_next/image` は未ログインで届きますが、外部 URL は拒否、ローカル画像も 400 でした。
- python-jose 3.3.0 の 4 件（PYSEC-2024-232/233、PYSEC-2025-185、PYSEC-2026-4298）は、暗号化トークンの復号と公開鍵利用時の混同に関するもので、本製品の使い方（共通鍵・アルゴリズム固定・復号機能は不使用）には該当しません（良い点 2）。ただし修正版が出ていない勧告があり、保守が止まり気味の部品です。

**調整案**: Next を 15.5.28 以上へ（マイナー更新）。python-jose は認証まわりを触る機会（指摘 01・06）に PyJWT へ置き換え。

**目安**: S〜M

---

## 未確認範囲

1. **稼働中の試用環境そのもの**には触れていません。次は読取の SQL 数本で確定できます（主担当または翔さんが稼働 DB で実行）:
   - `HANDOFF.md` 440〜449 行に書かれた利用者 ID が今も `users` にあるか。
   - 開発用スクリプト由来のアカウントが残っていないか・有効か（`@example.com` のメール、`00000000-…`・`11111111-…` で始まる ID）。以前の記録では、`admin@example.com` は 2026-06-11 に無効化、`demo@example.com`（owner）は強いパスワードへ変更済みとあります（`REPORT.md:1224`、`HANDOFF.md:1393`）が、現在の状態は検証していません。
   - `organization_settings` の件数（署名鍵を替えると再入力が要る数）と、未使用の招待の件数。
   - 稼働コンテナの過去ログに残っている招待トークン・更新トークンの量。
2. **ngrok を通る実経路**での転送ヘッダの挙動は公式文書の記載に基づきます（実経路では未実測）。ngrok ダッシュボード側の設定（接続元の制限、通信の全文保存など）も未確認です。
3. `/api/auth/me`・`/api/auth/logout` の共有枠（300 回/分）の枯渇は、他担当の画面試験を巻き込むため実行していません（コード読解と、ログインでの同型の実測に基づく）。
4. python-multipart・starlette の既知のサービス妨害は実行していません（指摘 09）。
5. 稼働イメージ内の sharp の版（指摘 18）。
6. GET ルートの状態変更は「ハンドラ直下の書込」だけを機械確認しました。呼び出し先の処理の中の書込までは追っていません。
7. 組織をまたぐデータの越権（案件・図面・帳票の各 API）は担当外です。`/api/admin/settings`・`master-data`・`ai-prompt` の保存先が組織別かどうかは見ていません。
8. ブラウザは Chromium だけです。期限切れの招待・無効化済みの利用者の挙動は、DB への書込が要るためコード読解のみです。
9. 本番構成（`docker-compose.prod.yml`）での起動と動作は検証していません（指摘 01・08 の推奨先）。同ファイルも DB・backend・検査画面のポートを全インターフェースに出す書き方です（設定の読解のみ）。
10. Windows 側のファイアウォール・ポート転送の設定。

---

## 付録

### 稼働 DB で確かめる読取 SQL（未確認範囲 1 の確定用・主担当または翔さんが実行）
```sql
-- (1) HANDOFF.md 447 行に書かれた利用者 ID が現存するか（<ID> は同行の値に置き換える）
SELECT email, role, is_active FROM users WHERE id = '<ID>';
-- (2) 開発用スクリプト由来のアカウントが残っていないか
SELECT email, role, is_active, last_login_at FROM users
 WHERE email ILIKE '%@example.com' OR email ILIKE '%@ex.com'
    OR id::text LIKE '00000000-%' OR id::text LIKE '11111111-%';
-- (3) 署名鍵を替えると再入力が要る設定の件数／未使用の招待／生きている更新トークン
SELECT count(*) FROM organization_settings;
SELECT count(*) FROM invitations WHERE used_at IS NULL AND expires_at > (now() AT TIME ZONE 'utc');
SELECT count(*) FROM refresh_tokens WHERE expires_at > (now() AT TIME ZONE 'utc');
-- (4) 役割の内訳（owner が複数いる組織の有無）
SELECT organization_id, role, count(*) FROM users GROUP BY 1, 2 ORDER BY 1, 2;
```

### 隔離環境に残したもの
- 組織 c に `esc-owner@audit-c.example.com`（owner）。指摘 04 の実証で作成。owner は API から削除できないため残っています。
- それ以外の一時利用者・招待・案件は削除済み（最後に組織 c・d の一覧で確認）。組織名の変更は元に戻しました。
- 隔離 DB への直接の書込はしていません（読取のみ）。

### 共有環境への影響
- 指摘 03 の実測で、3811 経由のログインを全担当に対して最長 60 秒（08:37:53 から）制限しました。

### 再現用の道具（`/tmp/claude-1000/-home-syou/<id>/scratchpad/audit/work/sec-auth/`）
- `forge.py`（既定鍵でのトークン自作。鍵の値は表示しない）、`route_scan.py`（認証なしルートの走査）、`get_routes.py`・`get_list.py`（GET ルートの走査）
- `pw_login_redirect.cjs`（戻り先）、`pw_login_csrf.cjs`（別サイトからのフォーム）、`pw_cors.cjs`（別サイトからの取得）、`pw_storage.cjs`（ブラウザ内の保存）、`pw_invite_list.cjs`（招待リンク）
- 合成トークンを含む一時ファイルは削除済みです。

### 画面写真（`/tmp/claude-1000/-home-syou/<id>/scratchpad/audit/shots/`）
- `sec-auth-login-redirect-javascript.png`、`sec-auth-login-wrong-password.png`、`sec-auth-login-429.png`、`sec-auth-terms-unauthenticated.png`、`sec-auth-settings-users.png`
