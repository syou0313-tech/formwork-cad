# 報告（frontend）: 案内のチャット

2026-12-04・作業ツリー `/home/syou/worktrees/formwork-cad/support-chat`（枝 `claude/support-chat`）。commit・push はしていない。`backend/` には書いていない（読んだだけ）。受け渡しの形は変えていない。

## 先に伝える事（司令塔の判断・ほかの担当との合わせが要る物）

1. **実画面での確かめは未実施**。試験（jsdom）と型検査だけ。色・重なり・大きさは、実画面（1920×1080 と 1366×768）でまだ誰も見ていない。
2. **案内役の答えは素の文字で出す**（改行はそのまま出る。`**太字**` などの記法は解釈しない。記法を読む部品は入っておらず、依存を足さない決まりのため）。今の `backend/src/services/support_chat/instruction.md`（21 行）には「記法を使わない」という指示が無い（grep で 0 件）。AI が `**…**` や `#` を返すと記号のまま見える。**instruction.md に「記法を使わず、素の文と改行で答える」を入れる必要がある**（担当は別の方）。
3. **「404 の環境ではボタンを出さない」の確かめ方が、backend の検査の順番に頼っている**。画面は開いた時に `POST /api/support/chat` へ会話が空の要求（`{"messages": [], "context": …}`）を送り、404＝切ってある／422＝使える、と見分ける（AI は呼ばれない）。今の backend（`backend/src/api/support_chat.py` の `require_enabled`）は 404 を中身の検査より先に返し、空の会話は 422 で断る作りで、試験 `test_disabled_returns_404_before_anything_else`・`test_invalid_messages_are_rejected_with_422` がそれを固定している（コードと試験を読んで確かめた。私は backend の試験を流していない）。**この順番を backend が変えると、切ってある環境でボタンが出る**（その時は、送った時の 404 で知らせを出し、閉じた後はボタンを消す所までは作ってある）。
4. **形への提案（変えていない）**: `GET /api/support/chat/status`（200 で `{"enabled": true/false}`）があると、(a) 検査の順番に頼らない (b) 切ってある環境で、画面を読み込むたびに 404 が 1 行ブラウザの記録に残るのを無くせる。今の形では、切ってある環境（設定の既定）で読み込みごとに 404 が 1 回出る（画面を移るたびには出さない）。

## 足した・変えたファイル

足した物（`frontend/src/features/support-chat/`）:

| ファイル | 中身 |
|---|---|
| `SupportChat.tsx` | 部品。出す・出さないの判断（`SupportChat`）と、ボタン・窓・吹き出し（`SupportChatPanel`） |
| `supportChatApi.ts` | 通信。`fetch`＋`ReadableStream` で `text/event-stream` を読む。使えるかの確かめ。401 の時の更新と送り直し |
| `supportChatModel.ts` | 決まり。出さない画面・画面の状態（context）・吹き出しの並び・sessionStorage |
| `SupportChat.test.tsx` | 画面の試験 20 件（fetch だけ差し替え、本文の読み取りは実物を通す） |
| `supportChatApi.test.ts` | 通信と決まりの試験 13 件 |

変えた物:

| ファイル | 変更 |
|---|---|
| `frontend/src/app/layout.tsx` | 2 行（import と `<SupportChat />`。`{children}` の後ろ） |
| `frontend/src/app/globals.css` | 25 行。答えを待つ間の点の動き（`@keyframes supportChatDot`・`.support-chat-dot`・動きを減らす設定の時は止める） |

`package.json`・`node_modules` は変えていない（依存を足していない。アイコンは部品の中の SVG 3 つ）。

## 流した命令と結果

対象の試験（`cd frontend`。共有の `node_modules` へ試験の控えを書かないよう `--no-cache` を付けた）:

```
$ npx vitest run src/features/support-chat --no-cache
 RUN  v4.1.11 /home/syou/worktrees/formwork-cad/support-chat/frontend


 Test Files  2 passed (2)
      Tests  33 passed (33)
   Start at  10:59:16
   Duration  6.08s (transform 801ms, setup 344ms, import 2.06s, tests 2.56s, environment 3.52s)

exit=0
```

型検査（出力なし）:

```
$ npx tsc --noEmit --incremental false
exit=0
```

- 1 回目は指示どおり `npx tsc --noEmit` で流した（終了値 0・出力なし）。これは git が追っている `frontend/tsconfig.tsbuildinfo` を書き換えるので、その 1 ファイルだけ `git checkout -- frontend/tsconfig.tsbuildinfo` で元に戻し、以後は `--incremental false` で流した。
- 頼まれていないが、足したファイルだけ `npx eslint src/features/support-chat src/app/layout.tsx` を流した（終了値 0・出力なし）。
- 流していない物: `next build`・`npm install`・`npm ci`・`npx next typegen`・全体の試験・docker。

試験が固定している事（仕様の「試験」の項目）:

| 仕様の項目 | 試験 |
|---|---|
| 開閉 | ボタンで開き入力欄にフォーカス・例の質問 3 つ／閉じるボタンと Esc で閉じてフォーカスがボタンへ戻る（変換中の Esc では閉じない） |
| 送ると吹き出しが増える | 利用者の吹き出し・送る中身（messages と context）・送信中は入力が止まり「止める」が出る |
| delta が 1 つの吹き出しに足される | 塊が出来事の途中で切れても 1 つの吹き出しに足される／次の質問に会話が古い順で付く／行末 `\r\n`・1 バイトずつ・接続を保つ合図でも読める |
| error の表示 | `message` をそのまま案内役の吹き出しに／通信が切れた時（つながらない・done 無しで終わる）は「通信が切れました。もう一度送ってください」／誤りの知らせは次の会話に入れない |
| 変換中の Enter で送らない | `isComposing`・keyCode 229・Shift+Enter では送らず、変換の外の Enter で送る |
| 404 の時はボタンが出ない | 確かめが 404 ならボタンなし（画面を移っても聞き直さない）／送った時の 404 は知らせを出し、閉じた後はボタンなし |
| そのほか | ログイン画面など 5 つの公開の画面では何も問い合わせない／未ログインでは出さない／「止める」で届いた分だけ残す／sessionStorage に 20 件まで・利用者ごと／「会話を消す」／取込の進み具合がある時は左へ寄る／401 は更新してから送り直す |

## 作りで決めた事

- **認証**: 既存と同じ cookie（`credentials: 'include'`）。基底の URL は `services/api.ts` の `API_URL`。header に載せる物は無い（`api.ts` は `withCredentials: true` だけで、CSRF 用の header は無かった）。
- **ログインの状態**: 既存の `useAuthStore` の `user` で見る。ログインせずに開ける画面（`/`・`/login`・`/invite`・`/terms`・`/privacy`。`middleware.ts` と同じ並び）では何も出さず、何も問い合わせない。作業画面を直接読み込んだ時は誰もストアを埋めないので、既存の `checkAuth()` を 1 回だけ呼ぶ（`ContinueStoppedImport` と同じやり方）。副作用: 作業画面を読み込み直した後も「その他」の中にメールアドレスが出るようになる。`checkAuth` を自分で呼ぶ画面（案件の一覧・設定）では `/api/auth/me` が読み込み時に 2 回になる。
- **ログインの期限切れ（60 分）**: 素の `fetch` は共有クライアントの自動更新を通らないので、401 の時は共有クライアントで `/api/auth/me` を 1 回呼んで更新させ、送り直す。更新できなければ、共有クライアントが従来どおりログイン画面へ案内する。
- **使えるかの確かめ**: 答えが「使える」「切ってある（404）」なら、読み込み直すまで聞き直さない。サーバーや通信の失敗で分からなかった時だけ、画面を移った時に確かめ直す。
- **会話の保存**: sessionStorage の鍵は `support-chat:messages:<利用者の番号>`（同じタブで別の人がログインし直しても、前の人の会話を見せない）。新しい 20 件。
- **サーバーへ送る会話**: 誤りの知らせと空の吹き出しを除き、1 件 2,000 字に切る（入力欄も 2,000 字まで）。
- **画面の状態（context）**: `path`・`project_id`（URL の案件番号。UUID の形の時だけ）・`screen`。画面名は、その画面の見出しに合わせた（`/projects`＝案件の一覧／`/projects/<id>`＝案件の作業画面／`/projects/<id>/review`＝読取確認／`/settings/organization`＝組織設定／`/settings/users`＝ユーザー管理／`/admin`＝管理者ダッシュボード。ほかは付けない）。`note` は送っていない（仕様の frontend の節が path と案件番号だけと言っているため）。
- **取込の進み具合を知るために、案件のストア（`useProjectStore`）を全画面の共通部分から読んでいる**。そのため、ログイン画面などの読み込みにもこのストア（約 1,600 行。three や fabric は含まない）が載る。

## 見た目で決めた事（色・大きさ・位置と理由）

- **色**: 製品は暗い配色。窓は既存の窓・浮かぶカードと同じ `bg-gray-900`・枠 `border-gray-700`・影 `shadow-2xl`（`QuestionListDialog`・`ImportProgressCard` と同じ）。利用者の吹き出しとボタンは製品の主の色の青（`bg-blue-600`。白い文字との明暗の比を 4.5 以上にするため、`--primary` の blue-500 より 1 段濃くした）。案内役の吹き出しは `bg-gray-800`＋枠。誤りの知らせは既存の注意の色（琥珀: `border-amber-600/60 bg-amber-900/20 text-amber-200`）。`tailwind.config.js` にある `muted`・`input` は `globals.css` に値が無かったので使っていない。
- **書体**: 画面全体の書体（Inter＋端末の日本語の書体）をそのまま継ぐ。吹き出しと入力欄は 14px、ボタン・例の質問は 13px、補足は 11〜12px。
- **ボタン**: 右下（下 16px・右 16px）。高さ 48px の両端が丸い形で、吹き出しのアイコンと「使い方を聞く」の文字を常に出す（マウスを乗せないと説明が出ない形は、初めての人に伝わらないため）。幅は約 140px。
- **窓**: 幅 400px・高さ 600px（画面が低い時は「画面の高さ − 80px」まで。上の帯を隠さない）。角の丸み 12px。上から、見出し（「使い方の案内」・「会話を消す」・閉じる）／会話／入力欄と送信。開いている間はボタンを消す。
- **吹き出し**: 利用者は右・案内役は左。角は 16px で、話し手の側の下の角だけ 6px。幅は窓の 85% まで。
- **送信中**: 空の吹き出しの中で点 3 つが順に小さく上下する（1.2 秒周期・動きを減らす設定では止まる）。入力欄は書けなくなり（薄くなる）、送信のボタンが「止める」に替わる。入力欄を `disabled` でなく `readOnly` にしたのは、フォーカスが外れて Esc や Tab が効かなくなるのを避けるため。
- **最初の表示**: 案内役のあいさつ（AI が答える事・数量や図面の中身には答えない事を書いた）と、「よくある質問」として例の 3 つ。押すとそのまま送る。
- **位置と重なり**:
  - 作業画面の右下には、取込の間だけ `ImportProgressCard`（下 16・右 16・幅 520px・`z-50`）が出る。出ている間は、ボタンも窓もその左（右から 548px。狭い画面では窓の左端が外へ出ない所まで）へ寄る。
  - 重なりの順は `z-40`。既存の窓（`z-50`・画面全体を暗くする）より下にした。理由: 取込の窓（`ImportWizard`）や面の区分の窓は画面いっぱいに近く、右下にボタンがあるので、上に載せると隠してしまう。**その代わり、既存の窓を開いている間は案内のチャットを押せない**（窓を閉じてから聞く形）。上に載せたい時は `z-40` を 1 か所変えるだけ。
  - 作業画面では、ボタンが右の「プロパティ」欄（幅 256〜320px）の下端の右寄り（約 140×48px）に載る。欄の中身が長くて下まで送った時、最後の行の右側が隠れる。
- **キーボード**: 開くと入力欄へ、閉じるとボタンへフォーカスが戻る。Enter で送信・Shift+Enter で改行・Esc で閉じる（どれも日本語の変換中は効かない）。ボタンには `aria-label`（使い方を聞く／会話を消す／案内を閉じる／送信／止める）、入力欄には「質問を書く」。窓は `role="dialog"`、会話は `role="log"`。
- 画面の指針（`~/.claude/design-principles.md`）は「Inter・既定の青を使わない」と言うが、今回は「製品の今の配色・書体に合わせる」指示なので、製品に合わせた。

## 出来なかった事・未確認の事

- **実画面での確かめは未実施**（上の 1）。特に見ていない物: 1366×768 での窓の収まり・作業画面の右下の重なり（プロパティ欄・表の右下）・取込の進み具合と並んだ時の位置・案件の一覧の右下（最後の案件の削除ボタン）・点の動き・日本語の実際の変換（試験は `isComposing` と keyCode 229 を付けたキーの出来事で確かめただけ）。
- **backend とつないだ確かめは未実施**（実際の `EventSourceResponse` を Next.js の rewrite 越しに読む所。文字が 1 つずつ届くか、まとめて届くか）。backend の試験も私は流していない。
- 会話が 12 件を超えた時に、サーバーが切った後の先頭が案内役の発言になる場合の扱いは backend の側（未確認）。
- 答えが失敗した時に、質問を入力欄へ戻す・送り直すボタンは作っていない（仕様の文言どおり「もう一度送ってください」と出すだけ）。
- 「会話を消す」は確かめを挟まずにすぐ消す。
