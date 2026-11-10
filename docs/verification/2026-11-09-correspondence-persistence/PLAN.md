# 第4段階の残作業: 永続化・失効・旧観測

## 方針
既存ImportSessionのmetadataに図面間対応checkpointを追加し、既存の認可/人修正保護を再利用する。単一source前提のgeneric harnessを無断で広げず、binding後は専用verified経路のみを許す。正式Member/承認済み数量は書き込まない。

## 原本と失効
- 関連Drawing全件を同じorg/projectで確認し、DB SHA/頁と実ファイルSHAを照合する。許可root外・symlink・非regular・読取中変更を拒否。
- SHAはstreaming、ファイル数・byte上限を設ける。作業後にファイルidentity/更新状況も再確認する。
- 変更検知時はcheckpoint INVALIDATEDを保存し、古い結果を有効なpayloadとして返さない。harnessを停止し旧応答/再開を防ぐ。
- dedicated操作/閲覧/再開時の遅延検出。filesystem watcherや改訂イベント監視は今回の保証に含めない。
- generic public経路はsidecarありのsessionを状態にかかわらず拒否し、未検証の古い結果を通さない。ロック待ちrace後の再確認が必要。

## 旧観測とタイル
- 元観測を全保持。欠けた出典/階/改訂/適用範囲/identityを推測生成しない。
- 明示mappingであってもunknown/conflictを勝手にobservedへ昇格させない。
- 同符号・同寸法・近い位置だけで統合しない。正確な同一観測ID+同一raw+同一mapped内容の再送以外は別occurrenceで保持。

## 検証
全て合成ファイル・隔離DB。source変更、TOCTOU、ID/candidate別列変更、generic経路迂回、pause/retry、同時保存、認可変更、ハッシュとmanifest整合、原観測の欠落/曖昧さを独立検査する。
既存phase2/3/4回帰も合わせて実施。既存未コミット変更はbaseline.jsonで保護。実案件/稼働service/外部AI/commit/pushは変更しない。
