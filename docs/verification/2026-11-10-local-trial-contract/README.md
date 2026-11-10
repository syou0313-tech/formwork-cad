# 局所試験の上限根拠・送信契約の非課金準備

## 結論
送信の準備条件は具体化したが、**実行可能な保証済み費用上限はまだ得られていない**。実承認・実HTTPも未接続。実AI、token-count/Models API、キー読取、実図面外部送信、課金、インストール、稼働反映は行っていない。

## 具体的な対象と契約
- イエローハット大型の基礎・土間各1頁から200dpi1792²の局所4PNG。原図2件とPNG4件のbyte size/SHAをローカルで再検証し一致。
- 各頁ROI [4500,5700,6292,7492) と [8300,1300,10092,3092)。overviewや全頁PDFそのものを将来の送信対象へ加えていない。
- 候補送信先 Anthropic https://api.anthropic.com/v1/messages、Fable 5.1の抽出/独立再読8試行、Sonnet 5.5分類4試行、計最大12。独立再読に先行回答を渡さない。
- system・工程prompt・schema・画像SHA/size・source関係・モデル・出力上限8192/2048・再試行0・追加工程0・cache/compaction/fallback/tools等禁止をreference-only契約へ固定。local-reference-contract.json、local-integrity-result.json参照。org/actor/期限はnullのまま、実承認を捏造しない。
- 新service local_trial_contract.py は実送信を常時拒否。callerの自己申告だけでproof/approvalを通せない。ローカルhash確認は不変byte snapshotの保存ではなく、確認後の差替は防げない。

## 費用を保証できない理由
一次情報・独立調査の双方で、16,384入力token上限は未証明。token-countも推定であり、画像4096tokenだけではprompt/schema/provider追加分を保証できない。

公式context超過拒否と失敗非課金には根拠があるため、正確なcontext上限全部を予約する代替は検討できる。ただし対象モデル公開資料の1Mが厳密に何tokenか確認できていない。1,000,000と仮定すると下記のAPI小計予約になるが、**全て仮定付き、実費予想でも保証済み上限でもない**。
- 抽出1回: USD10.409600、候補cap11。独立照合なし。
- 1ROIの抽出/再読/分類3回: USD22.839680、候補cap25。
- 4ROIの12回: USD91.358720、候補cap100。

以前のUSD4.800512/cap6も未証明の16,384入力を前提としていたため、実行に使わない。正確なprovider上限・対象モデルsnapshot・適用料金・追加課金なしの最終payload/transportを確認するまで停止。税・為替・手数料/組織料金も未確定。timeout/切断は課金され得るため予約を戻さない。compaction/fallback等は同一HTTP内複数samplingがあり、max_tokensだけでは全請求を制限できない。

公式根拠と詳細はprovider-bound-evidence.md/json、独立検算はindependent-provider-review.json。実際の数値metadataを得るための認証付きModels APIも今回は未実施。

## 偽通信で検証したこと
新契約と別のfixed fixtureを使い、固定非PNG bytes以外を拒否。取消先勝ち/送信先勝ち、期限境界、原本/PNG差替、契約改変、同一attempt/別attempt競合、失敗/timeout/不明commit時の予約保持を検査。

保証は同一processの**同一dispatcher instance**内での最終検査→固定recorderまでのみ。別instance/複数worker/クラッシュ耐性/実DB claim後から実HTTPまでの取消・原本差替の窓は解消していない。既存永続予算との接続も今回追加していない。fake成功を本番安全保証へ昇格しない。

独立reviewでUNC/network/device風パスを読取前拒否、期限None拒否、instance限定の説明を修正。既存ソース差分なし、新規service1/test2のみ。producer22・独立18のfocused成功。最終全回帰結果はreviewed-test-result.json参照。

## 次の最小ステップ
1. モデルの正確な入力上限とsnapshot/料金条件を、図面を送らない正規metadata経路で確認する。provider契約上の保証に依存すること自体は残る。
2. 実payload snapshotと認可/永続予算/取消の送信境界を結合し、実画像なしの統合検証を行う。
3. そこで確定できる対象・回数・API小計/税込の費用範囲を提示し、実図面送信と課金の明示承認後だけ実試験を行う。費用が合わなければ1ROI等へ縮小し、画質は下げない。

初回統合frozenは1528テスト成功したが、mixed-separator UNC拒否の独立修正と重なりsource一致false。最終保証には用いず、修正後全freezeのreviewed回を別保存する。

最終reviewed統合: **1528 passed**、source SHA一致、exit0。独立18件を含む新規40件。既存Google/Python非推奨warning2件、実モデル呼出なし。
