# 檀社長試用の観測手順（U4・2026-08-31是正版）

> 目的: 試用後に、DBへ実際に残る記録と本人の申告を分けて時系列を組み、詰まり候補を特定する。
> 檀社長へ渡す資料は `docs/customer-materials/trial-guide.html`。この文書は社内観測用。

## 最初に知っておく限界

この製品には全クリックを記録するアクセス解析はありません。既存テーブルから分かる範囲は次のとおりです。

| 記録 | 分かること | 分からないこと |
|---|---|---|
| `operation_logs` | 部材・開口・通り芯・設定など、数量に影響する一部変更。挿入順の正典は `seq` | 画面遷移、ボタン閲覧、全クリック。AI取込の `IMPORT` は `user_id=NULL` で、実行者を直接示さない |
| `background_tasks` | 組織内のAI取込・頁分類・積算の状態、処理結果、警告 | 実行者。`project_id`列も無く、現行は`name`中の案件UUIDで補助的に絞る |
| `org_audit_logs` | 現実装では `PROJECT_DELETE`（案件削除）だけ | 招待、ログイン、通常操作の履歴 |
| `projects` / `drawings` / `calculation_histories` | 案件作成、図面保管、積算履歴という到達事実 | その間に見た画面や迷った理由 |
| Excel出力 | DBを書き換えない認証付きGET | ダウンロード操作・保存成功を示すDB行。本人申告または保存ファイル確認が必要 |

ログの空白だけで「離脱した」と断定しません。電話、来客、休憩、図面確認とも区別できないためです。

## 観測範囲を先に固定する

試用ごとに次の値を別メモで確認します。共有レポートへメールアドレスやAPIキーを貼らず、UUIDも必要最小限にします。

- `organization_id`: 檀社長アカウントが所属する組織
- `project_id`: その試用で使った案件
- `user_id`: 試用アカウント
- `start_jst` / `end_jst`: 例 `2026-09-01 09:00:00` から `2026-09-01 12:00:00`。終了を含めない半開区間

以下のshell変数の`...`を実値へ置換します。現DBはtimezoneがUTCで、
`background_tasks`だけがtimezone付き、他の対象`created_at`はtimezone無しのUTC値です。
JSTの入力範囲を列型に合わせて明示変換します。

```bash
FW_TRIAL_ORG_ID='...'
FW_TRIAL_PROJECT_ID='...'
FW_TRIAL_USER_ID='...'
FW_TRIAL_START_JST='2026-09-01 09:00:00'
FW_TRIAL_END_JST='2026-09-01 12:00:00'
```

各queryは`psql -c`へ直書きせず、下記のheredocのまま標準入力へ渡します。これにより
`psql -v`の引用付き変数（`:'project_id'`等）がSQL送信前に展開されます。

## 1. 数量に影響した操作を `seq` 順で見る

`created_at`はトランザクション開始時刻なので、同じトランザクションの複数行が同時刻になり得ます。並び順には必ず`seq`を使います。

```bash
docker compose -f docker-compose.dev.yml exec -T db \
  psql -U postgres -d formwork_dev \
  -v project_id="$FW_TRIAL_PROJECT_ID" -v user_id="$FW_TRIAL_USER_ID" \
  -v start_jst="$FW_TRIAL_START_JST" -v end_jst="$FW_TRIAL_END_JST" <<'SQL'
SELECT
  ol.seq,
  ol.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Tokyo' AS occurred_jst,
  CASE
    WHEN ol.user_id = :'user_id'::uuid THEN 'selected_user'
    WHEN ol.user_id IS NULL THEN 'system_or_deleted_user'
    ELSE 'other_user'
  END AS actor_scope,
  ol.action_type,
  ol.target_table,
  ol.target_name
FROM operation_logs AS ol
WHERE ol.project_id = :'project_id'::uuid
  AND (ol.user_id = :'user_id'::uuid OR ol.user_id IS NULL)
  AND ol.created_at >= (
        :'start_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
      )
  AND ol.created_at <  (
        :'end_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
      )
ORDER BY ol.seq;
SQL
```

- `user_id=NULL AND action_type='IMPORT'` は現行AI取込が残すシステム記録です。選択案件と時間帯は一致しても、実行者本人の証明にはしません。
- `user_id=NULL` は利用者削除後の行でも起こり得ます。必ず`action_type`と案件内の前後関係を併記します。
- この表に行が無くても「操作していない」とは言えません。閲覧や画面遷移は記録対象外です。

## 2. 非同期処理を組織・案件名・時間帯で絞る

`background_tasks`には実行者列がありません。組織で境界を固定し、現行のtask名に含まれる案件UUIDを補助条件にします。

```bash
docker compose -f docker-compose.dev.yml exec -T db \
  psql -U postgres -d formwork_dev \
  -v org_id="$FW_TRIAL_ORG_ID" -v project_id="$FW_TRIAL_PROJECT_ID" \
  -v start_jst="$FW_TRIAL_START_JST" -v end_jst="$FW_TRIAL_END_JST" <<'SQL'
SELECT
  bt.created_at AT TIME ZONE 'Asia/Tokyo' AS started_jst,
  bt.updated_at AT TIME ZONE 'Asia/Tokyo' AS updated_jst,
  bt.name,
  bt.status,
  bt.result->>'status' AS result_status,
  bt.result->>'message' AS result_message,
  CASE
    WHEN jsonb_typeof(bt.result->'warnings') = 'array'
      THEN jsonb_array_length(bt.result->'warnings')
    ELSE 0
  END AS warning_count
FROM background_tasks AS bt
WHERE bt.organization_id = :'org_id'::uuid
  AND bt.name LIKE '%' || :'project_id' || '%'
  AND bt.created_at >= (:'start_jst'::timestamp AT TIME ZONE 'Asia/Tokyo')
  AND bt.created_at <  (:'end_jst'::timestamp AT TIME ZONE 'Asia/Tokyo')
ORDER BY bt.created_at, bt.updated_at, bt.id;
SQL
```

- `FAILED`、`REJECTED`、警告は製品側の詰まり候補です。画面に表示された文言・本人の操作と照合します。
- 処理時間中に`operation_logs`が無いことだけで「待たされて離脱」とは言いません。終了表示を見たか本人へ確認します。
- task名への案件UUID埋め込みは現行実装の補助キーで、DB外部キーではありません。将来task名が変わったらこの条件も見直します。

## 3. 到達事実を補う

案件作成者・図面保管・積算履歴を同じ組織・案件・JST範囲で確認します。

```bash
docker compose -f docker-compose.dev.yml exec -T db \
  psql -U postgres -d formwork_dev \
  -v org_id="$FW_TRIAL_ORG_ID" -v project_id="$FW_TRIAL_PROJECT_ID" \
  -v user_id="$FW_TRIAL_USER_ID" -v start_jst="$FW_TRIAL_START_JST" \
  -v end_jst="$FW_TRIAL_END_JST" <<'SQL'
SELECT
  p.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Tokyo' AS project_created_jst,
  (p.created_by = :'user_id'::uuid) AS created_by_selected_user,
  COUNT(DISTINCT d.id) AS drawing_count,
  MAX(d.created_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Tokyo' AS last_drawing_jst,
  COUNT(DISTINCT ch.id) AS calculation_count,
  MAX(ch.created_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Tokyo' AS last_calculation_jst
FROM projects AS p
LEFT JOIN drawings AS d
  ON d.project_id = p.id
 AND d.created_at >= (
       :'start_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
     )
 AND d.created_at <  (
       :'end_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
     )
LEFT JOIN calculation_histories AS ch
  ON ch.project_id = p.id
 AND ch.created_at >= (
       :'start_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
     )
 AND ch.created_at <  (
       :'end_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
     )
WHERE p.id = :'project_id'::uuid
  AND p.organization_id = :'org_id'::uuid
GROUP BY p.id, p.created_at, p.created_by;
SQL
```

案件削除が疑われる場合だけ、組織スコープの削除監査を確認します。現実装で他のactionを期待しません。

```bash
docker compose -f docker-compose.dev.yml exec -T db \
  psql -U postgres -d formwork_dev \
  -v org_id="$FW_TRIAL_ORG_ID" -v project_id="$FW_TRIAL_PROJECT_ID" \
  -v user_id="$FW_TRIAL_USER_ID" -v start_jst="$FW_TRIAL_START_JST" \
  -v end_jst="$FW_TRIAL_END_JST" <<'SQL'
SELECT
  oal.seq,
  oal.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Tokyo' AS occurred_jst,
  oal.action_type,
  (oal.user_id = :'user_id'::uuid) AS selected_user
FROM org_audit_logs AS oal
WHERE oal.organization_id = :'org_id'::uuid
  AND oal.project_id = :'project_id'::uuid
  AND oal.action_type = 'PROJECT_DELETE'
  AND oal.created_at >= (
        :'start_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
      )
  AND oal.created_at <  (
        :'end_jst'::timestamp AT TIME ZONE 'Asia/Tokyo' AT TIME ZONE 'UTC'
      )
ORDER BY oal.seq;
SQL
```

## 4. Excel完了は本人または保存ファイルで確定する

内訳書を含むExcel出力は読み取り専用GETで、`operation_logs`、`background_tasks`、`calculation_histories`へ出力記録を残しません。
そのため次のいずれかを確認して初めて「完走」とします。

1. 檀社長が「Excelを開けた」と回答し、数量を見比べた結果を共有した
2. 檀社長の端末で保存された `.xlsx` を本人立会いで確認した

ファイルを受け取る場合は、案件名・単価・個人情報を含み得るため、既存の機密管理手順に従います。

## 5. 詰まり候補を記録する

時系列ごとに「DBで確認できた事実」「画面写真・本人申告」「こちらの仮説」を分けます。10分以上の空白は質問候補であり、離脱判定ではありません。

| 欄 | 記入例 |
|---|---|
| 確認済み事実 | 10:12に取込taskがREJECTED、理由表示あり |
| 本人申告・画面 | 「理由の次に何をすべきか分からなかった」、画面写真あり |
| 仮説 | 再実行導線が理由表示から離れている |
| 次の是正 | 理由内に再実行までの手順を表示し、次回同条件で観測 |

試用ごとの結果はREPORT/HANDOFFの運用に従って残します。メール、APIキー、図面本文、Excel内容は貼り付けません。

## してはいけないこと

- DBの空白、`last_login_at`、taskの存在だけで利用者の心理や離脱を断定しない
- `user_id=NULL`のAI取込ログを檀社長本人の操作だと断定しない
- 組織・案件・利用者・JST範囲を固定せず、全テナントの行を混ぜない
- Excel出力をDBログから推定しない
- 観測のためにログイン、実Gemini呼び出し、データ変更を勝手に行わない
