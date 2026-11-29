"""底受けの実面積。契約総量へ加算しない保存用内訳。"""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BottomFormwork(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    version: Literal[1] = 1
    source: Literal["geometry_b", "formula_a"]
    basis: Literal["physical_before_safety_factor"] = "physical_before_safety_factor"
    gross_area_m2: float = Field(default=0, ge=0)
    contact_deduction_m2: float = Field(default=0, ge=0)
    opening_deduction_m2: float = Field(default=0, ge=0)
    excluded_area_m2: float = Field(default=0, ge=0)
    net_area_m2: float | None = Field(default=None, ge=0)
    status: Literal["complete", "excluded", "unavailable"]
    reason_codes: list[str] = Field(default_factory=list)
    calculation_run: str

    @model_validator(mode="after")
    def validate_totals(self) -> "BottomFormwork":
        if self.status == "unavailable":
            if self.net_area_m2 is not None:
                raise ValueError("unavailable quantity must be null")
        elif self.net_area_m2 is None or abs(
            self.gross_area_m2 - self.contact_deduction_m2
            - self.opening_deduction_m2 - self.net_area_m2
        ) > 1e-8:
            raise ValueError("bottom area components do not match")
        return self


class BottomFormworkRow(BaseModel):
    member_id: str
    member_name: str
    member_type: str
    floor_id: str
    floor_name: str
    bottom_formwork: BottomFormwork
    # 仮の値（見送りの理由が残る部材を今の値で計算した。確定ではない・2026-11-29 板 T-X0）
    provisional: bool = False
    # 拾う工区（板 T-K0）: inside・straddle・unplaced（工区の決めごとが無い案件は None）。またぐ部材は拾う側の底面の面積
    work_zone: str | None = None
    zone_net_area_m2: float | None = None


class BottomFormworkSummary(BaseModel):
    known_area_m2: float
    total_area_m2: float | None
    unavailable_count: int
    member_count: int
    provisional_count: int = 0


class BottomFormworkFloor(BottomFormworkSummary):
    floor_id: str
    floor_name: str


class BottomFormworkResponse(BaseModel):
    project_id: str
    rows: list[BottomFormworkRow]
    summary: BottomFormworkSummary
    by_floor: list[BottomFormworkFloor]
    stale_warning: dict | None = None
    drawing_coverage: dict | None = None
    # 拾う工区の扱い（範囲外の部材の数を含む・工区の決めごとが無い案件は None）
    work_zone: dict | None = None


def bottom_formwork(
    source: Literal["geometry_b", "formula_a"],
    gross: float = 0,
    contact: float = 0,
    opening: float = 0,
    excluded: float = 0,
    reason: str | None = None,
    unavailable: str | None = None,
) -> dict:
    """除外面はgrossへ含めず、控除は残面積までに制限する。"""
    contact = min(max(contact, 0), gross)
    opening = min(max(opening, 0), gross - contact)
    return BottomFormwork(
        source=source, gross_area_m2=gross,
        contact_deduction_m2=contact, opening_deduction_m2=opening,
        excluded_area_m2=excluded,
        net_area_m2=None if unavailable else max(gross - contact - opening, 0),
        status="unavailable" if unavailable else ("excluded" if reason else "complete"),
        reason_codes=[unavailable or reason] if unavailable or reason else [],
        calculation_run=datetime.now(timezone.utc).isoformat(),
    ).model_dump()
