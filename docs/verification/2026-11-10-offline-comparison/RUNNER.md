# 非課金の比較実行設計・合成接続演習

## 実行範囲

4方式（旧一括 / prompt-schemaのみ改善 / 段階 / 段階＋独立検査）はすべて `unsupported` / `not_run`。実方式を架空の旧方式に代用しない。比較条件は comparison_manifest.json。モデル精度・実課金・人の確認時間は未測定null、切替不可。

`python3 docs/verification/2026-11-10-offline-comparison/run_offline.py` をWSLリポジトリから実行する。既存imageのみ、pull never/network none/read-only、cap-drop ALL、AIキー空、DB不可到達。ソース・test・当証跡dirだけreadonly mountし、repoの.env/顧客原図/upload dirはmountしない。Dockerソケット非mount。スクリプト自体は結果保存のためホストから実行するが、合成コードは隔離コンテナ内。Pythonモジュール単独利用はネットワークsandboxを提供しない。

## 接続したもの

- prepare→schedule/plan→matchの依存payload/digestを実build_stage_artifactへ渡す。handlerは固定JSONを返す内部mockのみ。外部callable、provider、endpoint、credentialを受けない。facesはdeferred停止。DB永続harnessは実行しない。
- mock呼出直前に固定上限をreserve、固定合成usageをsettleする。固定rateは市場価格ではなくテスト定数。usageはtoken実測ではない。未知usage別演習では予約を保持しretry capで停止。actual_billed_usdと実model_costはnull。ledgerはin-memoryで本番/永続/同時worker予算制御ではない。
- 独立照合は別の明示的literal fixtureでcompare_independent_readingを呼ぶ。一致しても未承認・採用不可・原図再読未検証。幅違い/向き軸混同/古いdigestの回帰を含む。
- 合成stage fixtureのcatalogは候補出力から機械的に構成した自己整合用入力で、独立正解ではない。原図独立再読、AI読取精度、モデル間優劣を証明しない。

## 明示catalogで接続した合成経路と限界

追加の固定B1梁fixtureでは stage出力→明示catalog binding→correspondence→独立観測照合 を連結した。catalogにはstage ID→観測ID/物理entity ID、document SHA/page、floor/revision/scope、断面軸/向き/grid referenceをすべて明示する。4stage artifact digest、全件一対一mapping、type/mark/断面、SHA/pageを照合し、不足/不一致で拒否。stageの全artifactとcatalogを双方保持する。独立側は別の固定literal assertionであり原図読取や真の独立性を認証するものではない。

このbridgeは明示的な合成catalog限定。unknown/conflictは推測で解消せず拒否、observed/not-applicableのみ。位置/長さはstage artifactに保持するが、correspondenceにはその数量幾何として転記しない。全4方式実比較と実図面の通し経路はnot_run。実原図からcatalog/mappingを自動生成する処理、原図独立再読、DB/Celery/API、顔/数量以降のstage自動進行、本番予算は未接続。manifestの4方式metrics=nullを合成成功で上書きしない。

初回連結testはcoverage内旧SHA不一致でfail closedした。fixtureを明示同一SHAへ修正し最終結果はrunner-tests.txtを参照。

## 証跡

runner-tests.txt、synthetic-component-results.json、runner-evidence.jsonに結果を保存。source前後SHA不一致は失敗。既存比較採点器は変更せず、今回のcomponent成功数を4方式比較の点数に加算しない。顧客図面・DB・公開サービス・restart・commit/pushは対象外。

合成bridgeのsourceは同一SHAの固定ページセットに限定した演習である。複数document名があっても異なる実原図・改訂セット間の結合を実証していない。複数doc実図面への一般化は未保証。最終前runは独立review testの同時更新をSHA guardが検知し失敗として記録し、freeze後に再実行した。
