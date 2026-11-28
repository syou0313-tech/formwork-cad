# 読取のハーネスの段 2（W5 の (5) の 3・(6)・(7)）の反映の 1 枚（2026-11-29・第 155 回・完成の条件 1・2）

**状態: 全体試験が緑・画面の 7 段が緑・初回の通しが合格・予行が合格。2026-11-29 01:51 に反映済み（`3560410`・API 停止 31.7 秒・事後の確かめ 20/20・記録 `~/backups/formwork-cad/w5x-deploy/w5x-result.json`）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `0009248`。公開中は `ec2dcda`（2026-11-28 21:01・製品のコードは `7116d8d`）。早送りで統合できる。
- 溜まっていた 4 つ（問 C-021 の答えで反映してよいとなった）:
  1. `405eaf9`（W5 の (5) の 3）: 見張り「伏図の頁の断面の図」が、取込の残した断面の読み（案件の設定 `section_readings`）を根拠・内訳・推奨に出す。中身は `w5g-deploy-prep/README.md`（反映されずに終わった前の準備）と同じ。
  2. `0007f22`（W5 の (6) の 1）: 図面全体を読む入口 `read_document` が、断面図・詳細図・軸組図を図の種類ごとに読む（取込からはまだ呼ばれない部品）。
  3. `a5102a7`（W5 の (6) の 2）: 一括取込が頁の役割「断面図（SECTION）」「詳細図（DETAIL）」を受け付け、伏図の後に図ごとに読み、候補と質問を `section_readings` に残す（部材は作らない）。頁の行き先の台帳に「図ごとに読んだ」。**取込の画面（`frontend/src/features/import-wizard/`）が変わる**: 頁の判定が断面図・詳細図の頁は、最初から「図ごとに読む」が選ばれ、時間と費用の目安（1 頁 1〜7 分・0.1〜0.5 米ドル・見込み）に入る。
  4. `0009248`（W5 の (7)）: 見張りの学びのうち図面を読めば済む 4 つを、読取の共通の知識（版 `reading-knowledge-2`）として伏図の 6 つの要求と図ごとの読みに送る（1 要求 約 560 字の増え）。
- あわせて `AGENTS.md`（引き継ぎの入口を作業ツリーの `HANDOFF.md` に）と `CLAUDE.md`（`CURRENT_PLAN` は履歴）を、本体で未コミットだった文と同じ文で届ける（問 C-021 の (b)・控え `~/backups/formwork-cad/main-tree-uncommitted-20261129/` の 2 ファイルと一致を `diff` で確かめた）。
- **部材・数量の列は変えない。積算の指紋も変えない。** DB の移行 0・依存 0・compose の定義 0・scripts 0。API・処理担当のイメージは替えない（コードの早送り＋起動）。画面のイメージは作り直す。

## 顧客に見える所

- 取込の画面: 断面図・詳細図・軸組図と判定された頁が「図ごとに読む」になり、読み取りを始めるとその頁も外部の AI に送られる（費用が増える。1 頁 0.1〜0.5 米ドルは見込みで未測定。費用の上限〈1 回の取込 70 米ドルなど〉は今までどおり効く）。対象外に変えれば送られない。
- 見張りの質問「伏図の頁の断面の図」の文・内訳・推奨（読みがある頁だけ）。
- 今の公開環境の 15 案件には `section_readings` が無いので、新しく取り込むまで表示も数量も変わらない（予行の 3 で帳票が変わらないことを確かめる）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 31.6 秒）＋画面の入れ替え。
- 戻し方: コードを `ec2dcda` に、画面を `formwork-cad-frontend:p0clean-b8b1441`（`sha256:9436bdb8…`）に戻す（道具の戻しの手順 `--rollback`）。DB の移行が無いので DB はそのまま。反映の後に取り込まれた案件の `section_readings` は、前の版のコードでは読まれないだけ（壊れない）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/w5x-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w5x-deploy-prep/deploy-plan.json --target <反映する commit の hash>
FW_REHEARSAL_RESULT=docs/verification/w5x-deploy-prep/rehearsal-result.json flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 docs/verification/c7-deploy-prep/rehearsal.py ec2dcda <反映する commit> <--backup の退避>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w5x-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 合格の線（ハーネスの計画 第 2 節）の 2 案件の数字

- 変わらない（読みの仕組みを足しただけで、2 案件を読み直していない）。読み（実際の AI）の正しさ・黙った見落としの数・人の答えを入れない率・入れた率・区分ごとの比・印の付かない差は**未測定**（実際の AI を使っていない。イエローハットの実際の AI の測りは問 C-020 の答え (c) でしない。岐阜は T-C6 で測る）。

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・2 組・`w5g7full2`・`0009248`・基準 7,103 件） | **7,085 passed・2 skipped・16 xfailed・終了値 0・名前と判定が基準と一致**（79 分・`~/reports/autorun/formwork-cad/predeploy-backend-w5g7/full2/junit.xml`）。`0009248` の後の差は `AGENTS.md`・`CLAUDE.md`・`HANDOFF.md`・`test-history.tsv` だけ |
| 画面の 7 段（install〜build・`b27f956`・Node 22・`run_frontend_checks.py`） | すべて終了値 0（型検査・audit・lint・試験 1,495 passed／5 skipped・build `formwork-cad-frontend:w5x-b27f956` = `sha256:55047300…`） |
| 初回の通し（隔離・AI は代役・`b27f956`＋上のイメージ・`first-run/result.json`） | **合格**（16 段・押した数 19・入れた数 4・画面の誤り 0・失敗した応答 0・知らない AI の要求 0・137 秒・隔離の入れ物と網の残り 0・公開側は不変） |
| 予行（`ec2dcda` → `2eb1388` → 戻し・反映の前の退避 `pre-deploy-20261129-014334.sql.gz`・15 案件 3,333 部材・`rehearsal-result.json`） | **8 項目すべて合格**（移行が走らない・起動と帳票で表が変わらない・帳票 200・処理担当の応答・帳票の数量が変わらない・戻すと同じ・往復の再計算） |
