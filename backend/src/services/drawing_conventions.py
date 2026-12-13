"""図面の描き方の知識（番号つきの一覧・計画の追記 8 の c と変更 3・2026-11-12）。

設計事務所・図面ごとの描き方の癖と、ソフトの扱いを番号で持つ。見張り・質問・貯めた答えは、この番号でつながる
（同じ描き方を同じ番号で呼ぶ）。

- `docs/DRAWING_CONVENTIONS.md` はこの一覧の写し（人が読む表）。番号と描き方の文がずれると試験
  （tests/test_drawing_conventions.py）が落ちる。
- 新しく分かった描き方は、ここに番号を足してから文書に足す。番号は使い回さない（扱いを消しても欠番にする）。
- `handled` は、ソフトに扱いがあるか。扱いが無いもの（False）は、見張りの計画で見張りか質問を付ける。
- `code` は見分ける所（`モジュール.名前`、クラスの中は `モジュール.クラス.名前`、部品の中のモジュールは
  `部品.モジュール.名前`。src.services の下）。試験で、名前が実在することを確かめる。
- 顧客名・案件名・建物名は書かない（`found_in` は案件の種類だけ）。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DrawingConvention:
    number: int
    title: str
    handled: bool
    code: tuple[str, ...]
    tests: tuple[str, ...]
    found_in: str | None = None


CONVENTIONS: tuple[DrawingConvention, ...] = (
    DrawingConvention(1, "頁の役割と階は図名に書かれる（「2 階伏図」「柱リスト」など）", True,
                      ("drawing_text_reading.title_floors",), ("test_drawing_text_reading.py",)),
    DrawingConvention(2, "階の高さは注記に「2FL=1FL+5,000」の形で書かれる", True,
                      ("drawing_text_reading.level_notes", "drawing_text_reading.floor_elevations"),
                      ("test_drawing_text_reading.py",)),
    DrawingConvention(3, "伏図の注記に既定が書かれる（「特記なき限りスラブは S15」「壁は W18」・梁の天端。基礎伏図は「耐圧スラブは FS65 とする」「基礎スラブは〜」と書かれる。1 枚に本体と別の小さな基礎伏図が載り、注記が 2 通りあることがある）", True,
                      ("drawing_text_reading.plan_notes",), ("test_drawing_text_reading.py",)),
    DrawingConvention(4, "括弧つきの梁の符号（【】・<>）は梁の天端が違うことを表す", True,
                      ("drawing_text_reading.beam_top_for", "drawing_text_reading.beam_top_is_special"),
                      ("test_drawing_text_reading.py", "test_label_anchored_extraction.py")),
    DrawingConvention(5, "柱の符号は柱芯線図（柱の符号の図）に通り芯の交点ごとに書かれる", True,
                      ("drawing_text_reading.read_column_key",), ("test_drawing_text_reading.py",)),
    DrawingConvention(6, "伏図の柱・壁の描き方が 2 通り（その階の床から上に立つ柱・壁を描く＝above／"
                         "その階の床を支える 1 つ下の階の柱・壁を描く見下げ図＝below）", True,
                      ("plan_vertical_members.SETTING_KEY",),
                      ("test_plan_vertical_members.py", "test_import_batch_pages.py")),
    DrawingConvention(7, "鉄骨の符号（S・SC など）は型枠の対象外", True,
                      ("label_anchored_extraction_service.LabelAnchoredExtractionService.candidate_labels",), ("test_label_anchored_extraction.py",)),
    DrawingConvention(8, "符号の一覧（断面リスト）があれば、伏図の符号から部材を作れる", True,
                      ("label_anchored_extraction_service.LabelAnchoredExtractionService.applicable",
                       "label_anchored_extraction_service._DEFAULT_LEVEL"),
                      ("test_label_anchored_extraction.py",)),
    DrawingConvention(9, "床板は梁で囲まれた区画ごとに描かれ、吹抜けは言葉で書かれる", True,
                      ("slab_bays.find_bays", "label_anchored_extraction_service._VOID_TEXT"), ("test_slab_bays.py",)),
    DrawingConvention(10, "符号の一覧にある符号のうち、伏図で部材にならないものがある", True,
                      ("unplaced_labels",), ("test_unplaced_labels.py", "test_reading_review_unplaced_api.py")),
    DrawingConvention(11, "階ごとに図面の原点がずれる", True,
                      ("floor_origin_alignment",), ("test_floor_origin_alignment.py",)),
    DrawingConvention(12, "型枠の区分（フェローデッキ・断熱兼用・打放）は、範囲図や特記の言葉で示される", True,
                      ("face_classes",), ("test_face_classes.py", "test_face_classes_api.py", "test_face_class_breakdown.py")),
    DrawingConvention(13, "1 階の床を支える梁が基礎伏図に描かれる（1 階伏図では区画が閉じない）", True,
                      ("watches.floor_coverage.floor_coverage", "watches.floor_coverage.FOUNDATION_BEAM_DEPTH_M",
                       "watches.floor_fill.floor_fill", "watches.floor_fill._segments", "watches.floor_fill._subtract"),
                      ("test_watch_floor_coverage.py", "test_watch_floor_fill.py", "test_watch_fixes_api.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(14, "地上の壁・階段・パラペット・立上りは意匠図に描かれる（構造図だけでは無い）", True,
                      ("watches.drawing_set.ARCHITECTURAL_TITLE", "watches.expected_items.expected_items"),
                      ("test_watch_drawing_set.py", "test_watch_expected_items.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(15, "記号 FS の床板は耐圧盤（＝底盤）（「耐圧版下部は地盤改良」などの注記）", True,
                      ("calculation_constants.BASE_SLAB_POLICY",), ("test_base_slab_order.py",),
                      found_in="壁の多い排水処理棟の照合"),
    DrawingConvention(16, "AI が読んだ位置が 0.5〜2mm ずれる（重なる・離れる。同じ線上の壁と梁、梁の端と隣の梁・床板）", True,
                      ("calculation_constants.CONTACT_PROBE_M", "calculation_constants.CONTACT_GAP_M",
                       "watches.position_drift.position_drift"),
                      ("test_contact_probe.py", "test_reading_gap_tolerance.py", "test_watch_stage3.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(17, "括弧つきの符号の括弧は符号と別の語に入ることがあり（縦書きの符号の上下・縦に並んだ符号の間の「><」）、梁の天端の注記の基準は FL のほか地盤（SGL・GL）・スラブ（SL）・符号の名指しがある", True,
                      ("drawing_text_reading.label_brackets", "drawing_text_reading.beam_top_notes",
                       "drawing_text_reading.datum_elevation", "watches.beam_tops.beam_tops", "watches.fixes.fixed_review"),
                      ("test_beam_top_notes.py", "test_watch_beam_tops.py", "test_watch_fixes_api.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(18, "床板の天端は区画の網掛けの凡例で描かれ（「スラブ天端は、下記による」の白・破線の斜線・実線の斜線）、文字の層だけでは読めない。梁の天端だけを注記で下げると、床板が元の高さで浮く", True,
                      ("watches.slab_tops.slab_tops", "watches.slab_tops.after_moves", "watches.beam_tops.beam_tops",
                       "slab_legend.legend_rows", "slab_legend.read_page_hatch", "watches.slab_legend.slab_legend",
                       "watches.slab_legend.region_pattern"),
                      ("test_watch_slab_tops.py", "test_watch_fixes_api.py", "test_slab_legend_reading.py",
                       "test_watch_slab_legend.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(19, "床板の天端は凡例のほかに、注記の欄の定め（「( )内の値は、1FLからのスラブ天端を示す」）と引出線の注記"
                          "（「(スラブ天端 2FL-1780)」・「水上／水下スラブ天端」）でも書かれる。括弧の値は文字の層に無いことがあり、"
                          "同じ紙に載る小さな別の伏図（床版・梁天端伏図・庇図）の定めは本体の伏図に当たらない", True,
                      ("slab_legend.slab_top_notes", "watches.slab_legend._in_block", "watches.slab_legend.NOTE_NEAREST"),
                      ("test_slab_legend_reading.py", "test_watch_slab_legend.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(20, "基礎梁と 1 階の床板の間（基礎梁の天端 1FL-400 と床板の下端 1FL-160 の 0.24m）は、軸組図の凡例の☒（増打ち）の帯で"
                          "描かれ、伏図の注記（基礎梁天端は SGL-250）だけでは床板と離れて見える", True,
                      ("watches.floor_fill._relation_suspicion", "watches.floor_fill.upstand_evidence",
                       "watches.drawing_words.UPSTAND_WORDS"),
                      ("test_watch_floor_fill.py", "test_watch_fixes_api.py"), found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(21, "小梁の天端は床板の下端で書かれる（「小梁天端 = スラブ下端とする」）", True,
                      ("watches.beam_tops._slab_level", "drawing_text_reading.beam_top_notes"),
                      ("test_watch_beam_tops.py",), found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(22, "1 枚の頁に 2 つの伏図が描かれる（図名「R階伏図・PHR階伏図」・頁の中の小さな図の題「PHR階伏図」）。2 つ目の階の床の高さは基準の階からの差で書かれる（「スラブ天端レベルは、RFL+4,000」）", True,
                      ("drawing_text_reading.plan_titles_in_page", "drawing_text_reading.level_offset_notes",
                       "watches.drawing_set.drawing_floors", "watches.import_discards.skipped_floors_of_page"),
                      ("test_watch_drawing_set.py", "test_drawing_text_reading.py", "test_watch_import_discards.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(23, "片持ちの梁・床板は 1 本ずつ符号を書かず、1 か所の注記で示す（「片持梁:cb50A」「スラブ:CS15」と破線の対）", True,
                      ("drawing_text_reading.page_symbols", "watches.import_discards.page_symbol_candidates"),
                      ("test_watch_import_discards.py", "test_drawing_text_reading.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(24, "1 階の柱は伏図で階の床から立つ形に読まれ、基礎梁が柱の芯でなく縁に沿って通る（柱の平面の一部しか基礎梁が覆わない）", True,
                      ("lowest_column.decide_columns", "watches.lowest_columns.lowest_column_suspicions"),
                      ("test_lowest_column.py", "test_lowest_column_geometry.py", "test_watch_lowest_columns.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(25, "伏図の壁は、切り口を塗り（全高の壁）、切り口より下の見え掛かりを白抜きの 2 本線（腰壁）で描く。垂壁は伏図に帯が無く書き込み（「垂壁W18」）だけの階がある。描き方は図面ごとに違うので、表し方から種類と高さを決めない", True,
                      ("wall_bands.wall_bands_from_lines", "watches.drawing_words.read_wall_bands"),
                      ("test_wall_bands.py",),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(26, "図枠の縮尺は用紙つきで並べて書かれる（「A1：1/200」「A3：1/400」・「A1=1:50」）。頁の用紙の物が、その頁の縮尺。用紙の名前の無い「1/50」は、元の大きな用紙の縮尺のことがある（A4 に縮めた図）", True,
                      ("wall_bands.choose_scale", "wall_bands.title_scales", "wall_bands.SCALE_TEXT"),
                      ("test_wall_bands.py",),
                      found_in="実務の構造図一式（4 階建て）・公開環境の基準の案件・基礎と土間の図面・壁の多い構造図の照合"),
    DrawingConvention(27, "文字が線で描かれ、文字の層が無い図面がある（フォント 0）", True,
                      ("page_frames.page_frames",),
                      ("test_page_frames.py", "test_wall_bands.py"),
                      found_in="壁の多い構造図（部材を手で入れた案件）の照合"),
    DrawingConvention(28, "壁の線の太さが壁ごとに違う図面がある（W20A・W40 は 0.6pt・W15A は 0.36pt）。岐阜は 2 番目に太い群（0.36pt）が見え掛かり・仕上げの線", True,
                      ("wall_bands.structural_weight", "wall_bands.wall_bands_from_lines"),
                      ("test_wall_bands.py",),
                      found_in="壁の多い構造図・実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(29, "鉄骨の図では、鉄骨の部材の 2 本線が図の中で一番太い線になり、壁の厚さの幅に入る（大庇の片持梁 H-150）。鉄骨の符号は線の脇に接さずに書かれることがある", True,
                      ("wall_bands._labels_near", "wall_bands.wall_bands_from_lines"),
                      ("test_wall_bands.py",),
                      found_in="公開環境の基準の案件（鉄骨の大庇）の照合"),
    DrawingConvention(30, "図を回して描く伏図がある（X の記号が縦一列・Y の記号が横一列）。通り芯の記号は図の両端・図の外に書かれ、図の中には部材の符号（FG3・FG4）が同じ並びで書かれる。数字だけ・英字・いろはの記号もある", True,
                      ("wall_bands._grid_label_lines", "wall_bands.page_grid"),
                      ("test_wall_bands.py",),
                      found_in="基礎と土間の図面（図を回した土間伏図）の照合"),
    DrawingConvention(31, "根伐図・地盤改良伏図・梁スリーブ伏図・別の建物の構造図も図名に「伏図」が付く。根伐図の頁は、文字の図名が取れず頁の中に「1階床伏図」の題だけが見えることがある", True,
                      ("watches.drawing_words.wall_band_pages",),
                      ("test_wall_bands.py",),
                      found_in="実務の構造図一式（4 階建て）・壁の多い構造図の照合"),
    DrawingConvention(32, "外周の腰壁は、注記で柱芯から腰壁面までの距離（「腰壁面は、柱芯より 730」）と「外周部の柱梁は、腰壁面まで増打ち」が書かれ、伏図の柱・梁は増打ちの前の大きさで描かれる（壁の帯が柱の箱から厚さの向きに 15〜25mm 外に出る）", True,
                      ("wall_bands.wall_face_offset", "wall_answer_build.thicken_to_wall_face"),
                      ("test_wall_bands.py", "test_wall_answer_build.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(33, "両端が柱の通りに付く大梁・基礎梁の芯は通り芯の上に描かれる（外す時は寄りの寸法を書く）。AI の読んだ梁の線が通り芯から吸着の幅（図の長い辺の 0.3%）より離れると、芯が通り芯から外れたまま取り込まれる", True,
                      ("watches.off_grid_beams.off_grid_beams", "watches.beam_framing.beam_framing"),
                      ("test_watch_off_grid_beams.py", "test_watch_beam_framing.py"),
                      found_in="実務の構造図一式（4 階建て）の照合"),
    DrawingConvention(34, "梁の符号は梁の線のすぐ脇に書かれる（一番外の通りでは建物の外側）。基礎小梁は基礎梁と同じ一覧に入り（符号は小文字の b で書き分ける「Fb235」）、通り芯の間を区画の真ん中か寸法の列の線の上で走る", True,
                      ("label_anchored_extraction_service.LabelAnchoredExtractionService._snap_by_label",
                       "label_anchored_extraction_service.LABEL_GRID_REACH"),
                      ("test_label_anchored_extraction.py",),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    DrawingConvention(35, "基礎小梁は符号の一覧で基礎梁と同じ表（見出しは「基礎梁リスト」）に載り、梁の字を小文字の b で書き分ける（基礎梁 FB1・基礎小梁 Fb235）。一覧の符号は大文字に寄せて保存されるので、見分けられるのは部材の名前に残る原文の字だけ", True,
                      ("watches.off_grid_beams.is_small_beam_symbol",),
                      ("test_watch_off_grid_beams.py",),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    DrawingConvention(36, "軸組図の高さの寸法は FL の線から連なりで書かれる（腰壁「650」・窓「2,840」）。壁の下の部材の天端（梁の天端 FL−10・基礎梁の天端 FL−400）からではない。床の天端が下がる所は、下がった天端から書くことがある", True,
                      ("wall_answer_build.build_wall_from_answer", "wall_answer_build.KOSHI_FROM"),
                      ("test_wall_answer_build.py",),
                      found_in="実務の構造図一式（4 階建て）の軸組図"),
    DrawingConvention(37, "軸組図の RC 壁は凡例「[見本] 印は、RC壁を示す」の網掛けで描かれ、増打ちは交差する網掛け（×）で描き分ける。見本は小さな四角に描かれ、図の中の網掛けと角度が数度違う（見本 41°・図の中 45°）。階の線は FL の名前の下の一点鎖線、図枠の縮尺は「A3：1/200,400」のように併記することがある", True,
                      ("elevation_walls.legend_patterns", "elevation_walls.wall_pattern", "elevation_walls.pattern_lines",
                       "elevation_walls.floor_lines", "elevation_walls.paper_scales", "elevation_walls.elevation_walls_from_lines"),
                      ("test_elevation_walls.py",),
                      found_in="実務の構造図一式（4 階建て）の軸組図"),
    DrawingConvention(38, "軸組図の階段の脇には、網掛けと同じ向きの斜めの線が 1 本ずつ段のように並ぶ所がある（階段の斜めの線と見られる・絵では未確認）。網掛けの組に混ざると腰壁・垂壁の高さが大きく出る", True,
                      ("elevation_walls.wall_answer_drafts",),
                      ("test_elevation_wall_drafts.py",),
                      found_in="実務の構造図一式（4 階建て）の軸組図"),
    DrawingConvention(39, "天端がほかと違う梁を、符号の後ろの丸括弧の数で書く（「B1(-100)」「b80(−50)」を 1 語で）。数の基準は注記に書かれる（「( )内の値は、2FLからの梁天端を示す。」・「(」と「)内の値は…」が離れた別の語）。鉄骨の小さな図にも同じ形の注記がある（「…からの鉄骨梁天端を示す」）", True,
                      ("drawing_text_reading.split_top_value", "drawing_text_reading.beam_top_for",
                       "drawing_text_reading.beam_top_is_special", "drawing_text_reading.beam_top_notes",
                       "drawing_text_reading.page_symbols", "unplaced_labels.bare_symbol",
                       "reading_checks._missing_symbols", "watches.beam_tops._value_rule"),
                      ("test_drawing_text_reading.py", "test_label_anchored_extraction.py", "test_watch_beam_tops.py",
                       "test_unplaced_labels.py", "test_reading_checks.py"),
                      found_in="実務の構造図一式（4 階建て）の 2〜R 階の伏図"),
    # 40（2026-11-21 第 53 回に文書へ足し、正本への写しが漏れていた＝2026-11-22 C4 の全体試験で見つけた）。区分の答え方と
    # 設備基礎の寸法を聞く場所は C5 で付ける。それまで扱い無し（見分ける所・試験は空）
    DrawingConvention(40, "構造図一式には、型枠の区分（打放・化粧打放）の範囲と設備基礎の大きさが描かれない。特記仕様に「打放し仕上げの種別及び仕上がりの平たんさの種別は、意匠図による」（6.2.5）と書かれ、設備基礎は伏図に位置の印（「印は、設備基礎を示す」）だけがあり、配筋要領図に「B, L, H 寸法は意匠図による」と書かれる。パラペットの天端は伏図でなく軸組図に書かれる（「パラペット天端レベルは、軸組図による」）", False, (), (),
                      found_in="実務の構造図一式（4 階建て）の特記・伏図の凡例・設備基礎配筋要領図"),
    DrawingConvention(41, "デッキ（フラットデッキ・フェローデッキ）の種類の範囲は構造図に描かれず、元請の範囲図（伏図に色を塗った別紙）で渡される。同じ階の中でも分かれ、岐阜では床の天端が下がる区間（伏図の注記「XA13〜XA12間 XA2〜XA1間 床・片持ち梁上端レベル」FL-600〜-820）がフラットデッキ、ほかの階の床がフェローデッキ、屋上がフラットデッキだった。片持ちの床（CS）とその外の網掛けの所は色が無い（在来）", False, (), (),
                      found_in="実務の構造図一式（4 階建て）に添えられた元請のデッキの範囲図"),
    DrawingConvention(42, "伏図の吹抜は、範囲に対角線の×を引き「吹抜」の文字を中に書く。吹抜の縁の垂壁は「FL-1500まで垂壁W18」のように伏図の注記で示し、上の階の伏図にも同じ吹抜が描かれる。吹抜の縁は名前の無い線（通り芯から寸法で離れた線）のことがある", True,
                      ("watches.void_slabs.void_slabs", "watches.floor_fill.floor_cue_points"),
                      ("test_watch_void_slabs.py",),
                      found_in="実務の構造図一式（4 階建て）の 3・4 階伏図"),
    # 43（2026-11-22 第 68 回・意匠図の段 A の 1 まとまり目）。RC と乾式を見分ける扱いはまだ無い（段 A の次のまとまり）
    DrawingConvention(43, "意匠の平面図は、RC の壁と乾式の壁（LGS・ECP・ALC）を同じ 2 本線で描く。一般の平面図（1/400）には種類の印が無い。平面詳細図（1/200）では乾式の壁の脇に壁種別記号（L5a・L7b など・凡例「L※ LGS壁」）を書き、RC の壁は記号が無いか「RC壁+塗装」のような注記で示す。凡例の RC 壁の斜線は、図の中の壁にはほとんど描かれない", False, (), (),
                      found_in="実務の意匠図（4 階建て）の 1〜4 階平面図と平面詳細図"),
    # 44（2026-11-22 第 69 回・意匠図の段 A の 2 まとまり目）
    DrawingConvention(44, "意匠の平面詳細図（1/200）は、通り芯の間ごとに部屋の寸法の文字が 50〜160 並び、寸法の文字だけの多数決では縮尺が決まらない（同じ数の間で成り立つ比がいくつもできる）。乾式の壁の壁種別記号（L1・L4a・L6a）は図の両端に繰り返され、通り芯の記号と同じ形の並びになる。通り芯の記号に誤記がある（XA12 の位置に XA16・XA10 の位置に XA70）。図枠は用紙の名前と縮尺を離して 2 段に書く（「A1：」「A3：」の右に「1/100」「1/200」）", True,
                      ("wall_bands.title_dimension_support", "wall_bands.choose_scale", "wall_bands._xy_pair",
                       "wall_bands._drop_one_misnumbered", "wall_bands._pair_paper_scales"),
                      ("test_wall_bands.py",),
                      found_in="実務の意匠図（4 階建て）の 1〜4 階平面詳細図"),
    # 45（2026-11-22 第 70 回・意匠図の段 A の 3 まとまり目）。製品の扱いは無い（答えの棚の重ねる道具が位置の許しを広げるだけ）
    DrawingConvention(45, "意匠の平面図は床から 1m 前後の高さで切って描くので、窓の下の腰壁（床から 650〜1,150）は壁の 2 本線でなく窓（サッシ）の線として描かれ、壁の帯にならない。外壁の線は柱の外面に合わせて描かれ、通り芯から 0.5m 前後外にある（構造の軸組図から読んだ壁は通り芯の上に置く）", False, (), (),
                      found_in="実務の意匠図（4 階建て）の 1 階平面詳細図"),
    # 46（2026-11-22 第 71 回・意匠図の段 A の 4 まとまり目）。製品の扱いは無い（答えの棚の仕分けの道具が読むだけ）
    DrawingConvention(46, "意匠の平面詳細図の壁種別記号（L5a など）は壁の一部の区間にだけ付き、戸で切れた同じ壁の続き（戸の幅 1〜2m 先）には付かない。記号は「垂れ壁L5a」のように語の後ろに付くことがある。屋上の設備基礎は 2 本線の梯子形で描かれ、脇に「設備基礎」と次の行の仕様「600x600xH600」（幅×奥行×高さ）を基礎から 1〜3m 離して書く。配管の立上りの囲いは「配管」「立上り」の 2 行で書く", False, (), (),
                      found_in="実務の意匠図（4 階建て）の 1〜4 階・R 階平面詳細図"),
    # 47（2026-11-22 第 72 回・C5 の設備基礎の寸法を聞く場所）。注記の寸法を読み、設備基礎の質問の推奨の答えに添える
    DrawingConvention(47, "設備基礎の寸法は意匠の平面詳細図の注記に、「設備基礎」の語の下の行へ「600x600xH600」（幅×奥行×高さ mm）か「H200」（高さだけ）の形で書く。1 つの注記が並んだ基礎（梯子形の列）を指すことがあり、注記の数は基礎の数ではない。1 階を分けた平面詳細図（(1)〜(3)）は頁の範囲が重なり、同じ注記が 2〜3 頁に出る", True,
                      ("watches.drawing_words.equipment_notes", "watches.drawing_words.equipment_suggestions",
                       "watches.expected_items.expected_items"),
                      ("test_watch_equipment_notes.py", "test_watch_expected_items.py"),
                      found_in="実務の意匠図（4 階建て）の 1〜4 階・R 階平面詳細図"),
    # 48（2026-11-22 第 75 回・C5 の設備基礎を岐阜で人の答えとして数えた時）。製品の扱いは無い（注記の読みは「設備基礎」の語だけ）
    DrawingConvention(48, "屋上の基礎は「設備基礎」の語のほかに、「避雷針基礎 600x600xh600」（高さが小文字の h）・「基礎 600x600xH1565」（点検歩廊の柱の下。語は「基礎」だけ）・「階段基礎 1200x450」（高さなし）と別の語で書かれる。R 階を分けた平面詳細図（(1)(2)）も頁の範囲が重なり（2 枚目の上の約 3 割が 1 枚目の下と同じ）、同じ基礎の群と注記が 2 頁に出る", False, (), (),
                      found_in="実務の意匠図（4 階建て）の R 階平面詳細図"),
    # 49（2026-11-23・決定 16・反省の台帳 42）。断面の図の題を図面の文字の記録に残し、見張りが「壁が 0 枚」を聞く。
    # 断面の図そのもの（壁の高さ・厚さ）はまだ読まない（人が答えて壁を足す）。第 96 回に「照合用の案件の断面 A〜C に腰壁は
    # 描かれていない」としたのは誤りで、第 113 回に線の座標で正した（A・B は土間の上 300・C は梁の上面から 450・厚さ 120。台帳 52）
    DrawingConvention(49, "小さな建物は、基礎伏図の頁の余白に断面の図（「A-A断面」〜「C-C断面」・縦書きでは「A断面」）を描く。基礎梁の上の腰壁は、断面の図に「土間の上に立つ細い四角」（厚さの寸法なし・高さは「300」のように 1FL からの寸法が一部の断面にだけ）で描かれ、伏図には線も符号も無い。内部の立上りは、切った所に無ければ描かれない。渡されない別の図面にだけあることもある。壁の符号・壁リスト・断面リストが無く、伏図に図名の文字が無いこともある", True,
                      ("watches.drawing_words.section_views", "watches.plan_sections.plan_sections",
                       "watches.plan_sections.section_reconciliation"),
                      ("test_watch_plan_sections.py", "test_section_view_headings.py", "test_watch_section_reconciliation.py"),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 50（2026-11-23 第 96 回・決定 16・反省の台帳 43）。せいの和を後ろの数で読んだ梁を、見張りが量つきで聞く（読みは直さない）
    DrawingConvention(50, "基礎梁の符号の脇に、せいを 2 つの数の和で書くことがある（「FG12 -50(-200) 150+600」。天端 −50、括弧の高さ −200 は断面の図で梁と基礎柱を横切る線の高さ〈意味は書かれていない〉、上の 150 は天端から括弧の高さまで、後ろの 600 はその下。せいは 750）。天端が −80 の符号も同じ「150+600」と書き、断面の図では下端が同じ（せい 720）", True,
                      ("watches.beam_depth_sums.beam_depth_sums",),
                      ("test_watch_beam_depth_sums.py",),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 51（2026-11-24 第 101 回に見つけ、第 102 回に扱いを付けた・反省の台帳 46）。高さ 0 の柱が基礎梁と独立基礎の間にあれば、
    # 見張りが基礎柱として数えるかを量つきで聞き、「直す」で柱を基礎柱の区間にする
    DrawingConvention(51, "鉄骨造の基礎伏図は、柱の位置に鉄骨の柱の記号（H 形の絵と「C1」）と、その下の基礎柱の台（「FP1」・寸法は「555+195＝750」のように通り芯から片寄る）を重ねて描く。台の大きさは柱の符号ごとに違う（FP1 750×750・FP1A 510×590・FP11 660×660・梁の途中の FP12 520×450）。台の高さは伏図に書かれず、基準の基礎柱（独立基礎上面から基礎梁上面）として数える", True,
                      ("watches.column_stubs.column_stubs",),
                      ("test_watch_column_stubs.py",),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 52（2026-11-24 第 101 回に見つけ、第 103 回に扱いを付けた・反省の台帳 45）。伏図の寸法線の 2 つの数の組を読み、読んだ
    # 縦横と違う独立基礎を見張りが量つきで聞き、「直す」で幅と奥行を寸法線の値にする
    DrawingConvention(52, "独立基礎の寸法は、絵の脇の寸法線で縦横を別に書く（「800＝580+220」と「1,600＝800+800」または「620+980」）。符号の脇の注記は「F2 -900 450」（下端と厚さ）だけで、縦横は注記に無い。縦長・横長は基礎ごとに向きが違う（同じ F2 でも 1,600 が縦の物と横の物がある）", True,
                      ("watches.footing_dims.dimension_pairs", "watches.footing_dims.footing_dims"),
                      ("test_watch_footing_dims.py",),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 53（2026-11-24 第 113 回・反省の台帳 52）。土間の高さを伏図だけから決めると、基礎梁の側面に接する読みになり側面を引きすぎる
    DrawingConvention(53, "土間の下端が基礎梁の天端と同じ高さの描き方がある（「1FL＝GL+100・土間 180・基礎梁 -80」＝土間は 1FL から下へ 180 で、下端 GL−80 が梁の天端）。土間は梁の上に載り、梁の側面に接しない。伏図には土間の厚さと高さが無く、断面の図の「土間」の脇の寸法（180・150）と「1FL・GL」の差にだけある", True,
                      ("watches.ground_slab_contacts.ground_slab_contacts",),
                      ("test_watch_ground_slab_contacts.py",),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 54（2026-11-24 第 120 回・読取のハーネスの段 0・反省の台帳 55）。扱い無し（取込は頁をそのままの向きで AI に渡す）。
    # 横倒しのまま通り芯を読ませると、線の位置は合うが名前は 23 回とも 1 つも合わない（並び順から作るか、1 本も答えない）
    DrawingConvention(54, "1 枚の頁の中で、図面が 90 度回して置かれることがある（頁は縦長・頁の回転の印は 0・通り芯の名前も寸法の文字も横倒し。縦長の A4 に横長の伏図を縮めて入れた PDF）。絵を読む時は、文字の向きがそろう向きへ頁を回してから読む。通り芯の名前は絵から読まず、文字の層の文字と位置から取る", False, (), (),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）"),
    # 55（2026-11-28 第 141 回・優先表 順 0 の ⑥・反省の台帳 64）。床の高さを 1mm の一致で見ると、床の 10mm 下の床の梁を
    # 階の中間の梁と取り違えて上面の型枠を数える（写し 2 本で 12 本）。床の高さの帯（既定 0.15m・案件の設定）の内は床の梁
    DrawingConvention(55, "梁の天端は、床の高さから少し下げて置くことがある（照合用の構造図一式の写しでは、上に壁が続く大梁・小梁 61 本がどれも床の高さから 0.15m の内で、ちょうど床の高さは 10 本、ほかは床より少し下〈例 10mm 下〉）。この下げは床の梁で、「階の中間にある壁付きの梁」（基準 通則(2)5)）ではない。上面の型枠は、床の高さから離れた梁だけに数える", True,
                      ("wall_carried_beam_top.resolve_floor_band", "wall_carried_beam_top.wall_carried_top_area"),
                      ("test_wall_carried_beam_top.py",),
                      found_in="照合用の構造図一式（5 階建て・計算後の写し）"),
    # 56（2026-11-28 第 146 回・W5 の (3)）。頁の中の図は枠でなく墨の塊で決め、題の語をつなぎ、題の近くの白い帯で分ける
    # （第 146 回は文書にだけ足し、この一覧に足し忘れて試験が落ちていた。2026-11-28 第 147 回に足した）
    DrawingConvention(56, "構造図の図は枠で囲まない。図の題は図の下（縦書きは脇）の小さな札で、題の文字は「YA1通り」「軸組図」・「B-B断」「面」のように語が分かれて入る。小さな建物は伏図の脇・上に断面を描き、通り芯の一点鎖線が伏図と断面を貫いて 1 つにつながる。標準図・参考図の頁の小さな図の題は「◯◯要領」など、種類の語で終わらない", True,
                      ("reading.figures.detect_figures",),
                      ("test_reading_figures.py",),
                      found_in="実務の構造図（平屋の店舗・基礎伏図 1 頁）・実務の構造図一式（4 階建て）"),
    # 57（2026-11-29 第 178 回・板 T-K0 の 5 まとまり目）。工区わけの別紙は資料の名前で見つけ、画像を AI に読ませて境の通り芯を決めごとへ
    # （第 178 回は文書にだけ足し、この一覧に足し忘れて反映の前の全体試験が落ちた。2026-11-29 第 182 回に足した。56 と同じ落ち方）
    DrawingConvention(57, "型枠の業者が 2 社入る現場は、受領資料に「工区わけの説明」の別紙が付く。中身は伏図・軸組図の写しに手書きの赤い線（境）と「A工区」「B工区」の文字を足した物で、文字の層が無い（画像でしか読めない）。境の線は通り芯の 1 本に重ね、どの頁でも同じ通りに引く。資料の名前（ファイル名）に「工区」が入る", True,
                      ("reading.work_zone_figure.is_zone_document", "reading.work_zone_figure.interpret",
                       "reading.work_zone_figure.read_for_import"),
                      ("test_work_zone_figure.py",),
                      found_in="実務の構造図一式（4 階建て）の別紙「工区わけ説明」7 頁"),
    # 58（2026-11-30 第 191 回・板 T-B1 の (1)(2)）。両端をコードで決める扱いは T-B1 の (3)。それまでは扱い無し
    DrawingConvention(58, '大梁・基礎梁の符号は梁の向きに書かれ（Y 方向の梁は縦書き）、両端の支えの間に置かれる。だから「符号の向き・符号に一番近い通り芯・符号をはさむ隣の支え」で、どの通りのどこからどこまでかが図の文字だけで決まる。通り芯の寸法は縦書き（6,000・8,400・12,800）も通り芯の間隔に使える。一方、AI が答える画像の上の位置は、図の縦の向きに通りごとに決まった量だけずれることがあり（実例で 1.0〜3.2m・図の下の通りに近いほど大きい）、吸着の幅に入らない端は長さが 6.54・8.56・13.19m のように通り芯の間隔と食い違う', False,
                      (), (),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    # 59（2026-11-30 第 196 回・板 T-D1 の型 D-1）。文書にだけ足され、この一覧に足し忘れていた（第 205 回に足した・56・57 と同じ落ち方）。
    # 小さな図の特記を区画に当てる扱いは板 T-D2 の (2)（第 209 回・ER-DRW-40）
    DrawingConvention(59, '1 枚の伏図の中に、本体と別の小さな伏図（「放流施設（西） 基礎伏図」など）が引出し線つきの題で載り、その図の脇に「特記なき限り、下記による。」で始まる自分の特記（耐圧スラブ・基礎底・基礎梁天端）が付く。小さな図の区画には本体の特記（「耐圧スラブはFS65とする」）でなく、その図の特記（「耐圧スラブは、FS30とする。」「基礎底は、S-036 雑詳細図（2）による。」）が効く。区画に床板の符号が書かれないのは、本体の特記が効くからではない', True,
                      ("drawing_text_reading.figure_note_blocks", "label_anchored_extraction_service._figure_slab_regions"),
                      ("test_drawing_text_reading.py", "test_label_anchored_extraction.py"),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    # 60（2026-11-30 第 205 回・板 T-D2 の (3)・ER-DRW-37）
    DrawingConvention(60, '小梁・基礎小梁の端は、当たる梁（支え）の面で止まる。伏図の符号は一覧と字の大小が食い違うことがある（一覧の「Fb235A」を伏図に「FB235A」と書く）ので、大文字の B でも通り芯の間の符号は小梁のように両端が通り芯に付かない。AI が読んだ端は、当たる梁を越えて隣の区画まで延びて答えられることがある', True,
                      ("beam_end_trim.trim_dangling_ends",),
                      ("test_beam_end_trim.py", "test_label_anchored_extraction.py"),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    DrawingConvention(61, 'エレベーターのピットの脇などで通り芯の間を走る基礎小梁（Fb210A）は、両側の基礎梁の面から面まで描かれる。AI が読んだ端は、支えの手前 1〜2m で止まって答えられることがある（端が何にも載らない）', True,
                      ("beam_end_trim.extend_short_ends",),
                      ("test_beam_end_trim.py", "test_label_anchored_extraction.py"),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    DrawingConvention(62, '鉄骨の柱の下の RC の台は、基礎伏図に符号も寸法も書かれず、黒い縁と灰色の塗りの四角だけで描かれることがある。柱の符号の図ではその交点は鉄骨の柱（SC1 など）の符号になり、台の大きさは柱の符号の表にも無い', True,
                      ("pedestal_fills.pedestal_column", "pedestal_fills.pedestal_extent", "lowest_column._decide_pedestal"),
                      ("test_pedestal_fills.py", "test_pedestal_columns.py", "test_label_anchored_extraction.py"),
                      found_in="実務の構造図一式（4 階建て）の基礎伏図"),
    # 63〜67 は文書にだけ足され、この一覧に足し忘れていた（2026-12-01 第 225 回に 68 と一緒に足した・59 と同じ落ち方）
    # 63（2026-11-30 第 215 回・ER-DRW-42）
    DrawingConvention(63, '通り芯の記号は、頭の文字が 2 字のことがある（XA1〜XA13・YA1〜YA7）。建物や工区ごとの通りの組で、伏図・軸組図・断面図・意匠の断面図と矩計図に同じ記号が並ぶ。断面図・軸組図には通りの間の寸法の文字が書かれないことが多い。矩計図は途中を省略して詰めて描くので、記号の間の距離が実物の通りの間に比例しない間がある', True,
                      ('reading.sections.known_grid_scale',),
                      ('test_reading_scale_from_import_grids.py',),
                      found_in='実務の構造図一式（4 階建て）の伏図・軸組図'),
    # 64（2026-11-30 第 216 回・ER-DRW-43）
    DrawingConvention(64, '小さい縮尺の図（1/200〜1/400 の断面図・1/50 の矩計図を全体で読む時）では、壁や立上りの厚さ・高さの書き込みが無い形を図から計ると、1 画素が実物の 10mm を超え、厚さ 200mm 前後の形は読み取りの誤差が許容を超える。縮尺が通りの寸法で確定していても、計った寸法は寸法の書き込みと合わない', True,
                      ('reading.figure_reading.drawn_precise',),
                      ('test_reading_figure_reading.py',),
                      found_in='実務の構造図一式（4 階建て）の断面図・矩計図'),
    # 65（2026-11-30 第 222 回・ER-DRW-46）
    DrawingConvention(65, '通り芯の名前と線の向きは一致しないことがある。X1〜X7 が横に引かれた線（記号は図の左端に縦に並ぶ）で、Y1〜Y4 が縦に引かれた線（記号は下端に横に並ぶ）の伏図がある。通りの位置は記号の名前でなく、記号の文字の並び方（横に並べば縦の線・縦に並べば横の線）で決める', True,
                      ('label_anchored_extraction_service.LabelAnchoredExtractionService.line_pixels', 'label_anchored_extraction_service.LabelAnchoredExtractionService.column_lines'),
                      ('test_label_anchored_extraction.py',),
                      found_in='小さな建物の基礎伏図（断面リストの無い図面）'),
    # 66（2026-11-30 第 223 回・ER-DRW-47）
    DrawingConvention(66, 'AI は通り芯の線の位置を正しく答えても、名前を違えることがある（縦の線に X4〜X6・横の線に Y1・Y3〜Y7 と、図面に無い名前や別の向きの記号の名前を付ける）。名前は線の位置に並ぶ図の端の記号の文字から取る。記号の列は、頭の文字がそろい番号が位置の順に並ぶ文字の並びで、部材の符号の並び（C1・F1・G3 など頭がそろわない）とは分けられる', True,
                      ('label_anchored_extraction_service.LabelAnchoredExtractionService.named_from_drawing',),
                      ('test_label_anchored_extraction.py',),
                      found_in='小さな建物の基礎伏図（断面リストの無い図面）'),
    # 67（2026-12-01 第 224 回・ER-DRW-48）
    DrawingConvention(67, '符号の種類は頭の文字で決まる（FG・FB＝基礎梁、G＝大梁、B＝小梁、F＝独立基礎、C＝柱、S＝床板、W＝壁）。断面リストの無い小さな建物の図面では、AI が基礎伏図の FG を大梁と答えることがあり、そのままだと基礎梁が地上部に数えられる。基礎柱の台（FP）は頭の文字の決まりに無い', True,
                      ('label_anchored_extraction_service.type_by_symbol_prefix', 'unplaced_labels.TYPE_BY_PREFIX'),
                      ('test_label_anchored_extraction.py',),
                      found_in='小さな建物の基礎伏図（断面リストの無い図面）'),
    # 68（2026-12-01 第 225 回・ER-DRW-49）
    DrawingConvention(68, '通り芯の記号は、図の端に 1 列に並んだ文字として図面に入っている（縦の線の記号は上端か下端に左右へ、横の線の記号は左端か右端に上下へ。頭の文字がそろい、番号が位置の順。途中の通り芯は Y1a・Y1b のように枝の文字が付く）。AI が通り芯を 1 本も答えない時も、この列と通りの間の寸法の文字だけで通り芯と縮尺が決まる', True,
                      ('label_anchored_extraction_service.LabelAnchoredExtractionService.lines_from_text',),
                      ('test_label_anchored_extraction.py',),
                      found_in='小さな建物の基礎伏図（断面リストの無い図面）'),
    DrawingConvention(69, '通り芯の交点付近には、閉じない線や四角にならない塗りもある。交点の近くにあるという理由だけで柱の本数に含めない。', True,
                      ('harness_v2.s6_stage._unbound_contour', 'harness_v2.s6_stage.member_supports'),
                      ('test_harness_v2_s6.py',),
                      found_in='実務の構造図の伏図'),
)

BY_NUMBER: dict[int, DrawingConvention] = {item.number: item for item in CONVENTIONS}
