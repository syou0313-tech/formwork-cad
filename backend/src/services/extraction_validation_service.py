"""AI応答の受け入れ検証ゲート（2026-07-30 import-trust WS-B）

背景（実測）:
- AIは「読めなかった」と言わず、空の答え（通り芯なし・寸法0.0）を成功として返す
- 旧実装は検証なしで受け入れ、replace の DELETE を通過してから内部エラーで落ちるか、
  矛盾したまま「AI解析完了」と表示していた（沈黙の3段: AI→システム→表示）

原則:
- ゲートは **DBに一切書く前**（スナップショット・DELETE・INSERT より前）に呼ぶ。
  却下＝顧客データ完全無傷、をパイプライン構造で保証する
- ハード却下は「明確な破綻」に限定し、判断が割れるものは要確認/警告で受理する
  （防御で業務を止めない。feedback_function_over_guards）
- 文言は error_codes に集約（コードで会話し、表示は日本語）
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from src.config import settings
from src.core.error_codes import user_message

logger = logging.getLogger(__name__)

# 通り芯を参照して配置される部材型（_resolve_beam_geometry の対象と同一）。
# 正典は import_pipeline_service 側に置き、取込がスキップする部材とゲートが数える
# 部材がズレないようにする（相互参照になるため関数内 import で受け取る）
def _grid_ref_types() -> tuple[str, ...]:
    from src.services.import_pipeline_service import GRID_REF_TYPES as _t
    return _t


@dataclass
class GateFinding:
    code: str          # error_codes.py のコード
    severity: str      # "reject" | "review" | "warning"
    message: str       # 日本語（error_codes で組立済み）
    detail: dict | None = None

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity,
                "message": self.message, "detail": self.detail}


@dataclass
class GateResult:
    verdict: str                       # "ACCEPT" | "ACCEPT_WITH_WARNINGS" | "NEEDS_REVIEW" | "REJECT"
    findings: list[GateFinding] = field(default_factory=list)
    members_data: list[dict] = field(default_factory=list)  # 重複除去等クレンジング後


class ExtractionValidationService:

    @staticmethod
    def validate(
        extraction_result: dict,
        x_coords: list[float],
        y_coords: list[float],
        x_map: dict[str, float] | None = None,
        y_map: dict[str, float] | None = None,
    ) -> GateResult:
        """AI抽出結果を受け入れ可能か判定する（純粋関数・DBに触らない）

        x_map/y_map: 通り芯ラベル×座標の対応表（WS-D）。ある場合は完全一致で
        参照を判定し、無い場合はレガシー添字解決で判定する（取込側と同一規則）
        """
        findings: list[GateFinding] = []
        members = list(extraction_result.get("members") or [])
        dims = extraction_result.get("building_dimensions") or {}

        # --- ページ種別の自己申告（WS-D でプロンプトに追加。存在する場合のみ判定） ---
        page_type = extraction_result.get("page_type")
        if page_type and page_type not in ("FLOOR_PLAN", "PLAN"):
            findings.append(GateFinding(
                code="E_PAGE_NOT_PLAN", severity="reject",
                message=user_message("E_PAGE_NOT_PLAN", page_type=page_type),
                detail={"page_type": page_type,
                        "reason": extraction_result.get("page_type_reason")},
            ))

        # --- 部材0件 ---
        if not members:
            findings.append(GateFinding(
                code="E_NO_MEMBERS", severity="reject",
                message=user_message("E_NO_MEMBERS"),
            ))

        # --- 建物寸法 ---
        width = dims.get("width")
        depth = dims.get("depth")
        if members and (not width or not depth or float(width) <= 0 or float(depth) <= 0):
            findings.append(GateFinding(
                code="E_DIM_ZERO", severity="reject",
                message=user_message("E_DIM_ZERO"),
                detail={"width": width, "depth": depth},
            ))

        # --- 通り芯と参照整合 ---
        grids_present = (len(x_coords) > 1 or len(y_coords) > 1
                         or bool(x_map) or bool(y_map))
        ref_beams = [m for m in members
                     if m.get("type") in _grid_ref_types()
                     and (m.get("from_grid") or m.get("to_grid"))]
        if not grids_present:
            if ref_beams:
                # 梁が通り芯を参照するのに通り芯が読めていない＝配置が決められない
                findings.append(GateFinding(
                    code="E_GRID_NONE", severity="reject",
                    message=user_message("E_GRID_NONE"),
                    detail={"referencing_beams": [m.get("name") for m in ref_beams]},
                ))
            elif members:
                findings.append(GateFinding(
                    code="W_GRID_NONE", severity="warning",
                    message=user_message("W_GRID_NONE"),
                ))
        elif ref_beams:
            unresolved = ExtractionValidationService._unresolved_grid_refs(
                ref_beams, x_coords, y_coords, x_map, y_map)
            # 率は「参照が1つでも解決できない部材」の割合（分子・分母とも部材単位。
            # ラベル数で数えると from/to 両方不明の梁が2重計上され率が1を超え得る）
            unresolved_members = {name for name, _ in unresolved}
            ratio = len(unresolved_members) / len(ref_beams)
            if ratio > settings.IMPORT_GRID_UNRESOLVED_RATIO:
                labels = sorted({lbl for _, lbl in unresolved})
                findings.append(GateFinding(
                    code="E_GRID_RANGE", severity="reject",
                    message=user_message("E_GRID_RANGE", labels="・".join(labels)),
                    detail={"unresolved": [{"member": n, "label": l} for n, l in unresolved],
                            "ratio": round(ratio, 3)},
                ))
            elif unresolved_members:
                findings.append(GateFinding(
                    code="W_GRID_REF_PARTIAL", severity="review",
                    message=user_message("W_GRID_REF_PARTIAL", count=len(unresolved_members)),
                    detail={"unresolved": [{"member": n, "label": l} for n, l in unresolved]},
                ))

        # --- 柱0本（伏図で柱ゼロは拾い漏れの兆候。壁式構造もあるため却下はしない） ---
        if members and not any(m.get("type") == "COL" for m in members):
            findings.append(GateFinding(
                code="W_NO_COLUMNS", severity="review",
                message=user_message("W_NO_COLUMNS"),
            ))

        # --- 同一位置重複の除去（2件目以降を落とす） ---
        cleaned: list[dict] = []
        seen: set[tuple] = set()
        dropped: list[str] = []
        for m in members:
            key = (
                m.get("type"), m.get("name"),
                round(float(m.get("relative_x") or 0.0), 3),
                round(float(m.get("relative_y") or 0.0), 3),
            )
            if key in seen:
                dropped.append(str(m.get("name")))
                continue
            seen.add(key)
            cleaned.append(m)
        if dropped:
            findings.append(GateFinding(
                code="W_DUP_MEMBER", severity="warning",
                message=user_message("W_DUP_MEMBER", count=len(dropped), names="・".join(dropped)),
                detail={"dropped": dropped},
            ))

        # --- モデルフォールバックの伝搬（WS-A: pro 不可で flash 解析した事実を人間に届ける） ---
        if extraction_result.get("model_fallback"):
            findings.append(GateFinding(
                code="W_MODEL_FALLBACK", severity="warning",
                message=user_message("W_MODEL_FALLBACK"),
                detail={"model_used": extraction_result.get("model_used")},
            ))

        # --- 判定 ---
        if any(f.severity == "reject" for f in findings):
            verdict = "REJECT"
        elif any(f.severity == "review" for f in findings):
            verdict = "NEEDS_REVIEW"
        elif findings:
            verdict = "ACCEPT_WITH_WARNINGS"
        else:
            verdict = "ACCEPT"

        return GateResult(verdict=verdict, findings=findings, members_data=cleaned)

    @staticmethod
    def _unresolved_grid_refs(
        ref_beams: list[dict],
        x_coords: list[float],
        y_coords: list[float],
        x_map: dict[str, float] | None = None,
        y_map: dict[str, float] | None = None,
    ) -> list[tuple[str, str]]:
        """解決できない通り芯参照 (部材名, ラベル) を列挙する。

        判定は _resolve_beam_geometry と同一規則（同じ部材が取込側で
        スキップされるものだけを数える）。import_pipeline_service とは
        相互参照になるため関数内 import（モジュール循環の回避）
        """
        from src.services.import_pipeline_service import ImportPipelineService

        unresolved: list[tuple[str, str]] = []
        for m in ref_beams:
            direction = m.get("direction")
            if direction == "X":
                coords, grid_map = x_coords, x_map
            elif direction == "Y":
                coords, grid_map = y_coords, y_map
            else:
                # 方向不明は配置不能＝未解決として数える
                unresolved.append((str(m.get("name")), str(m.get("from_grid") or m.get("to_grid"))))
                continue
            for label in (m.get("from_grid"), m.get("to_grid")):
                if not label:
                    continue
                pos = ImportPipelineService._resolve_grid_position(label, grid_map, coords)
                if pos is None:
                    unresolved.append((str(m.get("name")), str(label)))
        return unresolved
