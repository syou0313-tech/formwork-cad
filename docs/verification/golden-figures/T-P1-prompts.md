# 板 T-P1 AI への指示の一覧と、積算士の役への置き換え（2026-11-30 第 199 回）

## (1) 製品が AI に送る指示（コードを読んだだけ・サブエージェントの一覧を grep で照合）

共通の知識 = `backend/src/services/reading/knowledge.py` の `prompt_block()`（版 `reading-knowledge-2`）。共通の指示 5 文・積算の決まり・描き方の知識の番号つきの文・読み落としやすい所 4 件。**判断表（docs/ESTIMATOR_RULES.md）の行は、どの指示にも入っていなかった**。Anthropic は全部の user prompt の末尾に「出力はJSONのみ。図面にない部材や寸法を創作しないでください。」を足す（`anthropic_service.py`）。

| 置き場 | 段 | 役の文（変える前） | 型枠・積算の目的 | 渡す知識 | AI に任せる範囲／禁止 | 指示の版 |
|---|---|---|---|---|---|---|
| `ai_vision_service.py` `classify_page` | 頁の仕分け（図名で決まらない頁だけ） | 日本の建築構造図面のエキスパート | 無し | 無し | 見えている頁だけで判定 | 無し |
| 同 `extract_member_schedule` | 符号表 | 断面リストを読むエキスパート | 無し | 無し | 読めない寸法は null・推測しない | 無し |
| 同 `extract_anchor_layout` | 伏図（1 枚で読む従来の方式） | 型枠積算の専門家 | 部材を「アンカー基準方式」で抽出 | 共通の知識 | 見えない部材を創作しない・寸法線の足し引きをしない・未読の高さを埋めない | 知識の版だけ（部材の読取の記録） |
| 同 `extract_anchor_context`・`extract_anchor_tile` | 伏図のタイル（JWW の大きい図だけ。PDF では呼ばれない） | 型枠積算用の図面を読む専門家 | 通り芯・縮尺だけ／タイルの中の部材 | 共通の知識 | 推測で埋めない | 同上 |
| 同 `read_plan_layout`・`read_plan_labels`・`read_plan_regions` | 伏図（符号の一覧を使う読み） | 伏図を読む構造技術者 | 無し（通り芯と柱・符号の種類と両端・区画の床） | 共通の知識 | 推測で足さない・読めなければ UNK | 同上 |
| `reading/figure_reading.py` `SECTION_SYSTEM`・`DETAIL_SYSTEM`・`ELEVATION_SYSTEM` | 図ごとの読み（断面・詳細図・軸組図） | 建築の構造図を読む専門家 | 腰壁・立上り・パラペット／壁と開口を見落とさず挙げる（型枠の語は無い） | 共通の知識 | **縮尺の計算はしません（こちらで行います）**・当てずっぽうで決めない | `READER_VERSION=1`・知識の版 |
| `reading/work_zone_figure.py` | 工区の図 | 型枠工事の積算士（既に役あり） | 工区を決めるために読む | 共通の知識 | 推測で埋めない・工区は AI に決めさせない | `work-zone-figure-1` |

取込の入口から呼ばれない指示: `import_stage_prompts.py`（比べの道具だけ）・`local_trial_contract.py`（送る口が塞がれている）・`gemini_service.py` の `DEFAULT_SYSTEM_PROMPT`・`analyze_image`・`analyze_with_rag`・`api/admin.py` の `default_prompt`（画面に見せるだけ）。

全体の傾向: 共通の指示の「読めない値は推測や既定の値で埋めず、読めないと答えて」（`knowledge.py` の `INSTRUCTIONS`）は、決定 22（分からない値は仮で進める）と食い違う。T-P1 の (3) で直す。

## (2) この回に変えた所（図ごとの読みの 3 種類だけ）

- 新しい部品 `backend/src/services/reading/estimator_role.py`（版 `estimator-role-1`）: 役と目的「あなたは型枠の積算士です。型枠の数量を拾うために、この図を読みます。」と、図の種類ごとに渡す判断表の番号（全部に ER-GEN-04・ER-DRW-05・ER-DRW-06・ER-DRW-08。断面は壁・腰壁・パラペットの 6 行、詳細図は設備基礎を足した 7 行、軸組図は壁・開口・スリットの 6 行）。渡すのは番号・部位・場面・判断・状態だけで、出典の文は渡さない。
- 判断表の写し `backend/src/services/reading/estimator_rules.json`（公開中のコンテナには docs が見えないため）。作るのは `python3 -I backend/scripts/export_estimator_rules.py`、照合は `--check`（126 行・同じ）。試験 `test_estimator_role.py` も docs の見える所で同じ照合をする。
- 送る文: 図の種類の指示の頭を役の文にし、system の末尾に「積算士の判断」の節（約 1,400〜1,600 字）を共通の知識の前に足した。読んだ結果に `prompt`（版・図の種類・番号・指紋）、要求と頁の記録に `prompt_version` を残す。
- 伏図・符号表・頁の仕分けの指示は**まだ変えていない**（2 案件の数字に直接効くので、図ごとの読みで測ってから入れる）。

## まだの所

- (3) 縮尺の手がかりを候補で返させる・分からない値を仮で返させる・積算に関係しない頁と図を理由つきで返させる。
- (4) 足した分の入力の量と額（字数は上のとおり・トークンと額は未測定）。
- (5) 黄金の図の組を前の指示と新しい指示で同じ図に流して比べる（実際の AI・隔離・額を記録）。**未測定**。
