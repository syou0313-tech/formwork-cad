"""AI取込パイプラインのエラーコード辞書（2026-07-30 import-trust プラン WS-A）

目的:
- 「'NoneType' object is not iterable」のような内部例外を顧客に見せない
- 失敗の種別をコードで固定し、UI・ログ・テストが同じ語彙で会話できるようにする

規約:
- E_*: エラー（取込却下・失敗）。W_*: 警告（受理するが人間の確認を促す）
- 文言はすべて日本語・「次に何をすべきか」を含める（error_handlers の既存方針と同じ）
- 生の例外文字列は background_tasks.error 列に従来どおり保存する（開発調査用）。
  本辞書は表示用 message の SSoT であり、例外詳細の置き換えではない
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

ERROR_MESSAGES: dict[str, str] = {
    # --- 取込却下（受け入れ検証ゲート） ---
    "E_PAGE_NOT_PLAN": "このページは伏図ではないようです（AI判定: {page_type}）。伏図（床伏図・基礎伏図・梁伏図）のページを選び直してください。",
    "E_NO_MEMBERS": "部材を1件も読み取れませんでした。ページの選択や図面の画質を確認してください。",
    "E_DIM_ZERO": "建物寸法を読み取れませんでした。伏図のページか、通り芯寸法が判読できる図面かを確認してください。",
    "E_INPUT_NUMBER": "読み取り結果の数値が不正です（{fields}）。寸法はm、個数は正の整数であることを確認し、再度読み取ってください。保存データは変更していません。",
    "E_ANCHOR_IS_STEEL": "位置の基準にした柱が、符号表では鉄骨の部材でした（{names}）。ほかに位置の分かる RC の柱が無いため、部材の位置を決められません。保存データは変更していません。符号表の材質（RC／鉄骨）を確認してから、もう一度読み取ってください。",
    "E_COLUMN_KEY_UNREADABLE": "この頁の文字から柱の符号を取り出せませんでした（通り芯の記号の並びか、柱の符号が見つかりません）。文字の入っていない図面（スキャン）は、柱の符号を手で入力してください。",
    "E_LABEL_READING_TOO_MANY": "この頁には部材の符号が {count} 個あり、1 頁で読む上限（{limit} 個）を超えています。AI へは送っていません。図面を頁ごとに分けて保存し直すか、管理者へ上限の変更を依頼してください。",
    "E_LABEL_READING_SCALE": "図面の寸法の文字から通り芯の間隔を決められませんでした。通り芯の寸法が文字として入っているか確認してください。",
    "E_LABEL_READING_NO_COLUMNS": "柱の位置を読み取れませんでした。伏図に柱が描かれているか確認してください。",
    "E_GRID_NONE": "通り芯を読み取れませんでした。梁の位置が決められないため取り込みを中止しました。",
    "E_GRID_RANGE": "部材が参照する通り芯（{labels}）が通り芯表に見つかりません。読み取りが混線している可能性が高いため取り込みを中止しました。",
    # --- AI呼び出しの失敗 ---
    "E_AI_TRUNCATED": "AIの応答が長すぎて途中で切れました。図面を分割するか、もう一度実行してください。",
    "E_AI_BLOCKED": "AIが応答を返しませんでした。時間をおいて再実行してください。",
    "E_AI_COST_LIMIT": "AIの費用の上限（{name} {limit}米ドル・使った額と送信中の分 {used}米ドル）に達するため、読み取りを止めました。会社の管理者が上限を増やすと、もう一度読み取れます。",
    "E_AI_COST_RECORD": "AIの費用を記録できないため、AIへ送りませんでした。時間をおいて、もう一度読み取ってください。",
    "E_AI_RATE_LIMIT": "AIの利用上限に達しました。1〜2分待ってから再実行してください。",
    "E_AI_CREDIT_BALANCE": "Anthropic APIのクレジット残高が不足しています。管理者がAPIアカウントの残高を確認してから、もう一度実行してください。",
    "E_AI_PARSE": "AIの応答を解釈できませんでした。もう一度実行してください。",
    "E_AI_ORG_KEY_MISSING": "この案件の組織にAnthropicの専用APIキーが登録されていないか、保存したキーを読み出せません。管理画面でキーを登録し直してください。図面はAIへ送信していません。",
    "E_AI_AUTH": "AIのAPIキーが無効または期限切れです。管理画面でキーを更新してください。",
    "E_PREPROCESS": "図面ファイルを処理できませんでした（{reason}）。",
    "E_TILE_INCOMPLETE": "図面タイル（{tile_id}）の読み取りが完了しなかったため、このページ全体の取り込みを中止しました。時間をおいてページを再実行してください。",
    "E_TILE_CONTEXT_CONFLICT": (
        "図面全体の寸法・通り芯・部材位置を一貫した座標系にできませんでした。"
        "全体が見える伏図か、通り芯寸法が判読できる画像かを確認してください。"
    ),
    "E_INTERNAL": "処理中に内部エラーが発生しました。再実行しても解決しない場合は管理者に連絡してください。",
    # --- 警告（受理するが要確認） ---
    "W_IMPORT_SOURCE_REPLACED": "同じ階・図面・頁・範囲から読み込んだ未確定の部材{count}件を入れ替えました。取込前の状態は自動保存してあります。",
    "W_IMPORT_SOURCE_PROTECTED": "確認済み・編集済みなどの部材{count}件を保持し、重複する候補{skipped}件を登録から外しました。図面と照合してください。",
    "W_IMPORT_REGION_OVERLAP": "同じ頁で、今回と重なる範囲から取り込んだ部材が{count}件あります。数量の重複がないか確認してください。",
    "W_DIM_MISMATCH": "建物寸法の不一致: AI読取 {ai}m に対し部材配置の実測 {actual}m（乖離 {pct}%）。取込結果を図面と見比べて確認してください。",
    "W_NO_COLUMNS": "柱を1本も検出できませんでした。壁式構造でなければ拾い漏れの可能性があります。",
    "W_DUP_MEMBER": "同一位置の重複部材 {count} 件を除外しました（{names}）。",
    "W_DUP_MEMBER_CONFLICT": "同じ位置・符号で寸法や個数が異なる候補が {count} 件あります。削除せず残したため、図面と照合して必要な部材を確定してください。",
    "W_MEMBER_COUNT_UNEXPANDED": "本数が個別部材へ未展開の候補が {count} 件あります。本数は自動数量に反映されていないため、図面に基づく個別位置の入力・展開を行ってください。",
    "W_MEMBER_POSITION_UNKNOWN": "位置の読み取りが未確定の部材が {count} 件あります。原点の仮表示は確定した配置ではありません。図面と照合して位置を入力してください。",
    "W_GRID_NONE": "通り芯を読み取れませんでした（梁のスパン計算は行われません）。",
    "W_GRID_REF_PARTIAL": "一部の部材（{count}件）の通り芯参照を解決できませんでした。該当部材は要確認にしました。",
    "W_SCHEDULE_EMPTY": "断面リストが未読込です。伏図の寸法は候補です。後から断面リストを登録して、部材の寸法と照合できます。",
    "W_SCHEDULE_TYPE_MISMATCH": "伏図と符号表の部材種別が一致しない候補が {count} 件あります。表の寸法を流用せず元の読み取り値を残したため、符号と断面の対応を確認してください。",
    "W_SCHEDULE_FLOOR_MISS": "符号表に {floor} の断面が無い符号が {count} 件あります（{names}）。他階の断面は流用していません。該当階の断面リストを読み込むか、符号表で断面を入力してください。",
    "W_LABEL_READING_UNPLACED": "図面の符号 {count} 個は位置を決められず、部材にしていません（{names}）。図面と照合して手で入力してください。",
    "W_LABEL_READING_NOT_MEMBER": "符号表にある符号 {count} 個を、AI が『部材の符号ではない』と読みました（{names}）。凡例や別の小さな図の文字なら問題ありません。図面の中の部材だった場合は、手で入力してください。",
    "W_LABEL_READING_DEFAULT_LEVELS": "部材 {count} 件の高さの基準は、図面に記載が無いため既定値です（柱・壁は階の床から立ち上がる、梁と床板の天端は階の床の高さ）。図面と違う部材は直してください。",
    "W_LABEL_READING_UNKNOWN_SYMBOLS": "符号表に無い符号が {count} 種類あります（{names}）。種類は AI の読みで仮に入れ、断面は未入力です。断面リストを読み込むか、符号表へ足してください。",
    "W_SECTIONS_FROM_PLAN_READING": "断面リストの頁が無いため、{members} 本の部材の断面を、同じ頁の読みで符号ごとにそろった値から仮に入れました（{names}）。図面の断面と合っているか確かめてください。読みが割れて入れなかった値が {splits} 件あります（{split_names}）。",
    "W_LABEL_REREAD_FALLBACK": "断面リストの頁が無い伏図を、符号の一覧で読み直せなかったため、頁全体の読みのまま取り込みました（理由: {reason}）。梁の両端と支えは図面と照合してください。",
    "W_LABEL_READING_ESTIMATED_SPANS": "通り芯の間隔 {count} か所は、図面の寸法の文字が見つからず、縮尺から計算した値です。図面と照合してください。",
    "W_LABEL_READING_COLUMN_NAMES": "柱 {count} 本の符号は伏図に書かれていないため未入力です。柱の符号の図（柱芯線図）を読み込むか、符号を入力してください。",
    "W_LABEL_READING_BAY_SLABS": "符号の書かれていない床板 {count} 枚を、梁で囲まれた区画から作りました（符号は、伏図の注記の既定の {symbol}）。吹抜け・床の無い区画が含まれていないか、図面と照合してください。",
    "W_LABEL_READING_BAY_SLABS_UNNAMED": "梁で囲まれた区画から作った床板 {count} 枚は、符号が分かりません（伏図の注記に既定の符号が見つかりません）。符号を入力してください。",
    "W_LABEL_READING_BAY_VOIDS": "梁で囲まれた区画 {count} か所は、階段・吹抜けなどの文字（{names}）があるため床板にしていません。図面と照合してください。",
    "W_IMPORT_DISCARDS_NOT_RECORDED": "取込で床板にしなかった区画・部材にならなかった符号の記録を、案件に残せませんでした（部材は取り込み済みです）。見落としの疑いの床の網羅で確かめてください。",
    "W_LABEL_READING_BAY_OPEN": "梁で閉じない区画 {count} か所（計 {area} ㎡・建物の外を含む）は床板にしていません。外周の梁が読めていない所が無いか、図面と照合してください（見落としの疑いの床の網羅でも確かめます）。",
    "W_LABEL_READING_BAY_VOIDS_BY_AI": "梁で囲まれた区画 {count} か所（計 {area} ㎡）は、AI が『床が無い（吹抜け・階段・開口）』と読んだため床板にしていません。図面と照合してください。",
    "W_LABEL_READING_BAY_UNCHECKED": "梁で囲まれた区画 {count} か所は、AI が床の有無を判断できませんでした。床板として入れています。吹抜け・階段・床の無い区画でないか、図面と照合してください。",
    "W_LABEL_READING_REGION_CHECK_FAILED": "床の無い区画（吹抜け・階段）と符号の書かれていない壁を、AI で確かめられませんでした。梁で囲まれた区画はすべて床板として入れ、符号の無い壁は読んでいません。図面と照合してください。",
    "W_LABEL_READING_WALLS_BY_AI": "符号の書かれていない壁 {count} 枚を、AI が図から読みました（符号は {symbol}）。符号の文字が無いため、位置の点検ができていません。図面と照合してください。",
    "W_LABEL_READING_BAY_CONFLICT": "梁で囲まれた区画 {count} か所に、違う床板の符号が 2 つ以上あります（間の梁が読めていない可能性があります）。その区画の床板は AI の読んだ範囲のままです。図面と照合してください。",
    "W_LABEL_READING_COLUMN_NAME_CONFLICT": "柱 {count} 本は、柱の符号の図と伏図で符号が違います（{names}）。伏図に書かれた符号を入れました。図面と照合してください。",
    "W_LABEL_READING_COLUMNS_NOT_IN_KEY": "柱 {count} 本は、柱の符号の図のその位置に符号がありません（{names}）。柱でない物を柱と読んだか、符号の図に無い柱です。符号は未入力です。図面と照合してください。",
    "W_LABEL_READING_COLUMNS_NOT_READ": "柱の符号の図にある柱 {count} 本が、この伏図の読取では柱になっていません（{names}）。この階に無い柱か、読み落としです。図面と照合してください。",
    "W_LABEL_READING_COLUMNS_OFF_GRID": "AI が答えた柱 {count} 本は、通り芯の名前がこの伏図の通り芯に無いため柱にしていません（{names}）。柱の読み落としが無いか、図面と照合してください。",
    "W_LABEL_READING_WALLS_CUT": "AI が挙げた符号の書かれていない壁 {answered} 枚のうち、上限を超えた {count} 枚は読んでいません。図面と照合してください。",
    "W_COLUMN_KEY_PARTIAL": "柱の符号 {count} 件を通り芯の交点へ割り当てられませんでした（{names}）。図面と照合してください。",
    "W_COLUMNS_END_BELOW": "柱リストでこの階に無い符号の柱 {count} 本を、下の階で終わる柱として外しました（{names}）。この階にも柱がある場合は、部材の一覧で復元して断面を入れてください。",
    "W_FLOOR_ORIGIN_ALIGNED": "この階の部材 {count} 件の位置を、ほかの階と通り芯が重なるように X {dx} m・Y {dy} m ずらしました（階ごとに位置の基準の柱が違ったため）。",
    "W_FLOOR_ORIGIN_UNALIGNED": "この階の位置を、ほかの階とそろえられませんでした（{reasons}）。階どうしの位置がずれている可能性があります。全階表示で重なりを確かめてください。",
    "W_FLOOR_ORIGIN_KEPT_MEMBERS": "この階の部材 {count} 件は動かしていません（新しく読んだ未確認の部材だけを、ほかの階に合わせてずらしました）。動かしていない部材の位置が、新しく読んだ部材と食い違っていないか、図面で確かめてください。",
    "W_PLAN_VERTICALS_BELOW": "伏図の柱・壁 {count} 件を、1 つ下の階の部材として登録しました（{reason}）。図面の描き方が違う場合は、取込の画面の「伏図の柱・壁の階」で「その階の床から上」を選び、伏図を全頁取り込み直してください。",
    "W_PLAN_VERTICALS_SUGGEST": "この図面の伏図は、1 つ下の階の柱・壁を描いている可能性があります（{reason}）。今回は「その階の床から上」として登録しました。図面を確かめて、取込の画面の「伏図の柱・壁の階」で「1 つ下の階」を選び、伏図を全頁取り込み直してください。",
    "W_CALC_MEMBERS_FAILED": "立体計算できなかった部材が {count} 件あります（{names}）。ほかの部材の数量は計算しました。その部材の形（重なり・高さ・寸法）を直して、再計算してください。",
    "W_STEEL_MEMBERS_SKIPPED": "符号表で鉄骨の部材になっている符号 {count} 件は、型枠の対象外として部材にしていません（{names}）。RC の部材だった場合は、符号表の種類を直してから取り込み直してください。",
    "W_SCHEDULE_CASE_COLLISION": "大文字と小文字だけが違う符号が同じ表にあります（{names}）。区別できないため、後から出た方は符号表に入れていません。符号表で手で足してください。",
    "W_MODEL_FALLBACK": "高精度モデルが利用できなかったため標準モデルで解析しました。",
    "W_GRID_LABEL_CONFLICT": "同じ通り芯ラベルに異なる座標が読み取られました（{names}）。後の値を採用しましたが、どちらが図面の値かを確認してください。",
    "W_JWW_READ_ADJUSTED": "JWW を読む時に、読取部品の読み違いを避けるため読み方を調整しました（{details}）。描かれた図面が元の図面と同じかを、元の図面と見比べて確かめてください。",
    "W_TILE_CONFLICT": "重複タイルの同一部材（{identity}）で値が一致しません（{fields}）。決定規則で選んだ値を採用したため、図面と照合してください。",
}


def user_message(code: str, **params) -> str:
    """コード → 日本語文言。未知コード・埋め込み失敗でも例外にしない（表示系を殺さない）"""
    template = ERROR_MESSAGES.get(code)
    if template is None:
        logger.warning(f"未知のエラーコード: {code}")
        template = ERROR_MESSAGES["E_INTERNAL"]
    try:
        return template.format(**params)
    except (KeyError, IndexError):
        # パラメータ不足はプレースホルダを残したまま返すより素の文面を返す
        return template.replace("{", "｛").replace("}", "｝")


class DrawingAIKeyMissing(RuntimeError):
    """The tenant key is not usable; no external request should be made."""

    def __init__(self) -> None:
        super().__init__(user_message("E_AI_ORG_KEY_MISSING"))


def classify_exception(e: Exception) -> str:
    """例外 → エラーコード。表示用の分類であり、詳細は error 列の生文字列で追う"""
    if isinstance(e, DrawingAIKeyMissing):
        return "E_AI_ORG_KEY_MISSING"
    text = str(e)
    if "429" in text or "quota" in text.lower():
        return "E_AI_RATE_LIMIT"
    if isinstance(e, json.JSONDecodeError):
        return "E_AI_PARSE"
    if isinstance(e, ValueError):
        # 前処理（MIME判定・PDF頁化）は ValueError で報告される（drawing_preprocess_service）
        return "E_PREPROCESS"
    return "E_INTERNAL"
