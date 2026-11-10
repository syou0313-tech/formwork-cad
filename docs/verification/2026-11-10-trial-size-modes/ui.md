# 大中小の局所試験選択UI

## 実装内容
通常の読取確認画面（ReadingReview）で、小・中・大のnative radioを選択できる。3択だけを操作対象とし、選択内容・未確定の実対象・工程・回数・費用未確定・送信不可は折り畳まず表示する。

- 小: 最大1箇所 / 最大3回。中: 最大2箇所 / 最大6回。大: 最大4箇所 / 最大12回。この数は今回の局所試験の暫定計画であり、実送信契約の上限ではない。
- 全サイズとも1箇所につき抽出 → 候補を見せずに独立して再読 → 分類の3工程。自動再試行・追加呼び出しなし。画質を維持する方針で、サイズ差は確認範囲の違い。精度を保証せず、大を全図面完了にしない。
- 初期は未選択。サイズ選択後も実際の図面・頁・位置は未指定。現在の図面参照、旧ROI、backendの参照用4ROIを自動採用しない。
- 実費予想・保証済み費用上限は表示しない。費用未確定/根拠未検証を維持し、参考計算を保証へ昇格しない。
- サイズはコンポーネント内の一時状態だけ。API/store/localStorage/契約/承認/数量へ渡さない。新API・送信・承認ボタンなし。既存のAI取込機能を停止したとの意味でもない。
- 組織/利用者/案件/階/入力scopeと、図面ID/頁/画像URL（内容指紋を含む）/画像状態にkeyを結合。変更時に選択を破棄し、A→B→Aでも旧選択は復元しない。画像のload/error/removalは既存の出典隠蔽と連携する。
- 参照用backend契約はこのUIへ接続していない。送信契約・費用proof・実承認・送信直前保護は未取得/未検証のまま。

## 変更範囲と保護
担当変更は frontend/src/features/reading-review/ の LocalTrialPreparation.tsx、localTrialPreparation.ts、LocalTrialPreparation.test.tsx、ReadingReview.tsx、ReadingReview.test.tsx。独立担当が同ディレクトリに LocalTrialPreparation.independent.test.tsx を追加。

開始時から既に多数の未コミット変更があったため、編集直前のfrontend全ソース/設定/lockをハッシュ保存。他の差分を復元・削除しない。開始時のbaselineは /tmp/formwork-size-ui-baseline-7_0oz6aa/hashes.json。最終保護照合は ui-source-preservation.json に記録する。

## 検証
最終ソースを一意の/tmpへコピーし、既存Node22・既存依存および以前のlock検証済みuser-event overlayだけを再利用する。インストールなし、元node_modules/cache/.nextは変更しない。検証用cacheとNext生成物はコピー内へ分離。

最終ソースを /tmp/formwork-size-ui-i4brza71 に凍結して実行。
- focused: **83 passed**（独立UI 11件を含む）。
- 全体: **901 passed / 5 skipped**（64 files passed / 1 skipped）。
- next typegen / 全体tsc --noEmit / lint / build: **すべて成功**。lintには以前からのwarningが残る。今回対象のwarningなし。
- 元ソースと凍結ソースは検査前後のSHA一致。
- git diff --check -- frontend: 成功。
- 独立静的レビュー: 追加修正指摘なし。scope/source/画像状態ABA、未指定ROI、旧契約無視、ネットワーク/保存なしを合成DOMで確認。

run_ui.py、ui-verification.json、ui-*.logを参照。先行focused 72件は独立テスト追加前の参考結果で、最終結果は上記83件。パッケージ/lockを含む担当外の既存frontendファイルは開始時と同一。

検証中に別の新規WSL接続1回が Wsl/Service/0x8007274c で失敗した。既に接続済みの全体検証は正常継続し成功。作成対象レポートが未作成であることを読取確認後に再実行し保存。WSL/サービス再起動・設定変更はしていない。

## 未実施・制約
実ブラウザ/2幅の視覚確認・E2E、実稼働API/HTTP-Celery/実案件・実AI・外部送信・課金は未実施。jsdomによる操作/境界試験とbuildをライブ品質・精度・費用保証へ昇格しない。production npm auditは今回未実行で、既存の依存候補更新は採用しない。原本の外部差替を常時監視せず、再起動/配備/commit/pushはしない。
