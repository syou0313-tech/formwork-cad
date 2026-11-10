# 切り戻しとデータ保護

今回の変更は内部モジュールとテストのみ。新経路を既存HTTP/Celery/UIへ切り替えていないため、稼働プロセスの再起動・データ移行を必要としない。

## コード
- baseline.json に作業前のbranch/HEAD/status/既存PythonのSHAを保存した。
- 今回追加した import_stage_* と対応testだけを対象とする。ユーザーの既存未コミット変更を git reset/clean で巻き戻さない。
- 既存 import_harness_service.py の変更を戻す場合は、今回のcontext検証追加部分を個別に確認して差し戻す。ファイル全体の復元は、並行変更が存在しないことを確認してから行う。
- phase3 sessionを旧payload-only validatorで再開してはならない。検証mode/version不一致は新しいsessionでやり直す。

## データ
- テストは専用の使い捨てPostGISのみ。既存DBのschema/dataを変更しないため本番データ復旧処理は今回実施しない。
- 将来の実装で既存ImportSessionへ新checkpointを保存した場合、コード切戻しだけでcheckpointを旧形式へ変換しない。履歴を残し新sessionに分離する。
- 人が修正した候補、承認済み部材、原図をAI結果で巻き戻さない。

## 未実施
実運用のbackup復元演習、データ移行、切替・切戻し通し試験は今回の範囲外。
