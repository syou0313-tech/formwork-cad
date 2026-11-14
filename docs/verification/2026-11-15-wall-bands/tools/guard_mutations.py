"""決まりを 1 つずつ外した写しで、守りの試験が落ちるか（使い捨ての写しの中で動かす・直し 1・3 の分を足した版）"""
import subprocess, sys
from pathlib import Path
WB = "src/services/wall_bands.py"
PF = "src/services/page_frames.py"
DW = "src/services/watches/drawing_words.py"
T_WB = "tests/test_wall_bands.py"
T_PF = "tests/test_page_frames.py"
MUTATIONS = [
    (WB, "線の太さが 1 種類の頁（INDISTINCT_SHARE）", "INDISTINCT_SHARE = 0.50", "INDISTINCT_SHARE = 1.01", T_WB, "test_page_with_one_line_weight_makes_no_bands"),
    (WB, "図の外を外す", 'drop("out_of_figure", band)\n            continue', "pass", T_WB, "test_detail_outside_the_figure_is_excluded_and_counted"),
    (WB, "破線を外す", 'drop("dashed", band)         # 破線の帯は見え隠れの線（床の下の梁など）。壁の切り口・見え掛かりではない\n            continue', "pass", T_WB, "test_dashed_hidden_lines_are_not_wall_faces"),
    (WB, "短い四角を外す", 'drop("short", band)          # 四角（柱・壁の端の形）と見分けられない長さ\n            continue', "pass", T_WB, "test_short_square_is_not_a_band"),
    (WB, "階段の段（並び）を外す", 'drop("series", band)         # 等間隔の線の並び（階段の段・網掛けなど）\n            continue', "pass", T_WB, "test_stair_steps_are_a_series_and_not_walls"),
    (WB, "並びは長い方の半分以上で重なる時だけ（SERIES_OVERLAP）", "SERIES_OVERLAP = 0.5", "SERIES_OVERLAP = 0.0", T_WB, "test_a_short_piece_beside_a_long_wall_does_not_make_the_wall_a_series"),
    (WB, "鉄骨の符号が接する帯を外す", 'if steel:\n            drop("steel", band, note="・".join(steel))\n            continue', "pass", T_WB, "test_steel_member_with_its_label_between_the_lines_is_excluded_but_a_far_steel_label_is_not"),
    (WB, "鉄骨の符号は接する時だけ", "steel = sorted({s for s, f in _labels_near(band, labels, page.size, touching=True)", "steel = sorted({s for s, f in _labels_near(band, labels, page.size, touching=False)", T_WB, "test_steel_member_with_its_label_between_the_lines_is_excluded_but_a_far_steel_label_is_not"),
    (WB, "同じ幅の梁の符号の脇の帯を外す", 'if beams:\n            drop("beam", band, note="・".join(beams))\n            continue', "pass", T_WB, "test_band_with_the_width_of_the_beam_labelled_beside_it_is_a_beam"),
    (WB, "梁は幅が合う時だけ", "if any(abs(w - width_mm) <= weight_mm", "if any(True", T_WB, "test_wall_beside_a_beam_label_of_another_width_is_kept"),
    (WB, "縮尺の食い違いで止める（文字と図枠）", "        title = next((t for t in titles if approx is not None and _agree(approx, t[\"mm_per_pt\"])), None)\n        if title is not None:\n            return chosen(title[\"mm_per_pt\"], \"title\")\n    else:", "        return chosen(text, \"text\")\n    else:", T_WB, "test_dimension_scale_that_disagrees_with_the_title_scale_makes_no_bands"),
    (WB, "用紙の違う縮尺の文字は使わない", "if match.group(1) and match.group(1) != paper:\n                continue", "pass", T_WB, "test_title_scale_for_another_paper_size_is_not_used"),
    (WB, "通り芯の記号は番号が順に並ぶ物", "if len(row) < 2 or len(set(numbers)) < 2 or not monotonic:", "if len(row) < 2 or len(set(numbers)) < 2:", T_WB, "test_grid_labels_are_not_taken_from_a_column_of_beam_symbols"),
    (WB, "通り芯の記号は互いに図の外", "             if x[1] != y[1] and outside(x[3], y[2]) and outside(y[3], x[2])]", "             if x[1] != y[1]]", T_WB, "test_label_rows_inside_the_figure_are_not_grid_labels"),
    (WB, "同じ数なら両端に記号がある並び", "                found.append(((len(row), repeats(items, row, row_across, across, along)), prefix,", "                found.append(((len(row), 0), prefix,", T_WB, "test_a_row_written_at_both_ends_wins_over_a_row_of_member_symbols_of_the_same_count"),
    (WB, "頭の文字の無い記号は字の幅より離れる", "LABEL_GAP_SIZES = 2.5", "LABEL_GAP_SIZES = 0.0", T_WB, "test_plain_grid_labels_are_not_taken_from_numbers_or_close_letters_of_the_same_kind"),
    (WB, "細い群の帯は候補にせず数える", "        if band.get(\"thin\"):\n            if not any(_same_place(band, other, weight) for other in kept):", "        if False:\n            if not any(_same_place(band, other, weight) for other in kept):", T_WB, "test_bands_of_the_second_weight_are_counted_but_not_candidates"),
    (WB, "躯体の帯の中の細い線は数えない", "            if not any(_same_place(band, other, weight) for other in kept):", "            if True:", T_WB, "test_bands_of_the_second_weight_are_counted_but_not_candidates"),
    (WB, "壁リストの無い頁は作らない", 'return {**base, "status": "no_thickness",', 'windows = [{"thickness_mm": 180.0, "symbols": ["W18"], "low_mm": 100.0, "high_mm": 260.0}]\n        base["measures"]["windows"] = windows\n    if False:\n        return {**base, "status": "no_thickness",', T_WB, "test_no_wall_list_means_no_bands"),
    (WB, "塗りと白抜きの重なりを 1 つに", "elif same[\"kind\"] != band[\"kind\"]:\n            same[\"edges_also\"] = band[\"edges\"]", "else:\n            out.append(band)", T_WB, "test_the_same_wall_drawn_as_fill_and_outline_is_one_band"),
    (WB, "注記の腰壁面の距離", 'elif face and distance <= face["mm"] + half:', "elif False:", T_WB, "test_wall_face_note_names_the_perimeter_bands_and_off_grid_bands_are_kept"),
    (WB, "日付・時刻を縮尺にしない", "(?<![\\d./])1", "1", T_WB, "test_dates_times_and_slopes_are_not_scales"),
    (WB, "勾配を縮尺にしない", "if SLOPE_WORDS.search(text[max(0, match.start() - 6):match.start()]):\n                continue", "pass", T_WB, "test_dates_times_and_slopes_are_not_scales"),
    (WB, "階ごとの厚さを全部持つ", "variants = {symbol: tuple(sorted(values)) for symbol, values in walls.items() if len(values) > 1}", "variants = {}", T_WB, "test_wall_list_with_different_thickness_per_floor_keeps_every_thickness"),
    (WB, "合計は記録に残した帯だけ", 'result["total_length_mm"] = round(sum(b["length_mm"] for b in public[:MAX_BANDS]))', 'result["total_length_mm"] = round(sum(b["length_mm"] for b in public))', T_WB, "test_total_length_counts_only_the_listed_bands"),
    (WB, "塗りは形ごとの箱", 'if command == "M" and shape:', 'if False:', T_WB, "test_one_fill_path_with_many_wall_shapes_gives_a_box_per_shape"),
    (WB, "文字の層の無い頁の理由", 'return {**base, "status": "no_text",', 'return {**base, "status": "no_grid",', T_WB, "test_page_without_text_layer_says_so"),
    # 直し 1（取込の対応）
    (WB, "取込の縮尺はほかの出どころと 1 つでも合う時だけ", "        if not others or any(_agree(exact, other) for other in others):\n            return chosen(exact, \"import\")", "        return chosen(exact, \"import\")", T_WB, "test_three_disagreeing_scales_make_no_bands_and_keep_all_values"),
    (WB, "取込の外れは躯体の線の中", "if residual is not None and residual <= line_mm:", "if residual is not None:", T_WB, "test_rough_import_frame_only_breaks_a_tie_between_text_and_title"),
    (WB, "大まかな取込で文字と図枠の食い違いを決める", "        title = next((t for t in titles if approx is not None and _agree(approx, t[\"mm_per_pt\"])), None)\n        if title is not None:\n            return chosen(title[\"mm_per_pt\"], \"title\")\n    else:", "    else:", T_WB, "test_rough_import_frame_only_breaks_a_tie_between_text_and_title"),
    (WB, "取込の対応の横と縦の縮尺が合う時だけ", "if len(scales) == 2 and abs(scales[\"x\"] - scales[\"y\"]) > SCALE_AGREEMENT * max(scales.values()):", "if False:", T_WB, "test_frame_with_different_x_and_y_scales_is_not_used"),
    (WB, "取込の通り芯を使う", "    if imported and imported.get(\"usable\") and imported.get(\"grid\"):", "    if False:", T_WB, "test_import_grid_reads_a_page_without_text_layer"),
    (WB, "取込の通り芯の図の範囲は線の端から", "        grid[\"box\"] = extent\n        box_source = \"grid_lines\"", "        grid[\"box\"] = [0.0, 0.0, 1.0, 1.0]\n        box_source = \"grid_lines\"", T_WB, "test_import_grid_reads_a_page_without_text_layer"),
    (WB, "取込の無い図面の理由を利用者の言葉で", 'known = "この図面からは部材を取り込んでいないので、図面と建物の位置の対応が分かりません"', 'known = "通り芯が無い"', T_WB, "test_without_import_and_text_the_reason_is_in_the_users_words"),
    (PF, "名前ごとの多数で取り戻す", "        if len(agree) * 2 <= len(values):\n            dropped.append(label)\n            continue", "        agree = values", T_PF, "test_one_moved_column_does_not_move_the_line_but_a_split_name_is_not_used"),
    (PF, "外していない柱を先に使う", "        by_floor = group[\"live\"] or group[\"deleted\"]", "        by_floor = {k: group[\"live\"].get(k, []) + group[\"deleted\"].get(k, []) for k in set(group[\"live\"]) | set(group[\"deleted\"])}", T_PF, "test_live_columns_are_used_and_removed_columns_only_when_the_page_has_no_live_column"),
    (PF, "外した部材は頁の部材の数に入れない", "        if not deleted:\n            group[\"members\"] += 1", "        group[\"members\"] += 1", T_PF, "test_live_columns_are_used_and_removed_columns_only_when_the_page_has_no_live_column"),
    (PF, "狭い当てはめは縮尺に使わない", "    if max(xs) - min(xs) < MIN_SPAN:\n        return None", "    pass", T_PF, "test_a_narrow_fit_is_not_used_for_a_scale"),
    # 直し 2・5（通り芯の記号の書き方・斜めの線）と図枠の用紙の名前
    (WB, "数字・英字・いろはは 1 ずつ進む並びだけ", "    if not kind.startswith(\"#\"):\n        return True\n    if kind == \"#数字\"", "    return True\n    if kind == \"#数字\"", T_WB, "test_plain_grid_labels_are_not_taken_from_numbers_or_close_letters_of_the_same_kind"),
    (WB, "数字だけの記号の番号の上限", "DIGIT_LABEL_MAX = 60", "DIGIT_LABEL_MAX = 999", T_WB, "test_plain_grid_labels_are_not_taken_from_numbers_or_close_letters_of_the_same_kind"),
    (WB, "英字・いろはの記号を読む", "    match = _LETTER.match(text)\n    if match:", "    match = None\n    if match:", T_WB, "test_digit_and_letter_and_iroha_labels_make_a_grid"),
    (WB, "縦横が同じ書き方なら読まない（理由つき）", "    if x_labels and y_labels and x_prefix == y_prefix:", "    if False:", T_WB, "test_same_label_kind_on_both_axes_gives_the_reason"),
    (WB, "「A1=」も用紙の名前", "(?:(A[0-4])\\s*[:：=]\\s*)?", "(?:(A[0-4])\\s*[:：]\\s*)?", T_WB, "test_paper_named_with_an_equals_sign_is_not_the_scale_of_another_paper"),
    (WB, "斜めの線の注意", "    if slant[\"share\"] > SLANTED_WARN:", "    if False:", T_WB, "test_slanted_structural_lines_are_counted_and_warned"),
    # code-review の直し
    (WB, "頭の文字つきの記号の組を先に", "            (not item[2][1].startswith(\"#\")) + (not item[3][1].startswith(\"#\")),\n", "", T_WB, "test_letter_prefixed_labels_win_over_a_longer_column_of_plain_numbers"),
    (WB, "文字と図枠が合えば取込より先", "        if text is not None and any(_agree(text, t[\"mm_per_pt\"]) for t in titles):\n            # 寸法の文字と図枠が合い", "        if False:\n            # 寸法の文字と図枠が合い", T_WB, "test_text_and_title_that_agree_win_over_an_import_that_disagrees"),
    (WB, "細い帯をほかの理由で外した数", "            reason, note = \"thinner_lines_other\", reason", "            return", T_WB, "test_thin_bands_dropped_for_other_reasons_are_counted_without_samples"),
    (WB, "細い群はその太さの線だけ", "        if width + 1e-9 < weight or (only and width > weight + 1e-9):", "        if width + 1e-9 < weight:", T_WB, "test_lines_of_only_one_weight_are_joined_for_the_thinner_group"),
    (DW, "頁数を超える頁は読まない", "    if page_count is not None:\n        for page in", "    if False:\n        for page in", T_WB, "test_pages_beyond_the_page_count_and_src_titles"),
    (DW, "鉄骨鉄筋コンクリートは外さない", "鉄骨(?!鉄筋)", "鉄骨", T_WB, "test_pages_beyond_the_page_count_and_src_titles"),
    (DW, "記録に読んだ時の材料の鍵", "\"wall_basis\": wall_basis(frames, wall_schedule)}", "}", T_WB, "test_reading_basis_changes_with_the_import_and_the_wall_list"),
    # 直し 3（読む頁）
    (DW, "取込の部材のある頁だけを読む", "    if imported:\n        for page in plans:", "    if False:\n        for page in plans:", T_WB, "test_pages_to_read_follow_the_import_and_otherwise_the_page_class_and_title"),
    (DW, "図名で読まない頁（根伐・鉄骨など）", 'NOT_WALL_PLAN_TITLE = re.compile(r"根伐|根切|杭伏|杭配置|詳細図|鉄骨(?!鉄筋)")', 'NOT_WALL_PLAN_TITLE = re.compile(r"(?!x)x")', T_WB, "test_pages_to_read_follow_the_import_and_otherwise_the_page_class_and_title"),
    (DW, "判定できなかった頁の仕分けは使わない", "if isinstance(entry, dict) and entry.get(\"ok\") and isinstance(entry.get(\"page\"), int)}", "if isinstance(entry, dict) and isinstance(entry.get(\"page\"), int)}", T_WB, "test_pages_to_read_follow_the_import_and_otherwise_the_page_class_and_title"),
    (DW, "読む頁の取込の対応を渡す", "frame=(frames or {}).get(page))", "frame=None)", T_WB, "test_read_drawing_reads_only_imported_pages_and_passes_their_frames"),
]
rows = []
originals = {}
for path, name, old, new, tests, test in MUTATIONS:
    src = Path("/work") / path
    orig = originals.setdefault(path, src.read_text(encoding="utf-8"))
    count = orig.count(old)
    if count != 1:
        rows.append((name, test, f"写しに当たらない（{count} か所）"))
        continue
    src.write_text(orig.replace(old, new), encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "pytest", f"{tests}::{test}", "-q", "-p", "no:cacheprovider"],
                         capture_output=True, text=True, cwd="/work")
    rows.append((name, test, "落ちた" if run.returncode != 0 else "通ってしまった"))
    src.write_text(orig, encoding="utf-8")
base = subprocess.run([sys.executable, "-m", "pytest", "tests/test_wall_bands.py", "tests/test_page_frames.py", "-q", "-p", "no:cacheprovider",
                       "-k", "not loaded_from_the_members"],      # DB を使う 1 件は DB の要る確かめで流す
                      capture_output=True, text=True, cwd="/work")
for name, test, outcome in rows:
    print(f"{outcome}\t{name}\t{test}")
print("元に戻した後:", base.stdout.strip().splitlines()[-1])
