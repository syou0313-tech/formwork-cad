"""全書込ルートにロール権限チェックがあることを走査で固定する（2026-08-11）

なぜ要るか:
    このコードベースには「他社の資源へ書けないこと」を総当たりで見る行列
    （tests/test_org_scope.py）はあるが、**ロール権限だけを見る網は無かった**。
    そのため 2026-08-10 に PUT /api/projects の欠落が見つかった後も、
    取込・積算実行・undo・座標補正・タスク中止など15ルートに同じ穴が残っていた
    （閲覧専用ユーザーが実行できる状態）。

    行列は手書きなので新ルートを足しても勝手には増えない。ここで機械的に
    突き合わせ、チェックの無い書込ルートが増えたら落とす。

除外の規律:
    **理由が書けない除外はガードの付け忘れであって除外ではない。**
    ここに書けるのは「ロールを判定する前の入口である」ことの説明だけにする。
"""
import pathlib
import re

# ロール判定より前の入口。ここに足す時は理由を必ず書くこと
ROLE_EXEMPT: dict[str, str] = {
    "POST /login":
        "認証の入口。トークンを持たない状態で叩くルートで、判定すべきロールがまだ無い",
    "POST /logout":
        "認証の出口。自分のリフレッシュトークンを失効させるだけで、案件データを書かない",
    "POST /refresh":
        "認証。リフレッシュトークン自体が資格情報で、ロールはこの後に確定する",
    "POST /accept":
        "招待の受諾。招待トークンが資格情報そのもので、受諾するまで組織のロールを持たない",
    "POST /support/chat":
        "製品の使い方を答える案内のチャット。案件・数量・設定の行を1つも書かず（会話の本文も残さない）、"
        "閲覧専用の利用者にも使い方の案内は要る。AI の費用は組織ごとの1日の回数上限"
        "（SUPPORT_CHAT_DAILY_LIMIT・support_chat/service.take_daily_slot）が別に抑える",
}

# ロールチェックとみなす呼び出し（依存・直接・ファイル内ヘルパー経由）
_ROLE_MARKERS = ("has_permission", "require_admin", "require_member_role")


def _scan_write_routes() -> dict[str, bool]:
    """{"METHOD /path": ロールチェックの有無}"""
    found: dict[str, bool] = {}
    api_dir = pathlib.Path(__file__).resolve().parents[1] / "src" / "api"
    for path in sorted(api_dir.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        # ファイル内でロールを見るヘルパー（例: ai_agent_api._require_member_role）
        helpers = {
            m.group(1)
            for m in re.finditer(
                r"\ndef (_\w+)\(([\s\S]*?)(?=\n(?:async )?def |\n@router|\Z)", src)
            if any(k in m.group(2) for k in _ROLE_MARKERS)
        }
        for m in re.finditer(
            r'@router\.(post|put|patch|delete)\("([^"]+)"[\s\S]{0,600}?'
            r'\n(?:async )?def (\w+)\(([\s\S]*?)(?=\n@router\.|\Z)', src
        ):
            key = f"{m.group(1).upper()} {m.group(2)}"
            body = m.group(4)
            guarded = (any(k in body for k in _ROLE_MARKERS)
                       or any(h + "(" in body for h in helpers))
            # 同名パスが複数ファイルにある場合は「どれかが守っていれば良い」にしない
            found[key] = found.get(key, True) and guarded
    return found


class TestWriteRoutesHaveRoleCheck:
    def test_every_write_route_checks_role(self):
        """書込ルートは全てロールを見る（除外は理由つきで明示したものだけ）"""
        routes = _scan_write_routes()
        assert routes, "書込ルートを1つも検出できていない（走査の正規表現が壊れた）"

        unguarded = sorted(k for k, ok in routes.items()
                           if not ok and k not in ROLE_EXEMPT)
        assert not unguarded, (
            "ロール権限チェックの無い書込ルートがあります（閲覧専用ユーザーが実行できます）:\n  "
            + "\n  ".join(unguarded)
            + "\n\n意図的に開くなら tests/test_write_role_coverage.py の ROLE_EXEMPT へ"
              "**理由を書いて**追加してください")

    def test_exempt_list_has_no_stale_entries(self):
        """除外表に実在しないルートを残さない（消したルートの除外理由が化石化する）"""
        routes = set(_scan_write_routes())
        stale = sorted(set(ROLE_EXEMPT) - routes)
        assert not stale, f"ROLE_EXEMPT に実在しないルートが残っています: {stale}"

    def test_exempt_entries_have_reasons(self):
        """除外には必ず理由を書く（空文字の除外はガードの付け忘れと同じ）"""
        empty = [k for k, why in ROLE_EXEMPT.items() if not why.strip()]
        assert not empty, f"理由の無い除外: {empty}"
