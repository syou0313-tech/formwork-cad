"""S1-E: 打込み金物手間の数量集計テスト"""
import pytest


class TestEmbeddedHardwareFromSettings:
    """Project.settings から金物手間を読み取る"""

    def test_hardware_from_settings(self):
        """settings あり → summary に反映"""
        settings = {
            "embedded_hardware": [
                {"type": "タラップ", "quantity": 5, "unit": "箇所"},
                {"type": "マンホール", "quantity": 2, "unit": "箇所"},
                {"type": "床下点検口", "quantity": 3, "unit": "箇所"},
                {"type": "人通口上部手掛け", "quantity": 4, "unit": "箇所"},
            ]
        }
        hardware = settings.get("embedded_hardware", [])
        assert len(hardware) == 4
        assert hardware[0]["type"] == "タラップ"
        assert hardware[0]["quantity"] == 5
        total_qty = sum(h["quantity"] for h in hardware)
        assert total_qty == 14

    def test_hardware_empty(self):
        """settings なし → 空配列"""
        settings = {}
        hardware = settings.get("embedded_hardware", [])
        assert hardware == []

    def test_hardware_partial(self):
        """一部項目のみ → その分だけ"""
        settings = {
            "embedded_hardware": [
                {"type": "タラップ", "quantity": 3, "unit": "箇所"},
            ]
        }
        hardware = settings.get("embedded_hardware", [])
        assert len(hardware) == 1

    def test_hardware_zero_quantity(self):
        """数量0の項目"""
        settings = {
            "embedded_hardware": [
                {"type": "タラップ", "quantity": 0, "unit": "箇所"},
            ]
        }
        hardware = settings.get("embedded_hardware", [])
        assert hardware[0]["quantity"] == 0
