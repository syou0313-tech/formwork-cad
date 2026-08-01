"""型枠区分の自動判定（段階1-3・2026-08-01）

なぜ「部材型から機械的に決まるものだけ」なのか:
    型枠区分（打放/普通・基礎部/地上部/設備基礎）は単価が 1.3〜2 倍変わる金額直結の値。
    図面のどの記載で決まるかが確定していない区分を推測で埋めると、根拠の無い金額が
    そのまま見積に出て、しかも「AIが勝手に決めた」と気づけない。
    そこで部材型がそのまま部位を意味するもの（基礎・地中梁・ピット）だけを自動化し、
    それ以外は既定値のまま人間の判断へ残す。

打放（EXPOSED）を自動判定しない理由:
    「どの図面のどの記載を見れば打放と決まるか」が未確定（檀社長ヒアリング待ち）。
    判定根拠が無いので、ここでは formwork_type を一切触らない＝既定 NORMAL のまま。
    人間が部材表から一括変更する導線（PATCH /floors/{id}/members/bulk-update）で設定する。

人が変更した区分を戻さないこと:
    ここは「新しく登録する部材の初期値」だけを決める。既存部材の区分は書き換えない。
    AI 取込（replace）は確定済み・ロック済み部材を削除せず保持するので、
    人が直した区分を残すには **区分を変えた時点で is_confirmed を立てる**必要がある。
    その印は API 側（members.py の update_member / bulk_update_members）で立てる。
    印が無いと replace の DELETE 条件
    （is_locked=false かつ is_confirmed=false）に引っかかり、
    人が決めた区分が自動判定の既定値で作り直される＝黙って元へ戻る。

このサービスを通る経路（増やすときは全経路を確認すること）:
    - AI 取込: import_pipeline_service.run_import_pipeline
    - 手入力 : members.py の create_member / bulk_create_members
              （リクエストが区分を明示しない場合のみ。明示された値は尊重する）
    どちらか片方だけを通すと「同じ FND なのに取込由来と手入力由来で区分が違う」
    ＝同じ部材に別単価が当たる（location_type は内訳書の単価キーの一部）。
"""
from __future__ import annotations

from src.db.models import FormworkType, LocationType

# 部材型がそのまま「基礎部」を意味する型。
#   FND = 基礎 / FGB = 地中梁 / PIT = ピット
# いずれも地中の部位で、部材型を読んだ時点で部位区分が確定する（図面の読み取り不要）。
# 追加するときは「その部材型が常にその部位である」ことを図面で確認してから入れること。
FOUNDATION_MEMBER_TYPES: frozenset[str] = frozenset({"FND", "FGB", "PIT"})

# 自動判定できない場合の既定値。DB の server_default と同じ値を明示的に持つ
# （どちらか片方だけ変わると「取込だけ既定が違う」が起きるため、テストで固定する）
DEFAULT_LOCATION_TYPE = LocationType.ABOVE_GROUND

# 仕上げ区分の既定値。打放（EXPOSED）は判定根拠が未確定なので常にこの値で登録し、
# 人間が部材表から変更する。DB の server_default と一致させる
DEFAULT_FORMWORK_TYPE = FormworkType.NORMAL


class FormworkClassificationService:
    """型枠区分の機械判定（DB アクセス無し・純粋関数）"""

    @staticmethod
    def is_auto_classified(member_type: str | None) -> bool:
        """その部材型は自動判定の対象か（＝出所を「部材型」と記録してよいか）"""
        return bool(member_type) and member_type.strip().upper() in FOUNDATION_MEMBER_TYPES

    @staticmethod
    def location_type_for(member_type: str | None) -> LocationType:
        """部材型 → 部位区分。機械的に決まらない型は既定（地上部）を返す。"""
        if FormworkClassificationService.is_auto_classified(member_type):
            return LocationType.FOUNDATION
        return DEFAULT_LOCATION_TYPE

    @staticmethod
    def location_type_source(member_type: str | None) -> str:
        """区分の出所。人間が「この基礎部は何を根拠に入ったのか」を後から追えるようにする"""
        return "member_type" if FormworkClassificationService.is_auto_classified(member_type) else "default"
