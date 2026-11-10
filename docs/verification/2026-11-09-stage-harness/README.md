# 第2段階：内部用の永続工程ハーネス

## 到達点
既存のImportSession / ImportCandidateを再利用し、工程の順序・中断再開・再試行・候補保存を管理する内部基盤を実装した。DB schema変更なし。API/Celery/UIへは接続していない。**実AI取込の新方式への切替完了ではない。**

### 工程
prepare → schedule / plan → match → faces → calculate → verify。
部材表と伏図はprepare完了後に並行可能。全前提unitの完了を確認してから後段へ進む。matchは1つの統合unitに限定する。実務上の業務validatorは全工程で登録必須、JSON形式だけが正しくても自動成功にしない。未解決はREVIEW_REQUIREDで停止する。

### 保存・再開・安全条件
- 呼出元が安定したsession UUIDを渡す。同ID/同manifestの開始再送だけ再利用し、別条件の再送を拒否する。別UUIDを任意生成した重複業務まで自動同定するものではない。
- 各unitに入力、入力指紋、結果、結果指紋、試行回数、実行token、generation、leaseを保存。会話/プロセスが失われてもretry_unitが保存入力から再開する。
- project→source/actor→sessionの行ロックで短いDB操作だけを原子的に行う。handler/AI処理はロック外。並列stageの正当な完了はglobal version更新だけで拒否しない。
- 停止/再開はgenerationを更新して古い実行結果を拒否。lease失効は明示recover後だけ再試行。同じ完了payload再送は二重保存しない。別payloadへの差替は拒否。未解決checkpointの再送も冪等。
- 原図所属・SHA・頁数、案件承認、actor所属/権限を各実行時に再検査。原図削除/変更・期限切れ後でも、認可済みinspect/pause/cancelは利用できる。
- manifest自己hash・主要IDとsession列・unit識別・現在実行版・依存結果指紋・完了時入力指紋を検査。完成checkpointは書換えず、入力や版変更は新sessionを要求する。
- match完了と候補保存を同transactionにする。部分的な候補保存はrollback。新AI候補は必ずrequires_review=True、reviewed_byなし。モデルの確認/ロック属性は拒否する。
- 人が候補を修正/確認した後は、古いAI値を下流へ渡さず新sessionでの再照合を要求する。候補の内容/件数/ordinal/version/確認状態を検査する。正式Memberは一切書かない。全工程成功後もREVIEW_READYであり、READY/APPLIED/数量確定ではない。

### 容量
既定input 256KiB、output 512KiB、JSON node 10,000、深さ16、各unit最大3試行、lease300秒。sessionは100unit/累計100試行、checkpoint全体2MiB、24時間。Limitsの上限自体も有限。NaN/inf/巨大整数/循環/非文字key等は拒否する。切捨て成功や未解決の0化は行わない。pause/resumeで予算をリセットしない。

## 検証
- 純粋契約118件（担当・独立とも成功）。型/深さ/容量/指紋/工程DAG/厳密artifactを検査。
- 初回統合は合成fixtureのProject未flushによりservice29件がsetup失敗。製品処理には入っていない。fixtureの登録順序を修正して再実行。初回ログは保持。
- 主担当の修正後統合153件成功。その後に保存入力再開/工程名破損/保存入力破損の3回帰を追加。
- **最終独立156 passed / 終了0 / 21.59秒 / source前後一致**。純粋118＋service33＋既存schema5。`independent-test-result.json` / `independent-test-output.txt`。各runの数は重複を加算しない。
- 専用ランダム内部network、専用使い捨てPostGIS、hostportなし、source read-only、AIキー空。実案件DB・既存サービス不使用。試験後にこの合成DB/networkのみ破棄。
- 同時claim、並列完了順反転、lease旧token、停止後遅延、同一/異payload再送、候補部分保存rollback、実プロセス再構成、他組織、原図変更/削除/同時更新、案件承認、人修正後下流停止、容量/試行上限、破損cache/manifest/unit/materialを検査。
- 独立指摘（原図ロック、cache整合、古いsession停止、人修正下流、manifest/実行版/unit整合）は修正確認済み。追加重大ブロッカーなし。
- 新規4PythonのAST・全git diff --check成功。第1段階までの既存コードは開始時hashを保持。schema/migrationは変更していない。

## 明確な未実装・制約
1. **実務handler/validatorと工程別プロンプトは次段階**。テストは合成handler/validatorであり、図面理解の正しさを証明しない。実装済み基盤へ登録・接続する作業が残る。
2. **容量超過は安全停止であり自動分割完遂ではない**。現在は全前提unitのpayloadを次入力へ渡すため、合計がinput上限を超えれば停止する。参照ベースの小分け・集約、依存射影、実モデルのtoken予算は次に設計/検証する。JSON byte上限をtoken/料金上限と同一視しない。
3. **停止は保存結果のfencing**。実API/Celeryの実行中断や外部AI料金のexactly-onceは未実装。handlerが開始済みなら戻るまで実行が続く可能性がある。失効後の旧結果は採用しない。
4. **実行版は信頼された登録側の宣言**。現在版と保存版は比較するがcallbackソースを自動hashするものではない。登録者が実コード/プロンプトと版を正しく対応付ける必要がある。
5. **原図版検査は登録DBのSHA/頁数**。DBのSHAを変えないファイル直接置換までこのservice単体で検知するものではない。実読取adapterで実体hash照合が必要。
6. **人確認の実UI/根拠登録と正式Member採用は未接続**。REVIEW_REQUIREDの根拠を実務画面で解消する操作、確認後の再照合、正式採用の冪等性は後続段階。現在の候補を自動で契約数量にしない。
7. **全体CI/型/ビルド・HTTP→Celery・実AI精度/費用・実案件は未検証**。公開反映や稼働再起動をしていない。commit/pushなし。

次は第3段階の工程別プロンプト/実務validatorを小さい合成fixtureで結び、容量を超える実例を先に計測する。公開前に既存保護とHTTP→Celery→候補→確認→正式採用の通し受入を別途行う。

## 再現
`python3 docs/verification/2026-11-09-stage-harness/run_isolated.py <英数字label>`。既存Docker imageのみ使用し、毎回専用テスト資源を作る。実案件のコンテナ名/DB名を引数に取らない。
切り戻しは未接続の新規2service/2testの今回差分だけを対象とし、以後の他変更がないかhash照合する。DB migrationなし。実行時に作った業務sessionの復旧/削除は今回行っていない。
