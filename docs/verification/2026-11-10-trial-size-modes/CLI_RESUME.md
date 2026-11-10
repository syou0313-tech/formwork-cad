# CLI 再開用引き継ぎ

## 最初の確認
- 作業場所: /home/syou/Projects/formwork-cad (Windows DESKTOP-4Q0A8PI の WSL Ubuntu)
- 記録時 branch: codex/cad-preflight-bottom-audit、HEAD: 3ef83164df17e72a6beb42eca2ccb78935ce8fbd。
- AGENTS.md、HANDOFF.md先頭、今回README.md、backend.md、ui.md、independent-review.jsonを読む。
- git status/branch/HEADを読み取り確認。多数の以前からの未コミット変更がある。reset/clean/stash復元/branch変更で消さない。branch/HEADが違っても自動で戻さない。

## 完成した準備
- 大中小radio3択。小1箇所3回、中2箇所6回、大4箇所12回の暫定案。全て抽出→先行候補を渡さない独立再読→分類。画質と安全工程は共通。
- 大は全頁完了/精度保証ではない。1/2/4は既存大型4ROIに基づく試験用の仮設定。自動図面size/難易度判定ではない。
- UIは選択のプレビューで実対象は未指定。費用未確定・送信不可。org/actor/project/floor/input/source/image状態変更で選択破棄。
- backend trial_size_modes.pyは参照専用。小は明示ROI必須、中は基礎0/土間0の候補、大は既存4候補。元契約全digest+mode/ROI/settingsへ結合。実費/保証capはnull。
- 既存disabled_ai_adapter/永続予算は変更していない。新modeとUI/backend/実実行は未接続。実承認/案件認可/履歴未実装。A→B→Aで同内容digestに戻っても実承認は存在しない。将来の承認ではgeneration/history/identityが別途必要。

## 安全制限
実AI・画像外部送信・課金・本番反映・既存Dockerのrestart/stop/down・インストール・commit/pushは今回行っていない。実図面送信と具体的な費用上限は未承認。以前のUSD6や100万input仮定による価格を保証済み上限にしない。token countは推定、モデルcontext1Mの厳密整数/適用料金等が未確認。
顧客原図・人の承認済み数量・本番DBは変更しない。実データ/キーをログ・repo・外部に出さない。テストは隔離DB・固定synthetic・空AIキーを使う。
WSL新規接続で一時 Wsl/Service/0x8007274c が出たが設定/再起動を行わず後に接続成功。再発時は正確な障害を報告し、OS/WSL修復を自動実行しない。

## 検証結果と限界
- producer純粋backend22、独立backend16が成功。既存局所契約も合わせたfocused結果はbackend-focused-result.json。
- UI focused83 (独立11含む)、全体901 passed/5 skipped、Node22 typegen/tsc/lint/build成功、元source/凍結copyのSHA一致。実ブラウザ視覚/E2E・実稼働APIは未確認。
- backend対象回帰は最終1626 passed、source SHA一致、exit0。reviewed-test-result.json / reviewed-test-output.txt参照。対象回帰であり全backend suite/本番CIとは区別する。
- 前段階までの安全回帰1588成功、通常UI既存881成功5skip。今回の結果で上書きせず日付/フォルダで区別する。

## 次に行う具体的作業
1. 今回diffと証跡を読み、既存変更と担当変更を分離する。source-diff.jsonとui-source-preservation.jsonを確認。
2. 実APIへ接続せず、隔離の画面で3択・対象未指定/費用未確定・org/案件/図面切替を目視/ブラウザE2E検証する。稼働中顧客画面にアクセスして書込テストしない。
3. 小/中/大の正式対象選択と閾値を設計し、必要ならユーザーに仮案を提示。大=全図面と誤認させない。現在の単なるradioを実承認に転用しない。
4. mode/対象/設定/原図byte変更時の承認失効をUI→backend→永続予算で統合。実送信無効を維持し、案件/組織認可、ABA履歴、並行/timeout/不明結果を合成検証する。
5. 実画像snapshot、正確なモデル/入力上限・適用料金・送信境界を確認してから、送信対象・回数・費用範囲の明示承認を得る。未確認なら送信しない。

## 再現コマンド例（実行前に内容確認）
cd /home/syou/Projects/formwork-cad
git status --short
git branch --show-current
git rev-parse HEAD
python3 -B docs/verification/2026-11-10-trial-size-modes/run_backend_focused.py
python3 -B docs/verification/2026-11-10-trial-size-modes/run_integrated.py cli

run_integrated.pyは既存Docker imageのみ・独自internal network/DB・外向き不可・source readonly・空AIキーで対象回帰を実行し終了時に作成した検証containerだけ停止する。顧客向け既存stackは対象外。全backend suite/本番CI完了を意味しない。

## CLIに渡す開始指示
型枠CADの作業を、既存プロジェクト /home/syou/Projects/formwork-cad で継続してください。まずAGENTS.md、HANDOFF.md先頭、docs/verification/2026-11-10-trial-size-modes/CLI_RESUME.mdと同README.mdを読み、git status/branch/HEADと最終検証JSONを確認してください。今回の大中小は1/2/4箇所・最大3/6/12回の仮設定で、同じ画質・抽出/独立再読/分類を維持する非課金プレビューです。実対象は未指定、費用未確定、実送信無効です。次は既存変更を保護し、隔離ブラウザでUIを確認し、必要な対象選択とUI/backend契約・承認失効の安全な接続を合成テストで進めてください。過去の未コミット変更を消さず、別branchへ勝手に移さず、顧客データ/本番DB/既存稼働stackを変更しないでください。実AI・画像外部送信・課金・本番反映・インストール・commit/pushは行わず、必要な判断は事前に報告してください。WSL接続が失敗した場合は環境を修復/再起動せず正確なエラーを報告してください。変更ファイル、実行した検証、未検証、次に必要な判断をHANDOFF.mdとREPORT.mdへ記録し、日本語で報告してください。
