# 守りのまとめの反映の 1 枚（2026-11-25・第 128 回・完成の条件 4・6）

**状態: 準備済み（2026-11-28 第 130 回）。** 試験・予行・初回の通しは `7a9dbb6`（製品のコードは `c00f6c3` と同じ。違いは書込み経路の分類表に、パスワードの 3 経路を理由付きで足した試験だけ）。

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `c00f6c3` と同じ（以後は記録と道具だけ）。公開中は `33e77c4`（2026-11-25 04:35）。早送りで統合できる。
- 守りの 4 つ: 止まった仕事の回収（`c3e1e8c` → `9415791`・`5af5bd7`。確かめは `w2c-deploy-prep/README.md`）／通行証の失効と更新用の通行証のハッシュ保存（`d40f000` → `6aa149c`）／パスワードの変更と管理者が手渡す再設定の API（`13c03b9` → `0a76dfc`・画面はまだ無い）／本番の設定の検査・DEBUG を切った時に資料の口を閉じる・CORS を設定から読む（`95bd337` → `c00f6c3`・DEBUG は今のまま）。
- 画面の文から顧客名と社内の事情を消す直し（`28c852d`）・W4 の (1) 値の契約（`e76e34c`・数量は変わらない）。
- **DB の移行 2 つ**（足しただけのファイル・`deploy-plan.json` の `MIGRATIONS` に名指し）: `20261125_auth_generation`（利用者の世代の列・更新用の通行証をハッシュへ・トリガ）→ `20261125_password_resets`（再設定の印の表・トリガ）。2 つで 1 取引。
- 依存 0・compose の定義 0・環境変数 0・scripts 0・計算の版 v22 のまま・積算式と読み取りの指示の変更 0。画面のイメージは `formwork-cad-frontend:guard-bundle-c00f6c3`。

## 顧客に見える所

(1) そのまま使い続けられる（ログインし直さなくてよい）。(2) ログアウトすると、同じ人のほかの端末もログアウトになる（司令塔が受け入れた）。(3) 無効にされた利用者はログイン画面へ戻る（403 → 401）。(4) 管理画面と内訳書の画面の注記から社内の言い方が消える。(5) 処理担当が止まって進まない仕事は「中断・再実行できます」と出る。

## 反映の道具に足した段（`c7_deploy.py`）

- 移行は、段の値に名指しした「足しただけのファイル」で、**同じ公開中の版・同じ backend の中身・同じ段の値での予行が合格している時だけ**通す。
- API と処理担当を止める → コードを早送り → API を起こす（入口の `alembic upgrade head` が移行を行う）→ 健全 → 処理担当を起こす。止める前後で、更新用の通行証のハッシュ（DB の側で数えた sha256）と利用者のほかの列が同じことを確かめる。
- 戻し（`--rollback`）を道具に入れた。戻しの前に必ず止める・コードを戻せない時は今の版を起こし直す（公開を止めたままにしない）。

## 戻し方

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --rollback --plan docs/verification/guard-bundle-deploy-prep/deploy-plan.json --target <反映した commit の hash>
```

道具の中で、(1) API と処理担当を止め、(2) コードを `33e77c4` へ戻して移行のファイル 2 つだけ残し（残さないと前の版の API が起動しない）、(3) API を起こして `alembic downgrade 20261112_reasons_member_index`、(4) 残したファイルを外して処理担当を起こし、(5) 画面を `formwork-cad-frontend:w2b-f024195` に戻す。
**戻すと、更新の時（アクセス用の通行証が切れた時）に全員が再ログインになる**（ハッシュから元の通行証は作れない）。利用者の世代の列とトリガは残す（失効させた通行証を復活させない）。未使用の再設定の印は消えるので再発行する。変更済みのパスワードは戻さない。
自動の戻しが途中で止まった時は、結果の JSON の `manual_recovery` のとおり、DB の版が `20261112_reasons_member_index` でない間は移行のファイルを本体の `backend/alembic/versions/` に残す。DB の退避（反映の直前の `pre-deploy-*.sql.gz`）からの復元はしない（戻しの後に入った記録を失う）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/guard-bundle-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/guard-bundle-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

- 全体試験（2 組・`run_ci_backend_groups.py gbfull3`・`7a9dbb6`）: **6,846 passed・2 skipped・1 xfailed・終了値 0**（組 1 3,621 passed・1 skipped／組 2 3,225 passed・1 skipped・1 xfailed）。基準 `predeploy-backend-guard-bundle/b3.xml`（6,849 件）と件数・名前が一致。前の回（第 129 回・`87c85d9`）は組 1 の `test_every_write_route_is_classified` 1 件が落ちた（パスワードの 3 経路が分類表に無い）。直した後、関係の試験 7 ファイル 200 passed。
- 予行（`rehearsal.py 33e77c4 7a9dbb6`・公開中の DB の写し・隔離）: 11 項目すべて合格（帳票の全部 200・処理担当の応答・反映で帳票の数量が変わらない・戻しの帳票が同じ・往復・alembic と戻しの版が計画どおり・計画した表だけ変わる・移した値が同じ・移行後の SQL・通行証の確かめ）。片付け: 残った入れ物 0・公開側の変化 0。
- 初回の通し（`run_first_run.py 7a9dbb6`・画面 `guard-bundle-c00f6c3`）: 19 手・終了値 0・126.3 秒。
- 画面の 7 段（第 128 回・`run_frontend_checks.py`・`c00f6c3` から画面のコードは不変）: 終了値 0。
