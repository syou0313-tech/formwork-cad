# 檀社長試用の観測手順（U4・操作簡素化プラン 2026-08-10）

> 目的: 試用のたびに「どこで手が止まったか」を**既存の記録だけ**から再構成し、
> 「詰まり Top3」を特定して直す。新しい計測は仕込まない（実装ゼロ・proposal の決め）。
> 読む人: 翔さん／開発セッション。檀社長に渡すのは別紙 `docs/customer-materials/trial-guide.html`。

## 観測に使う既存の記録（3つ）

| 記録 | 何が分かるか | 保存先 |
|---|---|---|
| `operation_logs` | 部材・開口・通り芯・設定への操作1件ずつ（誰が・いつ・何を・旧値→新値） | 案件に従属（案件削除で消える） |
| `background_tasks` | AI取込・積算の実行と結果（成功/警告/失敗・警告の中身・所要時間） | 案件をまたいで残る |
| `org_audit_logs` | 案件の削除・招待などの組織イベント（案件が消えても残る） | 組織に従属 |

## 手順（試用1回ごと・約10分）

### 1. 試用当日の操作の時系列を出す

```bash
docker compose -f docker-compose.dev.yml exec -T db psql -U postgres -d formwork_dev -c "
SELECT ol.created_at, u.email, ol.action_type, ol.target_table, ol.target_name
FROM operation_logs ol LEFT JOIN users u ON ol.user_id = u.id
WHERE ol.created_at::date = '2026-08-XX'   -- 試用日に置換
ORDER BY ol.created_at;"
```

- 檀社長のメールアドレスの行だけを追う（翔さん・開発ユーザーの行は無視）
- **見るのは行間の時間差**。連続操作の間に **10分以上の空白**があれば、その直前の操作が
  「止まった場所」の候補（考えていたか・諦めたか・電話が鳴ったか＝候補にすぎない点に注意）

### 2. 取込・積算がどう転んだかを出す

```bash
docker compose -f docker-compose.dev.yml exec -T db psql -U postgres -d formwork_dev -c "
SELECT created_at, name, status,
       result->>'status' AS result_status,
       LEFT(result->>'message', 60) AS message,
       jsonb_array_length(COALESCE(result->'warnings', '[]'::jsonb)) AS warnings
FROM background_tasks
WHERE created_at::date = '2026-08-XX'      -- 試用日に置換
ORDER BY created_at;"
```

- `result_status = 'warning' / 'rejected' / 'failed'` の行＝**システム側が突き返した瞬間**。
  ここで操作が途切れていれば、それは人でなく製品の詰まり
- 取込タスクの所要時間が長い（数分超）場合、その間に操作ログが無ければ「待たされて離脱」の候補

### 3. 最後の操作を見る（どこで終わったか）

その日の檀社長の**最後の行**が到達点。試用手順書の3ステップ
（①現場を作る → ②🧭に従う → ③内訳書を出す）のどこまで来たかを当てはめる:

| 最後の操作 | 到達段階 | 内訳書まで届かなかった理由の探し方 |
|---|---|---|
| プロジェクト作成のみ | ①で停止 | 🧭ガイドが見えていたか（画面幅・折りたたみ状態） |
| 図面アップロード/頁判定 | ②前半で停止 | background_tasks の警告・AI枠切れ（429）を見る |
| 部材の編集・確認 | ②後半で停止 | 要確認部材の数・照合モーダルの操作有無 |
| 積算実行 | ②完了 | 内訳書の場所（出力ボタン）が見つからなかった可能性＝③の導線 |
| 内訳書エクスポート | ③完了 🎉 | 完走。次は数量の妥当性ヒアリングへ |

### 4. 「詰まり Top3」を記録して直す

- 結果は REPORT.md に「試用N回目の観測」として記録（日付・到達段階・詰まりTop3・仮説と裏取り）
- **U1〜U3 の優先順・内容はこの実測で入れ替える**（proposal の本丸。仮説を実測より優先しない）
- 直したら次の試用前に trial-guide / マニュアルの記述もあわせて直す（二重語彙を作らない）

## してはいけないこと

- 操作ログの空白だけから「迷っていた」と断定しない（電話・来客・休憩と区別できない）。
  空白は**次回ヒアリングの質問**に変える:「この画面で一度止まってましたが、何かありました？」
- 観測のために新しい記録（トラッキング・アンケート強制）を仕込まない（proposal の決め・実装ゼロ）
- 檀社長の操作を「間違い」と呼ばない。人が迷う場所は製品の導線の欠陥として扱う
