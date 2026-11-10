# 全体型検査11件の原因調査（2026-11-09）

## 判定

製品コードの型不整合ではなく、ホスト作業ツリーの古い生成物と依存配置の不一致が原因。製品コード・既存利用者変更・.next・設定・依存を修正する必要性は今回認めず、変更していない。インストールと再起動も行っていない。全体型検査はなお未合格。

## 9件: 削除済みauth routeを10月8日の生成物が参照

- `.next/types/app/api/auth/login/route.ts:2,5`、logout:2,5、me:2,5の6件と、`.next/types/validator.ts:143,152,161`の3件。
- 参照する `src/app/api/auth/{login,logout,me}/route.ts` は存在しない。Gitの削除コミットは `46ae541fd03a72feec7a7c949da69e08db78cfbf`、2026-11-06 17:04 JST。「認証の中継をrewriteへ統一」が意図として記録されている。
- 現在の `frontend/next.config.mjs` は `/api/:path*` をbackendへrewriteする。`useAuthStore.ts` のAPI呼出先と一致する。削除済みNext APIルートを復元してエラーを消すのは誤った修復。
- 残る型生成物のmtimeは2026-10-08。ソース更新より前の生成物である。

## 2件: 宣言済みuser-eventが未配置

- `src/__tests__/EditableCell.test.tsx:15` と `SpreadsheetCellEditing.test.tsx:14`。
- package.jsonとpackage-lock.jsonはいずれもuser-event 14.6.8を要求する。一方、node_modules/@testing-library配下にはdom、jest-dom、reactだけがあり、user-eventは無い。
- node_modules/.package-lock.jsonもuser-eventを含まず、mtimeは2026-10-02。
- 対象テスト・package/lock・tsconfigには今回または利用者の未コミット差分が無い。既存のログイン遷移修正はwindow.location.replaceによるもので、この2件・9件と無関係。
- 対象テストは1文字ずつの入力、選択範囲、フォーカス、Tab/Enter/IME等を実イベントで検証する。dummy型、ts-ignore、テスト除外や単純fireEventへの置換で成功扱いにしない。

## メモリ内の再生成による分離試験

既存Nextに入っているcollectAppFiles/createPagesMapping/createRouteTypesManifest/generateRouteTypesFile/generateValidatorFileを使用し、現行11ページ・APIハンドラ0件から型を生成。ソース/テストは全て残し、TypeScript CompilerHostのメモリ内で生成物だけ置き換えた。Next CLI自体の実行ではない。

1. 通常tsconfig: 11件（既存の `frontend-full-types-output.txt`）。
2. routes.d.tsとvalidator.tsだけを更新する相当: 8件。古い個別auth型6件＋依存2件。next typegenの現行実装は2ファイルを生成するだけなので、古い個別型を自動清掃しない。
3. 空の型出力相当から現行型を生成: 2件。残るのはuser-event欠落だけ。製品ソースの新たなエラーは出なかった。

証跡: `check-fresh-types-overlay.cjs`、`frontend-fresh-types-overlay-result.json`、`frontend-typegen-update-only-result.json`。保護対象のpackage/lock・tsconfig・next-env・利用者のログイン2ファイル・既存生成物の前後SHA-256は一致。

## 安全な再開条件

- 現行のlockfileどおりの依存が揃う隔離された作業環境を用意し、新しい型出力からnext typegenと全体tscを実行する。依存インストールは今回の禁止範囲なので実施していない。
- 共有中のnode_modulesをnpm ciで置き換えたり、稼働中の.nextを消したりしない。既存環境を使うなら、使用中プロセスと影響を確認してから生成物を別途退避・再生成する。
- next typegenだけでは個別型6件が残ることに注意する。検査を通すための永続的なtsconfig除外は追加しない。
- 現時点の11件はホスト検査の問題であり、稼働中コンテナや公開サービスの故障を証明する結果ではない。
