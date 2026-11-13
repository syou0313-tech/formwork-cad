# 図面の描き方の知識

構造図の描き方（設計事務所・図面ごとの癖）と、ソフトの扱いを 1 か所にまとめた一覧（計画の追記 8・2026-11-12）。今までコードのあちこちにあったもの。

**番号つきの一覧の正本はコード**（`backend/src/services/drawing_conventions.py`）。見張り・質問・貯めた答えは、この番号でつながる。この文書は人が読む写しで、番号と描き方の文がずれると試験（`backend/tests/test_drawing_conventions.py`）が落ちる。新しく分かった描き方は、コードに番号を足してからここに足す。番号は使い回さない。

- **新しく分かった描き方はここに足す**（`AGENTS.md` の入口）。扱いが無いものは「扱い無し」と書き、見張りの計画で見張りか質問を付ける。
- 1 件ごとに: 描き方／見分け方（コードの場所）／既定／人に聞くか／試験／棚の案件／状態。コードの場所は関数・定数の名前で書く（行番号はずれる）。
- 「棚の案件」は答えの棚（`docs/verification/answer-shelf/`・計画の追記 8 の b）で確かめる案件。状態の欄に書く。

## コードに扱いがあるもの

| # | 描き方 | 見分け方（コードの場所） | 既定 | 人に聞くか | 試験 | 状態 |
|---|---|---|---|---|---|---|
| 1 | 頁の役割と階は図名に書かれる（「2 階伏図」「柱リスト」など） | `drawing_text_reading.py` の頁の役割（伏図・断面リスト・柱の符号の図・断面・詳細・表紙や注記・その他の 7 種類）と `title_floors` | 図名で決まらない頁は AI に分けさせる。図名に階が複数あると確かさを下げる | 取込の手順の画面で人が直せる | `test_drawing_text_reading.py` | 扱いあり |
| 2 | 階の高さは注記に「2FL=1FL+5,000」の形で書かれる | `drawing_text_reading.py` の `level_notes`・`floor_elevations`、`calculation_tasks.py`（取込の手順の初期値） | 1FL＝0 からたどる。たどれない階は空のまま | 取込の手順の画面の初期値として見せる | `test_drawing_text_reading.py` | 扱いあり |
| 3 | 伏図の注記に既定が書かれる（「特記なき限りスラブは S15」「壁は W18」・梁の天端） | `drawing_text_reading.py` の `plan_notes` | 同じ決まりが 2 通りに書かれていたら使わない。数でない決まりは使わない | 聞かない | `test_drawing_text_reading.py` | 扱いあり |
| 4 | 括弧つきの梁の符号（【】・<>）は梁の天端が違うことを表す | `drawing_text_reading.py` の `beam_top_for`・`beam_top_is_special`、`label_anchored_extraction_service.py` で当てる | 数で書かれていれば当てる。数でなければ未解決（`level.special`） | 人が天端を入れる | `test_drawing_text_reading.py`・`test_label_anchored_extraction.py` | 扱いあり |
| 5 | 柱の符号は柱芯線図（柱の符号の図）に通り芯の交点ごとに書かれる | `drawing_text_reading.py` の `read_column_key`、`batch_import_service.py` | 食い違い・割り当ての無い符号を知らせる（`W_COLUMN_KEY_PARTIAL`） | 知らせるだけ | `test_drawing_text_reading.py` | 扱いあり |
| 6 | 伏図の柱・壁の描き方が 2 通り（その階の床から上に立つ柱・壁を描く＝above／その階の床を支える 1 つ下の階の柱・壁を描く見下げ図＝below） | `plan_vertical_members.py`（`SETTING_KEY`。その階から始まる柱がどの伏図に描かれているかで見分ける） | 既定は above。決め手があれば候補を `plan_vertical_members_suggested` に残し、`W_PLAN_VERTICALS_SUGGEST` で知らせる（自動で動かさない） | 人が選んで取り込み直す | `test_plan_vertical_members.py`・`test_import_batch_pages.py` | 扱いあり |
| 7 | 鉄骨の符号（S・SC など）は型枠の対象外 | `label_anchored_extraction_service.py` の `candidate_labels` | 数えて知らせる（`W_STEEL_MEMBERS_SKIPPED`） | 知らせるだけ | `test_label_anchored_extraction.py` | 扱いあり |
| 8 | 符号の一覧（断面リスト）があれば、伏図の符号から部材を作れる | `label_anchored_extraction_service.py` の `applicable`・既定の高さ `_DEFAULT_LEVEL` | 既定の高さで作った部材は `level.assumed` の印を付けて知らせる | 読取確認で人が確かめる | `test_label_anchored_extraction.py` | 扱いあり |
| 9 | 床板は梁で囲まれた区画ごとに描かれ、吹抜けは言葉で書かれる | `slab_bays.py` の `find_bays`、吹抜けの言葉 `label_anchored_extraction_service.py` の `_VOID_TEXT` | 区画ごとに床があるかを AI に聞く。**閉じない区画（`open_regions`）は数えずに捨てる**（台帳 1） | 聞かない | `test_slab_bays.py` | 扱いあり（捨てる所は台帳 1・閉じていない） |
| 10 | 符号の一覧にある符号のうち、伏図で部材にならないものがある | `unplaced_labels.py`（読めていない・一覧に無い・鉄骨） | 読取確認の受け皿に出す | 人が足すか、理由を付けて対象外にする | `test_unplaced_labels.py`・`test_reading_review_unplaced_api.py` | 扱いあり（言葉は出ない＝台帳 3） |
| 11 | 階ごとに図面の原点がずれる | `floor_origin_alignment.py`（共通の通り芯 2 本以上・2cm の許し） | 新しい未確認の部材だけ動かす。動かせない時は `W_FLOOR_ORIGIN_UNALIGNED` | 知らせるだけ | `test_floor_origin_alignment.py` | 扱いあり |
| 12 | 型枠の区分（フェローデッキ・断熱兼用・打放）は、範囲図や特記の言葉で示される | `face_classes.py`、特記の言葉の手がかり（API の `face_classes`） | 推奨を出すだけ | 人が採る | `test_face_classes.py`・`test_face_classes_api.py`・`test_face_class_breakdown.py` | 扱いあり |

## 照合で分かったもの（2026-11-12）

| # | 描き方 | どこで分かったか | 今の扱い | 状態 |
|---|---|---|---|---|
| 13 | **1 階の床を支える梁が基礎伏図に描かれる**（1 階伏図では区画が閉じない） | 岐阜薬科大学（1 階の床 約 2,900㎡ が無いまま） | 見張り「床の網羅」（`watches/floor_coverage.py`）が、いちばん下の柱の立つ高さの床が足りず、その下に基礎梁がある時に気づき、質問で「1 階の床を支える梁は基礎伏図に描かれていますか」と聞く（推奨「床板を足す」）。閉じない区画は取込の記録に残す（黙って捨てない）。基礎伏図の梁で区画を閉じて床板を作るのは見張りの後 | 扱いあり（見張りと質問・2026-11-12・答えの棚 `structural-set-2093`） |
| 14 | **地上の壁・階段・パラペット・立上りは意匠図に描かれる**（構造図だけでは無い） | 岐阜薬科大学（約 5,500㎡） | 見張り「図面のそろい」（`watches/drawing_set.py`）が、図名に意匠図（平面詳細図・矩計図・階段詳細図・立面図など）が 1 頁も無い時に質問で聞く（取り込む／無い／別途）。見張り「有るはずの物」（`watches/expected_items.py`）が、階段・屋上のパラペット・立上り・地上の壁が部材に無い時に、建物の外周・階高から量の幅を出して聞く（段 2） | 扱いあり（意匠図を読むのは見張りの後に別に諮る） |
| 15 | **記号 FS の床板は耐圧盤（＝底盤）**（「耐圧版下部は地盤改良」などの注記） | 壁の多い排水処理棟（図面で確かめた・条件 1 の README） | 積算準備の「底盤の可能性がある床板」に、名前の印（FS・耐圧・底盤・基礎スラブ）として出す。人が「底盤」を選ぶ（追記 6） | 扱いあり（答えの棚 `drainage-49-wall-base` で毎回確かめる） |
| 16 | **AI が読んだ位置が 0.5〜2mm ずれる**（重なる・離れる。同じ線上の壁と梁、梁の端と隣の梁・床板） | 岐阜薬科大学（重なり 5 部材・すき間 28 部材） | 0.5mm の重なりも接続として扱う（v15・台帳 5）。2mm 以下のすき間も接続として扱う（v16・台帳 10・`CONTACT_GAP_M`） | 扱いあり（答えの棚 `structural-set-2093` で毎回確かめる。2mm を超え 10mm 以下のすき間で向き合う組は見張り「位置のずれ」が知らせる） |
| 17 | **括弧つきの符号の括弧は符号と別の語に入ることがあり（縦書きの符号の上下・縦に並んだ符号の間の「><」）、梁の天端の注記の基準は FL のほか地盤（SGL・GL）・スラブ（SL）・符号の名指しがある** | 岐阜薬科大学（基礎伏図の 57 か所・2 階伏図の【 】32 か所が既定の高さで入っていた）・公開環境の基準の案件の図面（名指しの形「梁天端は cb150a:2SL-450」） | 括弧の拾い方は取込と見張りで 1 つの部品（`drawing_text_reading.label_brackets`。横書きは左右・縦書きは上下で読む向きを問わない・括弧だけの語を字の集まりとして見る）。天端の注記は `beam_top_notes`・`datum_elevation` で基準つきで読み（「1FL = SGL+150」「SL=FL-25」の関係で解く）、読めない文（水勾配・凡例の深さなど）は残す。見張り「梁の天端」（`watches/beam_tops.py`）が頁ごとに部材を符号の文字の位置で 1 本ずつ突き合わせ、注記と違う梁を「直す」、決まらない梁を「聞く」の質問にする。「直す」は部材の更新の決まった道を通り、取り消せる（`watches/fixes.py`） | 扱いあり（答えの棚 `structural-set-2093` の答え `watch_fixes` と、製品のコードを使わない括弧の数え `bracket_check.py` で毎回確かめる。梁ごとの天端の書き込み（「b70(-100)」「G1(-500)」・床版・梁天端伏図の枠囲みの数）は未対応＝第 2 版の一覧） |
