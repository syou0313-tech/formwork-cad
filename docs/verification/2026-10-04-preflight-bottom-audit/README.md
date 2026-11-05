# 試用前検査の提供元対応と底受け未確定の原因確認（2026-10-04）

ユーザー指示の順に、試用前検査を修正・検証し、その後に保存数量を読み取り専用で調査した。
対象はformwork-cadのみ。製品の計算コード・DB・ロック・共有正典を変更していない。

## 試用前検査の修正

`../2026-08-31-dan-trial/preflight.py`をGemini固定から提供元別へ変更した。
backendとcelery-workerで選択中の提供元が一致することを確認し、対応する組織設定だけを判定する。
組織設定がなければ環境設定へ進み、Anthropicの期限切れ・不正な期限をBLOCKERにする。
組織の暗号化設定は復号しないため、存在しても`organization_unverified`・WARNに留める。
外部AI接続、キーの同一性・有効性、稼働中プロセスが保持している設定値を確認したとは扱わない。

組織照会はREAD ONLYのトランザクションで件数・状態だけを返す。
結果形式はversion 2（`ai_configuration` / `live_ai`）。既定出力は`preflight-latest.json`へ変更し、
元の8月31日の`preflight-result.json`を保全した。

隔離コンテナ（network none、root filesystem/read-only repo、tmpfs）で対象テスト
**105 passed / 0 failed、4.62秒**。provider選択、不正型、backend/worker不一致、環境fallback、
組織未検証、期限の実パース、秘密値非転記、旧証跡非上書き、CLI終了コードを確認した。
既存Pydantic非推奨警告1件とpytest-asyncioの設定案内が出る。製品全体の再テストではない。

```sh
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,nodev,size=64m \
  --entrypoint python -e PYTHONPATH=/workspace/backend -e PYTHONDONTWRITEBYTECODE=1 \
  -v /home/syou/Projects/formwork-cad:/workspace:ro -w /workspace \
  formwork-cad-backend:latest -m pytest -q -p no:cacheprovider \
  /workspace/docs/verification/2026-08-31-dan-trial/test_verification_contracts.py \
  /workspace/docs/verification/2026-08-31-dan-trial/test_preflight_ai.py
```

### 実環境での確認範囲

- `runtime-settings-result.json`（18:55 JST）：両コンテナの新規settings読込でAnthropic、
  環境キー存在、設定上の期限有効を確認。キー値・断片は取得結果へ出さず、組織設定は未確認。
- `preflight-result.json`は初回。サービス起動直後のため3項目が失敗した。
- `preflight-recheck-result.json`は再確認：**PASS 5 / WARN 1 / BLOCKER 4 / NOT_RUN 7**。
  サービス6つ・health・Celery pong・migration head・PDF条件は合格。
  対象アカウント未指定によりアカウント・組織AI設定・金額準備がBLOCKER、単価がWARN。
  もう1件のBLOCKERは試用ガイドの担当・連絡先・URL未記入。
  大判JWW集中テスト・統合verifier・公開URL・live AI・認証browser・実端末Excel・実図面精度は未実行。

対象アカウントを推測で選ばなかったため、試用全体をREADYとはしていない。
環境設定の存在確認を、対象組織の有効なAI設定確認と混同しない。

## 底受け未確定の現在値と原因

`bottom-causes-result.json`は10月4日18:54 JSTの実DB観測。
PostgreSQLで`transaction_read_only=on`、`transaction_isolation=repeatable read`を確認した。
固定のvalidation_idに一致する専用検証案件が1件だけであることを確認し、集計値だけを出力した。

| 確認項目 | 結果 |
|---|---|
| 部材 | 364件（柱96・地中梁172・基礎96） |
| 承認 | 未承認、承認ロック0件 |
| 手動ロック | 基礎1件 |
| 底受け内訳欠損 | 柱96・地中梁172・基礎95＝363件 |
| 手動ロックによる要確認 | 基礎1件 |
| 底受け確定合計 | null（既知分小計0、未確定364件） |
| 最新のA/B根拠 | いずれも8月27日01:03 JST（DBのUTC保存は8月26日16:03） |
| 底受け内訳を持つ根拠 | 対象部材のA/B全900行で0件。最新各364件にも0件 |
| 最後の計算履歴 | 8月27日01:03:44 JST |
| 要再計算になった時刻・理由 | 8月31日19:56 JST・階高の変更 |

根拠は10月2日の底受け実装より前の形式のままであり、階高変更後にも再計算されていない。
今回の欠損は、表示が保存済みの下面内訳を見落としている状態ではない。
staleは別の条件として総合計を未確定にするもので、363件の内訳欠損を生成した原因ではない。

現コードの`QuantityReadService.read_bottom_formwork`は、採用系統の最新根拠だけを読む。
手動ロックは総量から下面を逆算せず、根拠があっても`MANUAL_LOCK`として扱う。
そのため通常再計算で363件が埋まっても、ロック1件が残る限り確定合計はnullになる。

旧内訳の欠損またはstaleによって、現行の明示再計算は幾何キャッシュを迂回する。
ただし全体再計算では、下面だけでなくA/B数量・体積・形状・計算根拠等も更新される。
次の作業は、保存状態を保全した隔離コピーで再計算前後を比較し、ロック1件の扱いを確認すること。
今回の依頼範囲である原因確認では、再計算・ロック解除・数量更新を実施していない。

```sh
cd /home/syou/Projects/formwork-cad
docker exec -i -e PYTHONDONTWRITEBYTECODE=1 formwork-backend-dev python \
  < docs/verification/2026-10-04-preflight-bottom-audit/read_bottom_causes.py \
  > /tmp/formwork-bottom-causes-latest.json
```

この診断の`diagnosis_completed=true`は読取調査成功を意味し、数量が確定したことを意味しない。
実図面のAI抽出精度や実施工数量の正確性は、この調査からは主張しない。

## Gitの引継ぎ訂正

PR #1は10月2日23:42 JSTにmerge済み。mainの`85f26ee`に対する
[CI 37021754758](https://github.com/syou0313-tech/formwork-cad/actions/runs/37021754758)は成功。
現在の作業はそのmainから作成した`codex/cad-preflight-bottom-audit`上のローカル変更。
既存WS-G worktreeの3変更と8月4日のstashは保全し、適用・削除していない。
