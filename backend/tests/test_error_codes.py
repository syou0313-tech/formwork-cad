"""エラーコード辞書の回帰テスト（2026-07-30 import-trust WS-A）

固定する仕様:
- 全コードに日本語文言が存在し、内部例外の英語が第一表示に出ない
- 未知コードは E_INTERNAL 文言に落ちる（表示系を殺さない）
- classify_exception: 429/quota → E_AI_RATE_LIMIT、JSONDecodeError → E_AI_PARSE、
  ValueError（前処理）→ E_PREPROCESS、その他 → E_INTERNAL
"""
import json

from src.core.error_codes import ERROR_MESSAGES, classify_exception, user_message


class TestUserMessage:
    def test_all_codes_have_japanese_message(self):
        # 日本語判定: ひらがな・カタカナ・漢字のいずれかを含む
        def has_japanese(s: str) -> bool:
            return any(
                "぀" <= ch <= "ヿ" or "一" <= ch <= "鿿" for ch in s
            )
        for code, template in ERROR_MESSAGES.items():
            assert has_japanese(template), f"{code} の文言が日本語でない: {template}"

    def test_param_interpolation(self):
        msg = user_message("W_DIM_MISMATCH", ai="7.58", actual="12.55", pct="66")
        assert "7.58" in msg and "12.55" in msg and "66" in msg

    def test_unknown_code_falls_back_to_internal(self):
        msg = user_message("E_DOES_NOT_EXIST")
        assert msg == ERROR_MESSAGES["E_INTERNAL"]

    def test_missing_params_do_not_raise(self):
        # パラメータ不足でも例外にしない（表示系を殺さない）
        msg = user_message("W_DIM_MISMATCH")
        assert isinstance(msg, str) and len(msg) > 0

    def test_nonetype_english_not_in_messages(self):
        # 2026-07-30 実測で顧客に見えた内部エラーが辞書に混入していないこと
        for template in ERROR_MESSAGES.values():
            assert "NoneType" not in template

    def test_tiled_extraction_codes_have_actionable_japanese_messages(self):
        for code in (
            "E_TILE_INCOMPLETE",
            "E_TILE_CONTEXT_CONFLICT",
            "W_TILE_CONFLICT",
        ):
            message = user_message(code, tile_id=2, identity="COL:C1@X1/Y1", fields="width")
            assert message != ERROR_MESSAGES["E_INTERNAL"]
            assert any("぀" <= char <= "鿿" for char in message)


class TestClassifyException:
    def test_rate_limit_by_429(self):
        assert classify_exception(Exception("429 Resource has been exhausted")) == "E_AI_RATE_LIMIT"

    def test_rate_limit_by_quota(self):
        assert classify_exception(Exception("Quota exceeded for model")) == "E_AI_RATE_LIMIT"

    def test_json_decode_error(self):
        try:
            json.loads("{broken")
        except json.JSONDecodeError as e:
            assert classify_exception(e) == "E_AI_PARSE"

    def test_value_error_is_preprocess(self):
        assert classify_exception(ValueError("対応していないファイル形式です")) == "E_PREPROCESS"

    def test_unknown_is_internal(self):
        assert classify_exception(TypeError("'NoneType' object is not iterable")) == "E_INTERNAL"
