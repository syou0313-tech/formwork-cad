# 型枠積算CAD 課題索引

2026-12-15にIssue管理を開始しました。**現在の担当・状態・証拠は各Issueを正本**とし、この表は固定キーから辿る索引です。
管理責任者は `syou0313-tech`。実作業担当は着手時に確定します。初回の次回確認予定は2026-12-21（日本時間）で、修正完了の約束ではありません。

[運用ルール](ISSUE_MANAGEMENT.md) / [第2版全項目の対応表](issue-management/BACKLOG_INDEX.md) / [仕様と証拠の対応](issue-management/REQUIREMENT_EVIDENCE.md) / [完成の線](COMPLETION_LINE.md) / [現行CIの検証範囲](CI_VERIFICATION_SCOPE.md)

## 課題一覧

| Issue | 安定キー | 優先度 | 完成条件・範囲 | 課題 |
|---|---|---|---|---|
| [#11](https://github.com/syou0313-tech/formwork-cad/issues/11) | `CAD-TRACKING` | P1 | 全条件の課題管理（製品の完成判定とは別） | 型枠積算CADの課題管理・週次確認を運用する |
| [#12](https://github.com/syou0313-tech/formwork-cad/issues/12) | `CAD-C1-QUANTITY` | P1 | 条件1 | 現行版の部材別独立検算と図面全体の拾い漏れを受入判定する |
| [#13](https://github.com/syou0313-tech/formwork-cad/issues/13) | `CAD-C1-EQUIPMENT` | P1 | 条件1 | 設備基礎の台数・位置・寸法を照合し、記録上の数量差を説明する |
| [#14](https://github.com/syou0313-tech/formwork-cad/issues/14) | `CAD-C1-REPLAY` | P1 | 条件1・2 | 読取v2の画像不一致・記録不足を切り分け、実図面で再検証する |
| [#15](https://github.com/syou0313-tech/formwork-cad/issues/15) | `CAD-C2-FLOW` | P1 | 条件2 | 実AIの図面取込から質問回答・承認・Excel/PDFまで通し検証する |
| [#16](https://github.com/syou0313-tech/formwork-cad/issues/16) | `CAD-C3-MIGRATION` | P1 | 条件3 | 既存案件の再計算差分と適用・数量変更通知の完了証拠を整える |
| [#17](https://github.com/syou0313-tech/formwork-cad/issues/17) | `CAD-C4-RECOVERY` | P1 | 条件4 | 現行運用の復旧・署名鍵・停止検知の証拠を突合する |
| [#18](https://github.com/syou0313-tech/formwork-cad/issues/18) | `CAD-C6-USABILITY` | P1 | 条件6 | 実務者が実案件を操作支援なしで帳票保存まで通す受入記録を残す |
| [#19](https://github.com/syou0313-tech/formwork-cad/issues/19) | `CAD-C5-SYNC` | P1 | 条件5・4 | 開発端末とGitHubの履歴を突合し、未同期成果の保全を確認する |
| [#20](https://github.com/syou0313-tech/formwork-cad/issues/20) | `CAD-C4-CAPACITY` | P1 | 条件4 | 開発端末の空き容量と検証再開条件を確認する |
| [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) | `CAD-NFR-SCOPE` | P2 | 条件4および非機能の範囲確認 | 非機能の点検観点と承認済み仕様・検証証拠を対応付ける |
| [#22](https://github.com/syou0313-tech/formwork-cad/issues/22) | `CAD-SLIT-ACCEPTANCE` | P2 | スリットの承認範囲確認／第2版候補 | スリットの対応範囲と数量・出力の受入証拠を確認する |
| [#23](https://github.com/syou0313-tech/formwork-cad/issues/23) | `CAD-HARDWARE-ACCEPTANCE` | P2 | 打込金物の承認範囲確認 | 打込金物の入力・保存・集計・帳票を一連の操作で検証する |
| [#24](https://github.com/syou0313-tech/formwork-cad/issues/24) | `CAD-JWW420` | P2 | 第2版（現行第1版の完成条件へ自動追加しない） | JWW 4.20で図形0件になる記録を再確認し、対応方針を決める |
| [#25](https://github.com/syou0313-tech/formwork-cad/issues/25) | `CAD-V2-INVENTORY` | P2 | 第2版の範囲維持・課題管理 | 第2版一覧166項目の状態とIssueの対応を再評価する |
| [#26](https://github.com/syou0313-tech/formwork-cad/issues/26) | `CAD-CI-DOCS` | P2 | 条件5・検証手順の整合 | AGENTSのE2E説明を現行CIの実行範囲に合わせる |
| [#27](https://github.com/syou0313-tech/formwork-cad/issues/27) | `CAD-REPO-VISIBILITY` | P2 | 条件4・資料共有の管理 | 現在のリポジトリ公開範囲と共有方針を記録する |

## 作業の前提

- 数量の受入 [#12](https://github.com/syou0313-tech/formwork-cad/issues/12) は、設備基礎 [#13](https://github.com/syou0313-tech/formwork-cad/issues/13) と読取の原因調査 [#14](https://github.com/syou0313-tech/formwork-cad/issues/14) の証拠を統合します。
- 実AIの通し [#15](https://github.com/syou0313-tech/formwork-cad/issues/15) と本人の自力操作 [#18](https://github.com/syou0313-tech/formwork-cad/issues/18) は別の受入です。
- 既存案件への適用 [#16](https://github.com/syou0313-tech/formwork-cad/issues/16) は数量の受入と復旧確認 [#17](https://github.com/syou0313-tech/formwork-cad/issues/17) を前提に進めます。
- 端末の同期 [#19](https://github.com/syou0313-tech/formwork-cad/issues/19) と容量 [#20](https://github.com/syou0313-tech/formwork-cad/issues/20) は監視記録の日付を付け、現在値を確認してから作業します。
- スリット [#22](https://github.com/syou0313-tech/formwork-cad/issues/22)、打込金物 [#23](https://github.com/syou0313-tech/formwork-cad/issues/23)、非機能 [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) は承認範囲と証拠を照合します。点検項目を新しい完成条件へ無断で追加しません。
- 第2版 [#25](https://github.com/syou0313-tech/formwork-cad/issues/25) の166記録は、複合・重複・一部解消・範囲定義を区別して追跡します。166件の未解決不具合とは数えません。

## 比較基準と完了判定

[週次確認の実行指示](issue-management/WEEKLY_REVIEW.md) に調査・Issue更新・報告の手順を記載します。


週次確認の直近の成功基準は、管理Issue [#11](https://github.com/syou0313-tech/formwork-cad/issues/11) の `cad-baseline` ブロックに記録します。確認不能な範囲は前回成功値を保持し、差分を取りこぼさないようにします。
各Issueは対象版・検証日・環境・入力・期待値・実測値・合否・根拠を確認してから完了にします。必要な人の受入が残っているものは開いたままにします。
