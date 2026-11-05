# fe-code 監査報告（Frontend の作り・安全性・性能・操作のしやすさ／コード調査）

対象: `/home/syou/Projects/formwork-cad/frontend`（作業ツリー）。読むだけで、ファイルは変更していません。
画面操作は別担当（`ux-flow.md`）。認証・権限・取込・基盤・依存の既知脆弱性は別担当（`sec-auth.md` ほか）に任せ、重ねて調べていません。

実行したのは次の 2 つだけで、どちらも監査用の写し（`scratchpad/audit/frontend`）か作業フォルダの中です。

- `work/fe-code/zundo_probe.mjs`: 取り消し履歴の積まれ方を、製品と同じ設定で確かめる合成プローブ
- 厳格な型検査（`tsc --strict`）: 写しに対して実行。出力なし

用語: 楽観更新（サーバの応答を待たずに先に画面を変えること）／巻き戻し（失敗時に画面を元へ戻すこと）／仮想化（画面に見える行だけを描く方式）／エラーの受け皿（エラーバウンダリ＝画面の一部が例外で落ちても全体を落とさない仕組み）。

## 概要

通常の編集経路は思ったより丁寧に作られています。失敗時の巻き戻し、表の仮想化、3D と 2D の遅延読込、解放処理、更新トークンの一本化はいずれも現在のコードで効いていました。HTML の直接埋め込みも、製品コードには 1 件もありません。

弱いのは「編集の保存の作り」です。次の 3 点は、数量に効く値が画面と保存で食い違う、または黙って失われる経路です。

1. 取り消し（Ctrl+Z）は選択操作まで履歴に積みます。削除を取り消しても画面だけが戻り、保存は削除のままです（fe-code-01）。
2. プロパティ欄の一部は、1 文字打つごとに保存を発行します。階段・勾配・位置・符号が該当し、順序の制御もありません（fe-code-02）。
3. 保存は常に部材全体を送り、競合の検知がありません。別の人や別タブの変更を黙って上書きします（fe-code-03）。

この 3 点は「部材全体を送る PUT」が共通の根です。`ux-flow-03`・`ux-flow-04`・`ux-flow-10` も同じ根から出ています。変更項目だけを送る更新口と、版の照合を入れれば、まとめて解消します。

ほかには次の手当てが効きます。

- エラーの受け皿が全画面に無い（fe-code-06）
- ログイン維持の不整合で再ログインが出る（fe-code-04）
- 帳票リンクが失敗時に生の応答を見せる（fe-code-05）
- 共通の部品が無い（fe-code-12・13）

## 良い点

- **HTML の直接埋め込みが製品に無い**: `dangerouslySetInnerHTML` は 0 件、`eval` と `new Function` も 0 件です（`grep -rnE` の結果）。`innerHTML` は `src/core`・`src/modules` の旧ファイルだけで、これらはどこからも読み込まれていません。AI 応答やファイル名は React の通常描画で自動的に無害化されます。
- **外部タブのリンク**: `target="_blank"` は全 9 箇所に `rel` が付いています（`CalculationSummaryPanel` 5/5、`BreakdownPanel` 3/3、`DrawingCoverageReview` 1）。
- **クライアントに出る環境変数は `NEXT_PUBLIC_API_URL` だけ**です（`services/api.ts:10`）。写しのビルド出力にソースマップは 0 件でした（`find .next/static -name '*.map'`）。Server Actions と `next/image` の使用も 0 件です。
- **旧 HTML・js・css は画面に届かない**: `frontend/Dockerfile:19-21` の実行段は `public`・`.next/standalone`・`.next/static` だけを写します。写しの `.next/standalone` に HTML と `js/` はありません。`public` にあるのは `css/style.css`（どこからも参照なし）と `favicon.svg` だけです。
- **更新トークンの一本化**: `services/api.ts:28-42` で同時多発の 401 でも更新は 1 回だけです。15 秒で打ち切り、失敗時のみログインへ誘導します。
- **編集失敗時の巻き戻しは本当に効いている**: `store/useProjectStore.ts:588-603`（`updateMember`）、`:728-735`（`updateMembersBy`）、`:936-941`（`bulkUpdateClassification`）でサーバの正を取り直します。コメントの「是正済み」を現在の実装で確認しました。
- **遅延読込**: `Canvas2D.tsx:11`・`Canvas3D.tsx:9` が `dynamic()` で読み込みます。初期 JS 249kB に Three.js と Fabric は含まれません（写しの大きな分割ファイル 338kB・281kB・204kB は初期読込の外）。
- **解放処理**: `ThreeCanvas.tsx:181-207` はイベント解除、描画ループ停止、`renderer.dispose()`、`forceContextLoss()`、全オブジェクトの `dispose` を行います。`useFabricCanvas.ts:285` も `canvas.dispose()` します。
- **表の仮想化とキーボード**: `SpreadsheetTable.tsx:33` は仮想化済みです。`EditableCell.tsx:157-172` は Enter・F2・Tab・矢印に対応します（文字入力の開始は `ux-flow-01` の不具合あり）。
- **積算の待機**: `useCalculation.ts` は進捗通知（SSE）が切れると監視タイマーでポーリングへ移ります。無限待ちを防ぐ作りです。
- **型の負債が少ない**: 製品 94 ファイルを `strict: true` で検査してエラー 0 です（`tsc -p work/fe-code/tsconfig.strict.json` 終了 0）。`any` は製品コードで 19 件だけです。
- **CAD 画面の骨格は 1 画面固定**: `projects/[id]/page.tsx:125,284` は `h-screen` で、パネル内スクロールです。表を主役にする切替（`isTableFocused`）もあります。
- **補助項目の人による上書き**: `services/api.ts:298-310,468-484` は上書き値・理由・自動値の保持を備えています（部材の面積の上書きが無い点は `ux-flow-21`）。

## 指摘（重大度順）

### fe-code-01【high】取り消しは選択まで履歴に積み、削除の取り消しは画面だけ戻して保存に反映しない

- **確認方法**: 実行（履歴の積まれ方）＋コード読取（同期経路）
- **根拠**:
  - `store/useProjectStore.ts:945-952` の `temporal` は `partialize` と `limit: 50` だけで、`equality` の指定がありません。製品と同じ設定のプローブ（zundo 2.3.0）の実測は次のとおりです。
    ```
    after 2 selections + setLoading x2 (no project change) pastStates 4
    after 60 selections pastStates (limit 50) 50
    deleted flag true / undo#1 deleted true / undo#2 deleted false
    ```
    `ux-flow-10` が「段の内訳は推測」としていた点の原因はこれです。選択や読込表示の切替も履歴を 1 段消費し、上限 50 段を押し出します。
  - `hooks/useUndoRedo.ts:19-23` の `SYNC_FIELDS` は 10 項目だけで、`is_deleted`・`is_locked`・`properties`・`geometry`・`offset_*`・`grid_id_*` を含みません。`:59-69` は差分 0 で無言終了し、`:43` は差分確認前に「元に戻しました」と出します。
  - 同期の PUT は差分だけを送ります（`:73`）。しかし `backend/src/api/members.py:890-895` の受け口 `MemberCreate` は `type` と `name` が必須です（同 `:329-330` 付近）。この 2 つが揃わない差分は 422 になり、`ux-flow-10` の実測（4 回目で 422）と一致します。＝**サーバへの同期が通る場面がほぼありません**。
  - `useUndoRedo.ts:101-112` は入力欄を除外しません。セルや窓で文字を打っている最中の Ctrl+Z も奪い、案件の取り消しを実行します。`ctrlKey` だけで `metaKey` もありません。
  - 履歴の消去（`temporal.getState().clear()`）はどこにもありません（`grep` 0 件）。案件を移っても履歴が残ります。
  - `estimation_service.py:593` は `is_deleted = false` のみ数えます。
- **影響**: 部材を削除して取り消すと、表には部材が戻ったように見えますが、保存は削除のままで積算にも入りません。再読込まで気づけません。階段・勾配の `properties` や位置の変更も同じ形で画面と保存がずれます。本基準の critical（数量が気づかれないまま誤る）に当たり得ますが、削除→取り消しの操作が条件で、実画面の再現は未実施のため high としました。
- **調整案（推奨）**: 状態の写しを戻す方式をやめ、利用者の操作単位で `{部材ID, 変更前, 変更後}` を積む履歴に作り替えます。取り消しはサーバへの更新として実行し、応答で画面を確定します（fe-code-03 の項目別更新を使用）。同時に `useUndoRedo` で入力欄を除外し、`metaKey` に対応し、案件切替で履歴を消します。
- **次善案**: `temporal` に `equality: (a, b) => a.currentProject === b.currentProject` を足し、サーバ確定の `set` は履歴に積まず、同期項目を全項目に広げて全体を送ります。
- **目安**: M

### fe-code-02【high】プロパティ欄の一部が 1 文字ごとに保存を発行し、順序の制御がない

- **確認方法**: コード読取（順序逆転による誤保存は推測）
- **根拠**:
  - `components/properties/PositionSection.tsx:86,97,108,127,138,149`: `onChange={(e) => updateMember(member.id, { offset_x: parseFloat(e.target.value) })}`。`pos_z` も同じです。
  - `components/properties/StairSection.tsx:63,75,87,102,114,126`: `parseFloat(e.target.value) || 0` を `onChange` で保存します。`SlopeSection.tsx:88,105,124` も同じです。
  - `components/PropertyPanel.tsx:105`: 符号（name）を `onChange` で保存します。日本語入力の変換途中も送られます。
  - `store/useProjectStore.ts:541-587`: 1 回の `updateMember` が PUT と、応答での全項目上書きと、2.5 秒後の再取得を行います。取り消し（abort）も、同じ部材の順序管理もありません。バックエンドは寸法変更のたびに周辺を再計算します。
  - 一方 `DimensionSection.tsx:27-44` は手元の値を持ち、確定時（`onBlur`）に保存する正しい形です。同じパネル内で作りが割れています。
- **影響**: 蹴上げ `0.18` を打つと 0→0→0.1→0.18 の順に保存が走ります。応答が前後すると、打った値と違う値が残ったり、入力中の欄が古い値に戻って次の文字が別の桁に入ったりする恐れがあります。階段の段数・勾配は数量に直結します。ngrok 越しの遅延で起きやすくなります。
- **確定方法**: Playwright で PUT に 300 ms の遅延を入れ、`0.18` を打って保存値と欄の値を比べます。
- **調整案（推奨）**: 確定時に保存する共通部品 `CommitField`（手元の値を持ち、確定は blur と Enter、Esc で破棄、変換中は確定しない）を作り、上記の全入力欄を置き換えます。あわせて `updateMember` に部材単位の直列キューを入れ、新しい値が来たら古い未送信分は捨てます。
- **目安**: M

### fe-code-03【high】保存が常に部材全体の送信で、競合の検知がなく、別の人の変更を黙って上書きする

- **確認方法**: コード読取
- **根拠**:
  - `store/useProjectStore.ts:542`: `membersApi.update(memberId, { ...updatedMember, confirm_input: false })`。`:464`（ロック）、`:719`（一括）、`:778`（削除）、`:834`（復元）も全体送信です。
  - `backend/src/api/members.py:890-895` は `MemberCreate` 全体を受けます。
  - 版の照合は Frontend・Backend とも 0 件です（`If-Match|lock_version|expected_updated_at|expected_version|StaleData` の `grep`）。
  - 他者の更新を受け取る手段もありません（`BroadcastChannel`・定期再取得の `grep` は取込監視以外 0 件）。
  - `Member` には `updated_at` 列があります（`backend/src/db/models.py:766`）。
- **影響**: A さんが幅を直した後、朝から同じ画面を開いている B さんが同じ部材の高さを直すと、B さんの古い幅で A さんの修正が消えます。エラーも出ず、数量が変わります。同じ人の 2 タブでも起きます。`ux-flow-03`・`ux-flow-04`（古い輪郭を送り返して 422）も同じ根です。
- **調整案（推奨）**:
  1. 項目別更新の口 `PATCH /api/members/{id}` を設け、画面は変更項目だけを送ります（`ux-flow-03`・`-04`・`-10` が同時に解消）。
  2. 要求に読込時の `updated_at` を添え、不一致なら 409 を返します。画面に「他の人が更新しました（相手の値／自分の値）」の選択を出します。`updated_at` は既存列なのでスキーマ変更は不要の見込みです。
  3. 開いている案件の更新を 30 秒ごとか再表示時に確かめます。
- **承認**: API の意味が変わり、数量に効く保存経路です。**承認と計画が要る領域**として扱ってください。
- **目安**: L

### fe-code-04【medium】更新トークンが 7 日有効でも、60 分を過ぎるとログイン画面に飛ばされる

- **確認方法**: コード読取
- **根拠**:
  - `middleware.ts:36-42` は `access_token` クッキーの有無だけを見ます。
  - このクッキーは `backend/src/api/auth.py:180` で `max_age` が 60 分（`config.py:120`）のため、ブラウザから消えます。`refresh_token` は 7 日です（`auth.py:188`）。
  - 自動更新は axios の 401 時だけです（`api.ts:66-73`）。`login/page.tsx` は `checkAuth` を呼びません（`grep` で呼ぶのは `/projects` と `/settings/*` だけ）。
- **影響**: 翌朝の再訪、再読込、新しいタブ（「単価を設定する」の別タブリンクを含む）、60 分無操作の後のロゴクリックでログイン画面に飛びます。別タブで開いた単価画面だけログインを求められ、作業が止まります。
- **調整案（推奨）**: `middleware.ts` を `access_token` か `refresh_token` のどちらかがあれば通す形にします（有効性はこれまでどおり API 側で検査）。`/login` 表示時に `checkAuth` を 1 回試し、更新できれば戻り先へ送ります。`/projects/[id]` も `checkAuth` を呼びます（再読込後に「その他」のメール表示が空になるため）。
- **目安**: S

### fe-code-05【medium】帳票の出力リンクが素のリンクで、失敗時に生の応答が出る。古さの通知も読まれない

- **確認方法**: コード読取
- **根拠**:
  - `spreadsheet/CalculationSummaryPanel.tsx:107,120,129,138,147` は `<a href="/api/projects/.../export/..." target="_blank">` です。
  - `CalculationModal.tsx:442,450` は `<a download>`、`:402,410` は `window.location.href = url` です。
  - これらは axios を通らないので、401 の自動更新も日本語の案内も効きません。`backend/src/api/export.py:201` は未計算で 409 を返します。
  - `export.py:43-66` は古い数量に `X-Calculation-Stale` ヘッダを付けますが、Frontend の参照は 0 件です（`grep -rni`）。
  - `:402` の経路は失敗すると CAD 画面そのものが生の応答に置き換わります。
  - `MLITExportPanel.tsx:56` だけは `mlitExportApi.download`（axios の blob）を使っています。ただし `:70` で失敗文言を「エクスポートに失敗しました」に潰しています。
  - `CalculationSummaryPanel.tsx` の出力リンク 5 本は描画時に `useProjectStore.getState()` を読むため、案件が無いと `/projects/undefined/...` になります。
- **影響**: 長時間の後や未計算のまま押すと、別タブに JSON が出るか、画面を失います。保存値が古い時の警告もこの経路では出ません（案内は計算欄のバッジと根拠 PDF の表紙に限られます）。
- **調整案（推奨）**: `services/api.ts` に共通の `downloadExport(projectId, kind)` を作ります（axios の blob、401 更新、409 本文の案内を通知、`X-Calculation-Stale` があれば「古い数量です」の確認を挟む、処理中表示）。全出力リンクを `<button>` に置き換えます。
- **目安**: M

### fe-code-06【medium】エラーの受け皿が全画面に無く、1 つの例外で CAD 画面全体が落ちる

- **確認方法**: コード読取（実際の落ち方は未実行）
- **根拠**:
  - `error.tsx`・`global-error.tsx`・`not-found.tsx`・`loading.tsx` は 0 件で、`ErrorBoundary`・`componentDidCatch` も 0 件です（`find`・`grep`）。
  - `ThreeCanvas.tsx:89` の `new THREE.WebGLRenderer(...)` は例外の受け止めの外にあります（`try` は `:222` 以降のみ）。
  - 案件の読込失敗は `useProjectLoading.ts:38` のモーダル（`ErrorModal.tsx`。閉じるだけで、一覧へ戻る導線が無い）だけで、下は `No Project` の空画面です（`projects/[id]/page.tsx:140`）。
- **影響**: 一般的には、受け皿なしの描画例外で画面全体が Next.js 既定の英語の例外画面に置き換わります。遠隔デスクトップや古い GPU で WebGL が使えない PC では、「3D 表示」を押しただけで表と図面ごと消えます。URL の間違いや権限なしでは英語の 404 か、行き場のない空画面になります。
- **調整案（推奨）**:
  - `app/error.tsx`・`app/global-error.tsx`・`app/not-found.tsx`（日本語、再試行と一覧へ戻る導線、Sentry 通知の口）を置きます。
  - `Canvas2D`・`Canvas3D`・`SpreadsheetPanel`・`PropertyPanel` をパネル単位の受け皿で包み、図面が落ちても表で作業を続けられるようにします。
  - `projects/[id]/loading.tsx` を置きます。読込失敗は状態別（404、403、通信失敗）に画面内で案内します。
- **目安**: M

### fe-code-07【medium】失敗しても成功と出る箇所と、状態が変わらない「自動保存」表示

- **確認方法**: コード読取
- **根拠**:
  - `FabricCanvas.tsx:403,410`: `updateMember` は失敗時に例外を投げず `false` を返す（`useProjectStore.ts:602`）のに、戻り値を見ず `:414` で `toast.success('位置を保存しました')` を出します（同じファイルの `:503` は `const saved =` で正しく見ています）。
  - `SpreadsheetPanel.tsx:1085-1086`: `ids.forEach(id => updateMember(id, dimensions))` の直後、結果を待たず「N件の寸法を更新しました」と出します。失敗件数ごとに `fetchProject` も走ります。
  - `projects/[id]/page.tsx:196-202`: 「自動保存」の緑の点は固定表示で、保存中も失敗中も変わりません。
  - `beforeunload` は 0 件です（`grep`）。貼り付け（`SpreadsheetPanel.tsx:432-439` の逐次保存）の途中で閉じても警告が出ず、半分だけ保存されます。
- **影響**: 拒否された移動に「保存しました」が出ます。通信が切れて保存が進まなくても緑のままで、利用者は保存の成否を判断できません。
- **調整案（推奨）**:
  - ストアに保存中件数と最後の失敗を持たせ、ヘッダの表示を「保存中… / 保存済み / 保存できませんでした（再試行）」に変えます。
  - 保存中件数が 1 以上の時だけ `beforeunload` を出します。
  - 上の 2 箇所は `updateMember` の戻り値を集計して結果を出します。
- **目安**: M

### fe-code-08【medium】API エラーの通知が二重で、英語の生文言や `[object Object]` が出る。通信断と無応答の扱いもない

- **確認方法**: コード読取（`[object Object]` は `ux-flow-10` の実測あり）
- **根拠**:
  - `services/api.ts:53-56` は `detail` が配列でもそのまま文字列にします（FastAPI の 422 は配列）。`:86-88` で全エラーに `toast.error('System Error: ' + msg)` を出します。
  - 抑止の `suppressErrorToast` を実際に使う呼び出しは `importTaskWatcher.ts:181` の 1 箇所だけです。
  - このため `updateMember` などは独自の通知と二重に出ます（`useProjectStore.ts:597`）。背景処理の失敗（`refreshProjectStatus` など）も利用者に出ます。
  - `axios.create`（`:12`）に `timeout` がありません。`navigator.onLine`・`offline` の監視は 0 件です。失敗後の取り直しが通信断で失敗すると、楽観更新の値が画面に残ります。
  - `formatApiError`（`constants/errorMessages.ts:27`）も `detail` が配列の時は文字列化しません。
- **影響**: `ux-flow-11` の文言の問題は、ここが一箇所の根です。無応答ではスピナーが終わりません。
- **調整案（推奨）**:
  - `api.ts` の共通処理を「分類（`apiError = {kind, status, messageJa, fields}`）を付けて reject するだけ」にし、通知は呼び出し側か `notifyApiError(e)` の 1 関数に寄せます。
  - 422 の配列は項目名つきの日本語に変換します。
  - 既定 `timeout` は 30 秒（取込・出力は個別に延長）にします。
  - 通信断の帯を画面上部に出し、復帰時に再取得します。
- **目安**: M

### fe-code-09【medium】案件全体が 1 つのオブジェクトで、再描画の範囲が広い。編集 1 回で図面を 3 回作り直す

- **確認方法**: コード読取（体感・実測は未実施）
- **根拠**:
  - セレクタなしの `useProjectStore()` が 39 ファイルにあります（`grep -rc`）。うち `projects/[id]/page.tsx:65-68`、`SpreadsheetPanel.tsx:154`、`FabricCanvas.tsx:60`、`Sidebar.tsx:71` は主要画面です。ストアのどの項目が変わっても再描画します。`React.memo` は 0 件です。
  - `FabricCanvas.tsx:77-83,529` は `currentProject` が変わると `canvas.clear()` して全部作り直します。`updateMember` は 1 回の編集で `currentProject` を 3 回差し替えます（楽観更新 `:519`、応答 `:549`、2.5 秒後 `:569`）。`isTableFocused` で図面を隠している間も同じです。
  - `ThreeCanvas.tsx:736` も同じ依存です。
  - `spreadsheet/BreakdownPanel.tsx:782-841` は仮想化なしで全行を描きます（仮想化は `SpreadsheetTable` だけ）。
  - `__tests__/Performance.test.ts` の「10,000オブジェクト負荷テスト」は座標変換の速度だけで、描画は測っていません。
- **影響**: 49〜785 部材の実案件で連続編集すると、入力遅延と図面のちらつきにつながる恐れがあります。遅延の実測はまだありません。
- **調整案（推奨）**:
  1. 主要 4 画面をセレクタ＋`useShallow` に置き換えます。
  2. 部材を ID 引きの正規化された形でストアに持ち、Fabric は差分更新（変わった部材のオブジェクトだけ差し替え）にします。
  3. `isTableFocused` 中は再構築を止め、戻る時に 1 回だけ作ります。
  4. 内訳書は階・部位の折りたたみを既定にするか、仮想化します。
  5. 785 部材の合成案件で入力遅延と再構築時間を測る試験を 1 本足します。
- **目安**: L

### fe-code-10【medium】一括操作が部材ごとの保存要求を並列・逐次で多発し、接続制限に当たり得る

- **確認方法**: コード読取（制限に当たるかは未実行）
- **根拠**:
  - `useProjectStore.ts:704-726`: 並列の PUT で、コメントにも「Current approach is OK for < 100 items」とあります。
  - `:886-888`: `bulkConfirmMembers` は 1 件ごとに PUT と状態再取得（`:629`）を逐次で行います。
  - `SpreadsheetPanel.tsx:1085`: 並列です。
  - `backend/src/core/rate_limit.py:40`: `default_limits=["300/minute"]`。接続元ごとの枠なので、同じ事務所の回線は枠を共有します。
  - 一括の口 `membersApi.bulkUpdate` は既にあります（`useProjectStore.ts:934`）。
- **影響**: 同名の部材が多い行の編集や複数行の貼り付け（20 行×20 部材で 400 要求）、300 件超の一括確認で 429 が混ざり、一部だけ保存されます。失敗は通知されますが、やり直しの手間が大きく、要求ごとに再計算も走ります。
- **調整案（推奨）**: 寸法・確認も一括の更新口へ寄せ、トランザクション 1 回＋再計算 1 回にします（全件成功か全件拒否。`services/api.ts:536` の手動一括追加と同じ方針）。入力確認の一括は「確認の根拠」を守る必要があるので、**承認と計画が要る領域**として仕様を決めます。
- **目安**: M

### fe-code-11【medium】案件を移ると前の案件の内容が一時的に見え、遅れた応答で入れ替わる恐れがある

- **確認方法**: コード読取（競合の再現は未実行）
- **根拠**:
  - `hooks/useProjectLoading.ts:25-43` の読込に、取り消しも前回応答の無視もありません。
  - ストアは画面遷移で消えません。`setProject(null)` の呼び出しは 0 件です（`grep`）。
  - ストア内の `fetchProject`（`useProjectStore.ts:386-393`）には同じ問題への対策があるのに、最初の読込には入っていません。
- **影響**: 案件 B を開いた直後の数秒間、URL は B で見出しと部材は A のままです。A の応答が遅れて届くと、B の URL で A の内容が表示され続けます。この状態の編集は A に保存されます。
- **調整案（推奨）**: `useProjectLoading` の開始時に案件・階・選択・履歴をリセットし、読込表示を出します。応答適用の前に要求した ID と現在の URL の ID を比べ、不一致なら捨てます。
- **目安**: S

### fe-code-12【medium】CAD 以外の画面が縦積み・ページスクロール・幅制限で、共通の枠も部品も無い

- **確認方法**: コード読取（画面の実測は `ux-flow-07` 参照）
- **根拠（レイアウト）**:
  - `/projects`（`projects/page.tsx:153-154,181,240`）: `min-h-screen p-8`＋`max-w-6xl`＋カード 3 列（`lg:grid-cols-3`）。カード 1 枚の面積が大きく、件数が増えるとページがスクロールします。検索・並び替えの実装は無いです（`search|sort|検索` の `grep` 0 件）。
  - `/admin`（`admin/page.tsx:303,316,487,619`）: `min-h-screen`＋`max-w-7xl p-6`＋タブ。設定は `max-w-3xl`、単価等は `lg:grid-cols-3`。
  - `/settings/users`・`/settings/organization`（`:153,168`・`:85,100`）: `min-h-screen`＋`max-w-4xl`＋`space-y-6` の縦積み。
  - `/projects/[id]`: `h-screen` で固定は良好ですが、左 `w-64`＋中央＋右 `w-64 lg:w-80` の 3 分割です（`Sidebar.tsx:340`、`PropertyPanel.tsx:74,90`）。右は未選択でも幅を占めます。
- **根拠（共通部品）**:
  - `components/ui` はありません。全面を覆う窓は 13 種すべて個別実装です。ボタンは生の `<button>` が 181 個で、クラス直書きです。
  - 配色も `bg-card` 13 件に対し `bg-gray-*` 199 件、`bg-zinc-*` 91 件、`bg-[#…]` 11 件で揺れています。
  - 画面をまたぐ共通の見出しや導線もありません（`/settings/*` への移動は `settings` 内の相互リンク 2 件だけで、一覧や CAD からの入口は `grep` で 0 件。`sec-auth-10` と一致）。
  - 書体は `Inter`（`layout.tsx:7`。`design-principles.md` が禁止）で `latin` のみ、日本語は端末任せです。
- **良い点**: 表示と編集のモード切替はほぼありません（`EditableCell` のセル単位、`OpeningEditor`・`GridEditor` のフォーム開閉のみ）。
- **影響**: 全案共通の画面原則（横幅いっぱい・1 画面固定・パネル内スクロール）から外れ、画面ごとに別製品のように見えます。案件一覧は件数が増えるほど探しにくくなります。
- **調整案（推奨）**:
  - 共通の操作卓の枠 `AppShell`（上部の導線＋本体 `h-screen overflow-hidden`＋パネル内スクロール）と部品 `components/ui/{Button,Dialog,Field,Table}` を作り、色を CSS 変数に一本化します。
  - `/projects` を横幅いっぱいの表（名前・基準・更新日・状態、検索・並び替え、行内編集）に変えます。
  - `/admin` と `/settings` は 1 つの管理画面の左タブ＋右の作業面に統合します（細い列を増やさない）。
  - CAD の右パネルは未選択時に畳みます（`ux-flow-07` と同じ）。
  - 書体は日本語の同梱フォントへ替えます。
- **目安**: L

### fe-code-13【medium】キーボード操作とコントラストが弱い（モーダルのフォーカス管理なし、小さく薄い文字）

- **確認方法**: コード読取と計算（`grep` の件数、コントラストは Python で算出）
- **根拠**:
  - 全面を覆う窓 13 種（起動演出 1 を含む）のうち `role="dialog"` は 2 件（`CalculationModal`・`DrawingTraceModal`。ほかに `MemberEditor`）です。初期フォーカス（`autoFocus`・`.focus()`）を持つのは表のセル `EditableCell` だけで窓は 0 件、閉じ込めも 0 件です。`ErrorModal`・`Sidebar` 内・`projects/page.tsx` の窓は Esc も効きません。
  - `outline-none` は 54 箇所で `focus-visible` は 0 件です（`focus:ring` は 19 件）。`tabIndex` は 1 件です。
  - 表は `<table>` でも `role="grid"` でもない `div` です（`SpreadsheetTable.tsx`。`role=` 0 件）。
  - `<label>` 81 個に対し `htmlFor` は 26 個です。`PositionSection.tsx:81` などは入力と結び付いていません。
  - `text-[9〜11px]` が 74 箇所、`text-xs` が 340 箇所あります。`title=` 135 に対し `aria-label` 77 で、説明の多くはマウスを載せないと読めません。
  - 文字色 `text-gray-500`（145 箇所）・`text-zinc-500`（28 箇所）は `#141419` の上で 3.8:1、`text-gray-600` は 2.43:1 です。基準の 4.5:1 を下回り、10px の補助文字に多く使われています。
  - アイコンの多くは絵文字で、端末で見え方が変わります。
  - `useKeyboardShortcuts.ts` は作られたまま未接続です（`grep` で参照 0 件）。1-9 の階切替、Space、M、Esc は動きません。
- **影響**: 現場の PC（画面が小さい、明るい部屋）で補助情報が読みにくくなります。モーダルを開いても Tab が背後の表へ抜けます。マウス前提の操作が増え、積算の連続入力の速度が落ちます。
- **調整案（推奨）**: fe-code-12 の `Dialog` 部品に初期フォーカス、閉じ込め、Esc、戻りフォーカスを集約します（ネイティブ `<dialog>` の `showModal()` が最短）。文字色は `gray-400` 以上（7.2:1）へ、最小文字は 12px へ置き換えます。`:focus-visible` のリングを全体 CSS で定義します。表に `role="grid"` と矢印操作の範囲を与えます。`useKeyboardShortcuts` は接続するか削除します。
- **目安**: M

### fe-code-14【medium】もっとも誤りが数量に響く操作の試験が手薄

- **確認方法**: コード読取（ファイル一覧と `grep`）
- **根拠**:
  - Vitest 29 ファイルの内訳: 部品 15、CAD 画面 1、ストア 3、サービス 4、フック 2、その他 4（貼り付け解析・図面形式・性能・結合）。
  - 専用の試験が無いもの: `EditableCell`（`SpreadsheetPaste.test.tsx` で触れるだけ。`ux-flow-01` の critical は 1 文字ずつ打つ試験があれば検出できた）、`useUndoRedo`・`HistoryControl`（`page.test.tsx:31,36` でモックに置換）、`FabricCanvas`（ドラッグ保存）、`ThreeCanvas`、`middleware.ts`、`login`・`admin`・`settings/*`・`invite`、`properties/PositionSection`・`StairSection`。
  - Playwright 5 本は CI の外です（`.github/workflows/ci.yml:111-128` は型検査・lint・Vitest・build のみ）。カバレッジ設定もありません（`vitest.config.ts`）。
- **影響**: 型検査も単体試験も全通過のまま、`ux-flow-01`・`-03`・`-04`・`-10` の誤りが残りました。試験は「部品が呼ばれたか」寄りで、「打った値が保存されるか」を確かめていません。
- **調整案（推奨）**: 隔離スタックを CI で起動し、Playwright の「打った値＝保存値」の試験を CI 必須にします（セルへの連続入力、Tab 移動で複数項目、追加→寸法入力、削除→取り消し、2 タブ競合、取込→確認→計算→帳票）。`EditableCell` と `useUndoRedo` は単体試験も足します。
- **目安**: M

### fe-code-15【low】使われていない旧コードが約 1.2 万行残る

- **確認方法**: コード読取＋写しのビルド出力
- **根拠**:
  - `src/core`・`src/modules` は 4,003 行です（`grep` で製品からの import 0 件）。`frontend/js`・`css` は 8,300 行です。ほかに HTML 8 本と `test_backend_connection.js`、`public/css/style.css` があります。
  - 製品コードにも未使用の `hooks/useKeyboardShortcuts.ts`、依存の `react-hot-toast`（import 0 件）、`components/`・`features/`・旧 `modules/` の三重の置き場があります。
  - lint 警告 61 件のうち 32 件は旧 `core`・`modules` のものです（製品は 29 件: `any` 20、未使用変数 6、依存漏れ 3）。
  - `tailwind.config.js:4` の走査対象にも入っています。
- **影響**: 画面に届く実害はありません（良い点の確認どおり）。読み手と AI が誤って旧実装を参照する原因になり、`grep` の結果に `innerHTML` などの雑音が混ざります。
- **調整案（推奨）**: 上記を削除し（git 履歴に残ります）、`src/features` か `src/components` のどちらかに置き場を寄せます。`.dockerignore` に HTML と js を足します。
- **目安**: S

### fe-code-16【low】型の厳格さとビルド時の lint が切られたまま（有効化の費用はほぼゼロ）

- **確認方法**: 実行（写しに対して）
- **根拠**:
  - `tsconfig.json:10` は `"strict": false`、`next.config.mjs:8-11` は `ignoreDuringBuilds: true` です（CI では lint を別に実行）。
  - `tsc --noEmit --incremental false --strict` の実行結果は、製品コード 0 件、`e2e/scenarios.spec.ts:16` の 1 件だけでした。
  - lint の依存漏れ 3 件: `admin` の `fetchData`、`AIVisionImportPanel` の `confidenceThreshold`、`AdditionalItemsSection` の設定値です。`eslint-disable` は 18 行あります。
- **影響**: 今は綺麗でも、`null` の見落としがいつでも入り込める状態です。依存漏れは古い値で動く原因になります。
- **調整案（推奨）**: `strict: true` を有効にし、e2e の 1 件を直します。CI の lint に `--max-warnings 0` を段階的に適用します。依存漏れ 3 件は個別に直します。
- **目安**: S

### fe-code-17【low】配色の変数が未定義で、薄くしたはずの文字が薄くならない

- **確認方法**: コード読取（`grep -n 'muted\|--input' src/app/globals.css` が 0 件）
- **根拠**: `tailwind.config.js` は `--muted`・`--muted-foreground`・`--input` を参照しますが、`globals.css` の `:root` に定義がありません。`text-muted-foreground`（12 行）、`bg-muted`・`border-input`（5 箇所）が該当します。一般的には、未定義の `color: var(...)` は継承値になり、背景は透明になります。
- **影響**: 見出しと補助文の差が出ません（`projects/[id]/page.tsx:139` など）。コード内の `6.47:1` などのコントラストの記録（`page.tsx:208-211`）とも食い違う恐れがあります。
- **調整案**: `globals.css` の `:root` に 3 変数を定義します。fe-code-12 の色の一本化で片付きます。
- **目安**: S

### fe-code-18【low】規約の「直接 fetch 禁止」に外れた箇所

- **確認方法**: コード読取（`grep -rnE '\bfetch\('`）
- **根拠（ブラウザ側の全件）**:
  - `store/useAuthStore.ts:53,103`（コメントで意図的と明記）
  - `app/invite/[token]/page.tsx:67,91,143`（招待の検証・受諾）
  - `app/api/auth/*/route.ts` の 3 件はサーバ側なので対象外です。
  - 素の HTTP としては fe-code-05 のリンク群、`useCalculation.ts:129` の `EventSource` があります。
  - 静的に読み込める `services/api` を動的に読み直す箇所も 6 ファイルにあります（`Sidebar.tsx:126,148,176,192,233,586,667` など）。分割の効果はありません。
- **影響**: 招待の 3 件は未認証の経路で、更新の迂回による実害はありません。文言と通知の扱いが他と揃わない程度です。
- **調整案**: 招待 3 件を `invitationsApi` に移し、エラー表示は `apiErrorMessage` を使います。ログインの 2 件は `suppressErrorToast` と認証除外で共有クライアントへ寄せ、規約の例外を無くします。
- **目安**: S

### fe-code-19【info】応答ヘッダが無いことの、この画面での実害

- **確認方法**: 応答の実測は `sec-auth-14`。ここではコードからの評価のみ。
- **評価**:
  - `X-Frame-Options`・`frame-ancestors` が無いので、他サイトへの埋め込みによる誤操作の誘導（クリックジャッキング）が成立し得ます。CAD はドラッグや編集が即保存なので、実害の説明がしやすい対象です。ただしクッキーは `samesite=lax` で、別サイトの枠内では送られない可能性が高く、実際の成立は限定的です（一般的な知識に基づく）。
  - Content-Security-Policy は `dangerouslySetInnerHTML`・`eval` が 0 件なので導入しやすい状態です。外部接続は `globals.css:1` の Google Fonts だけなので、これを外せば `connect-src 'self'`・`img-src 'self' blob: data:` で足ります。`sec-auth-02`（戻り先でのスクリプト実行）の二重の防御にもなります。Next.js の内部スクリプトには nonce か `'unsafe-inline'` が要ります。
- **調整案**: `sec-auth-14` の案を採用します。`next.config.mjs` の `headers()` に `frame-ancestors 'none'` を含む方針を入れます。
- **目安**: S

## 未確認範囲

- **実画面での再現**: fe-code-01 の削除→取り消し、fe-code-02 の順序逆転、fe-code-11 の遅れた応答は、ブラウザでの再現をしていません（担当範囲が静的調査のため）。fe-code-01 の履歴の積まれ方だけはプローブで実測しました。
- **性能の実測**: 785 部材や 3,000 部材での入力遅延、Fabric・Three の再構築時間、メモリの増え方は未測定です。コードからの評価にとどまります。
- **稼働イメージそのもの**: 旧ファイルが配信されない確認は、監査用の写しのビルド出力と `Dockerfile` によります。稼働中のコンテナは保全イメージから起動しており、中身は直接見ていません。
- **読んでいない範囲**: `CalculationModal`・`AIVisionImportPanel`・`ImportWizard`・`Sidebar`・`BreakdownPanel` の内部は、検索で当たりを付けた箇所だけ読みました。`AIAnalysisPanel`・`DrawingTraceModal`・`admin` の細部は読んでいません。
- **支援技術**: 読み上げソフトの実機確認はしていません。コントラストは色の値からの計算で、不透明度の重なりは考慮していません。
- **スマートフォン・タブレット**: 調べていません。
- **Next の既知脆弱性の該当性**: 指示により `sec-auth-18`・`infra-ops` に委ねました。コード側の事実として、`next/image`・Server Actions の使用は 0 件、`middleware.ts` はあり、`/_next/image` は `middleware.ts:58` で認証ガードの対象外です。
