# 現行CIの検証範囲

確認日：2026-12-15（Asia/Tokyo）。確認対象：`f9ef8d1214b200913f0e7366885b322727b90b49`。

## 現行の扱い

**Playwright E2EはCIの対象です。** 実行するspec・ブラウザ・起動条件は [現行workflow](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/.github/workflows/ci.yml) のChromium工程を正本にします。spec数を文書へ固定して、追加時に古くなることを避けます。

同版の [CI実行](https://github.com/syou0313-tech/formwork-cad/actions/runs/49126317655) が成功したことを確認しました。AGENTSの「Playwright E2EはCI対象外」という古い説明を、2026-12-15に現行workflowのChromium工程を参照する説明へ訂正しました。この補足書を [Issue管理ルール](ISSUE_MANAGEMENT.md) と [週次確認](issue-management/WEEKLY_REVIEW.md) から参照します。

## 合格とする範囲

CIの合成案件によるブラウザ操作の合格と、実AI・実図面の読取から帳票までの受入、実務者本人の自力操作による受入を区別します。一般的なCI成功は、CIで実行していない受入の合格を意味しません。スキップは合格へ算入しません。

新しいコミットのCI結果は、そのコミットを対象とする実行URLで確認します。上の成功を将来のコミットへ引き継ぎません。

## 文書修正の記録

AGENTSの直接訂正を反映し、Issue管理の入口も追加しました。HANDOFFと第2版一覧から課題索引・対応台帳へ参照できます。変更コミットとworkflowの再照合結果、完了判定は [#26](https://github.com/syou0313-tech/formwork-cad/issues/26) と管理Issue [#11](https://github.com/syou0313-tech/formwork-cad/issues/11) に記録します。
