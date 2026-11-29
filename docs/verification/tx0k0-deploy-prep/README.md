# 板 T-X0・T-Q0（表と API）・T-K0（1・2 まとまり目）の反映の 1 枚（2026-11-29・第 175 回・完成の条件 1・2）

**状態: 全体試験が緑・予行が合格（11 項目）・初回の通しが合格。2026-11-29 20:01 に反映済み（`dd14509`・API 停止 31.7 秒・事後の確かめ 22/22・DB の版 `20261129_confirmations`・見張り 15 案件 失敗 0〈疑い 34・未解決 30 は反映の前後で同じ〉・記録 `~/backups/formwork-cad/tx0k0-deploy/tx0k0-result.json`）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `6e6e6d3`（以後は記録だけ）。公開中は `3560410`（2026-11-29 01:51・製品のコードは `0009248`）。早送りで統合できる（25 commit）。
- 中身（顧客の数量に効く物を先に）:
  1. **板 T-X0**（`47ab5f8`・`bdf358c`・`8c7d185`・`3d2e813`）: 1 部材の読みの値だけが割れている時、同じ階の全部でなく接する部材だけを保留にし（判断表 ER-GEN-17）、保留の部材は今の値で「仮」に計算して印を付け、帳票の合計に入れる（仮が残る間は帳票を確定にしない・決定 22）。候補の幅（小さい方〜大きい方）を根拠と帳票に出す。
  2. **ER-SLB-07**（`f710ed4`・`143bbfd`）: 取込で、1 枚の床板を複数の符号が同じ範囲で読んだ時は食い違いにせず 1 つにまとめる。
  3. **板 T-Q0 の (1)〜(4) の 1**（`1e1d3bc`・`c60327d`）: 確かめ（読みの確かめ・図面の質疑）と現場ごとの決めごとの 2 つの表と、確かめの API 4 本。計算と画面はまだ今の置き場を読む（数量は不変）。
  4. **板 T-K0 の 1・2 まとまり目**（`7b0729f`・`61c5517`・`6e6e6d3`）: 工区の決めごと（`GET/PUT /projects/{id}/work-zones`）と、拾う工区を 1 つ選んだ時に、範囲外の部材を合計に入れず、またぐ部材を按分する。**今の公開環境の案件には工区の決めごとが無い**ので、合計は変わらない（決めごとが入るまで「両方」と同じ）。
  5. 道具と台帳（数量に効かない）: 黄金の図の組（T-G0・T-G1）・拾う物の一覧の依存（T-E0）・意匠図の頁の 8 種類の台帳（T-A1 の (1) の前半）。
- **DB の移行 1 つ**（`deploy-plan.json` の `MIGRATIONS`）: `20261129_confirmations`（表 `confirmations`・`estimating_conventions` を足すだけ・今の行は変えない）。DB の版 `20261125_password_resets` → `20261129_confirmations`。
- 依存 0・compose の定義 0・環境変数 0・scripts 0・計算の版 `geometry-v22-insertion-notch-without-opening-voids` のまま。積算のソースの指紋 `_CODE` は `6e6e6d3` で更新済み（積算式の関数の差分 0 を確かめた・第 174 回）。
- **画面のイメージは替えない**（`b27f956` から frontend の差分 0）。`formwork-cad-frontend:w5x-b27f956`（`sha256:55047300…`）のまま。

## 顧客に見える所

- **反映しただけ（再計算しない）では、15 案件の帳票の数量は変わらない**（予行の「帳票の数量が変わらない」合格・数字を含む値の増減 0）。
- 内訳書の Excel の部材の生の一覧（別紙）に列 `provisional_reasons`（仮の計算の理由）が 1 つ増え、その右の列が 1 つずつずれる（予行で 3,331 行・今の案件は全部 `[]`）。PDF は変わらない。
- **再計算した案件**は、今まで「1 部材の読みの食い違いで同じ階の全部を見送っていた」部材が、仮の印（要確認・根拠の先頭に「仮の計算（確かめ待ち）」・候補の幅）つきで合計に入る。仮が残る間は帳票が「確定」にならない。予行の往復（基準の 157 部材の案件の再計算）で 117 部材の保存値が変わった（前の 2 回の予行 `w5x`・`guard-bundle` でも同じ 117。今回の直しで増えた物ではない。帳票の判定は往復の前に行う）。
- 工区・確かめの API は足されるが、画面からはまだ呼ばれない（画面のイメージは同じ）。

## 止まる時間・戻し方

- API と処理担当を止める → コードを早送り → API を起こす（入口の `alembic upgrade head` が移行を行う）→ 健全 → 処理担当を起こす。前回（移行なし）は 31.7 秒。
- 戻し方:

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --rollback --plan docs/verification/tx0k0-deploy-prep/deploy-plan.json --target <反映した commit の hash>
```

  道具の中で、(1) API と処理担当を止め、(2) コードを `3560410` へ戻して移行のファイルだけ残し、(3) API を起こして `alembic downgrade 20261125_password_resets`（足した 2 つの表とその行が消える。反映の直後は 0 行）、(4) 残したファイルを外して処理担当を起こす。画面は替えていないのでそのまま。
  反映の後に誰かが工区の決めごと（表 `estimating_conventions` の鍵 `work_zone`）や確かめを書いていた場合、戻すとその行は消える（前の版はどちらも読まないので、数量は工区の無い時と同じに戻る）。DB の退避（`pre-deploy-*.sql.gz`）からの復元はしない（戻しの後に入った記録を失う）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/tx0k0-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/tx0k0-deploy-prep/deploy-plan.json --target <反映する commit の hash>
FW_REHEARSAL_RESULT=docs/verification/tx0k0-deploy-prep/rehearsal-result.json flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 docs/verification/c7-deploy-prep/rehearsal.py 3560410 6e6e6d3 <--backup の退避>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/tx0k0-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・`tk0full3`・`6e6e6d3`・clean） | **7,196 passed・2 skipped・16 xfailed・終了値 0**（57 分・`docs/verification/test-history.tsv` の 1 行）。xfail 16 は `test_w5_reading_acceptance.py` 15・`test_wall_opening_contacts.py` 1（今回触っていない）。`6e6e6d3` の後の差は `HANDOFF.md` とこの置き場だけ |
| 予行（`rehearsal.py 3560410 6e6e6d3`・反映の前の退避 `pre-deploy-20261129-194702.sql.gz`・15 案件 3,333 部材・`rehearsal-result.json`・5 分） | **11 項目すべて合格**（帳票の全部 200・処理担当の応答・反映で帳票の数量が変わらない・戻すと帳票が同じ・往復の再計算・alembic が計画どおり〈上げる → 戻しで下げる → また上げる〉・計画した表だけ変わる〈足した 2 つの表と版の表〉・projects と members の全列が移行の前後で同じ・足した表が 0 行）。1 回目は段の値の確かめの SQL（`to_jsonb` が members の 3 次元の形を書けない）で止まり、行の文字列の md5 に直して流し直した（片付け済み・公開側の変化 0） |
| 初回の通し（readiness に触ったので・隔離・AI は代役・`6e6e6d3`＋画面 `w5x-b27f956`・`first-run/result.json`） | **合格**（終了値 0・押した数 19・入れた数 4・知らない AI の要求 0・120 秒・隔離の入れ物と網の残り 0・公開側は不変） |
