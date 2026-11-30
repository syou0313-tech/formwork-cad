# 隔離環境でのブラウザ試験

リポジトリ直下で、Node.js 22、Docker、Playwright の Chromium を用意して実行する。
起動は現在のコミットのバックエンドを使い、空のデータベースに有効な合成利用者を作る。
利用者情報は使い捨て環境のディレクトリ内に保管し、試験には環境変数で渡す。
試験開始時に API で合成案件と部材を作る。図面原本や外部 AI は使わない。

```bash
(cd frontend && npm ci)
(cd frontend && bash ~/.claude/autorun/heavy-yield.sh npx --no-install playwright install chromium --only-shell)

export FWQO_STATE_DIR="$(mktemp -d)"
bash ~/.claude/autorun/heavy-yield.sh timeout 840 python3 frontend/e2e/isolated-stack.py up
bash ~/.claude/autorun/heavy-yield.sh timeout 840 python3 frontend/e2e/isolated-stack.py test e2e/data-grid.spec.ts
bash ~/.claude/autorun/heavy-yield.sh timeout 840 python3 frontend/e2e/isolated-stack.py down
rmdir "$FWQO_STATE_DIR"
```

他のファイルも同じ `test` コマンドでパスを指定する。長い試験ファイルは
`--grep` で分けて実行できる。試験や起動が失敗した場合も `down` で片付ける。
画面は 3838、API は 8838 を使う。どちらもループバックに限定する。
