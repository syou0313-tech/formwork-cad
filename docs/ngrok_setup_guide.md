# ngrok リモートアクセス設定ガイド

## 設定済み

- [x] ngrokインストール完了
- [x] CORS設定更新完了（ngrok経由アクセス許可）

---

## お客さんにアクセスしてもらう手順

### ステップ1: ngrokアカウント設定（初回のみ）

1. <https://ngrok.com> にアクセス
2. 「Sign Up」でアカウント作成（Googleログイン可）
3. ログイン後、左メニュー「Your Authtoken」を開く
4. 認証トークンをコピー
5. PowerShellを**新しく開いて**以下を実行：

   ```
   ngrok config add-authtoken <コピーしたトークン>
   ```

### ステップ2: サーバー起動確認

以下が起動していることを確認：

| サーバー | 確認コマンド | ポート |
|----------|-------------|--------|
| バックエンド | `cd backend && python -m uvicorn src.main:app --reload` | 8000 |
| フロントエンド | `cd frontend && npm run dev` | 3000 |

### ステップ3: ngrok起動

**新しいPowerShellを2つ開いて：**

ターミナル1（バックエンド公開）:

```
ngrok http 8000
```

ターミナル2（フロントエンド公開）:

```
ngrok http 3000
```

### ステップ4: URLをお客さんに送る

ngrokが表示する「Forwarding」のURLを確認：

```
Forwarding   https://abc123.ngrok-free.app -> http://localhost:3000
```

この `https://abc123.ngrok-free.app` をお客さんに送る！

---

## お客さん用アカウント作成

データベースに直接ユーザーを追加する場合：

```sql
INSERT INTO users (id, email, password_hash, full_name, role, organization_id, is_active)
VALUES (
  gen_random_uuid(),
  'customer@example.com',
  '$2b$12$...', -- bcryptハッシュ
  'お客様の名前',
  'user',
  (SELECT id FROM organizations LIMIT 1),
  true
);
```

または、招待機能を使用してメール送信。

---

## 終了方法

1. ngrokのターミナルで `Ctrl + C`
2. お客さんは即座にアクセス不可になる

---

## トラブルシューティング

| 問題 | 解決策 |
|------|--------|
| ngrokが見つからない | PowerShellを再起動 |
| 接続できない | バックエンド/フロントエンドの起動確認 |
| CORSエラー | バックエンドを再起動 |
