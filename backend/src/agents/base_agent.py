# 翔理論: AIエージェント基底クラス
# 全部材エージェントの共通基盤

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional
from uuid import UUID

import google.generativeai as genai

from src.config import settings

logger = logging.getLogger(__name__)


class AgentPhase(Enum):
    """エージェント処理フェーズ"""
    PHASE_1_SYMBOLS = "記号・凡例・通り芯"
    PHASE_2_GEOMETRY = "部材形状抽出"
    PHASE_3_AUDIT = "監査・ネガティブチェック"


class ConfidenceLevel(Enum):
    """確信度レベル"""
    HIGH = "high"      # 90%以上: 自動確定
    MEDIUM = "medium"  # 70-90%: 要確認フラグ
    LOW = "low"        # 70%未満: 人間レビュー必須


@dataclass
class DetectedMember:
    """検出された部材"""
    label: str                           # 記号 (例: C1, G1, W1)
    member_type: str                     # 部材タイプ (COL, GIR, BEM, WAL, etc.)
    center: tuple[float, float]          # 中心座標 (px)
    geometry: list[tuple[float, float]]  # 形状座標 (px)
    width_mm: float = 0.0                # 幅 (mm)
    depth_mm: float = 0.0                # 奥行 (mm)
    height_mm: float = 0.0               # 高さ (mm)
    confidence: float = 0.0              # 確信度 (0-1)
    parent_id: Optional[str] = None      # 親部材ID (開口の場合)
    warnings: list[str] = field(default_factory=list)
    raw_response: Optional[str] = None   # AI生の応答
    # 通り芯参照（梁・地中梁の配置に必須）
    from_grid: Optional[str] = None      # 始点通り芯 (例: "①", "A")
    to_grid: Optional[str] = None        # 終点通り芯 (例: "③", "C")
    grid_location: Optional[str] = None  # 点部材の通り芯位置 (例: "①-A")
    direction: Optional[str] = None      # 梁方向 ("X" or "Y")
    length_mm: float = 0.0              # 梁スパン長 (mm)
    thickness_mm: float = 0.0           # 壁・パラペット厚 (mm)


@dataclass
class AgentResult:
    """エージェント処理結果"""
    agent_name: str
    phase: AgentPhase
    members: list[DetectedMember] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    processing_time_ms: float = 0.0
    token_usage: int = 0


class BaseAgent(ABC):
    """
    翔理論: 部材エージェント基底クラス
    
    全エージェントはこのクラスを継承し、
    専門分野に特化した処理を実装する。
    """
    
    # サブクラスでオーバーライド
    AGENT_NAME: str = "BaseAgent"
    MEMBER_TYPE: str = "UNK"
    PHASE: AgentPhase = AgentPhase.PHASE_2_GEOMETRY
    

    def __init__(self):
        """Gemini API を初期化"""
        genai.configure(api_key=settings.GEMINI_API_KEY)
        self.model = genai.GenerativeModel("gemini-1.5-pro")

        self.vision_model = genai.GenerativeModel("gemini-1.5-pro-vision")
        logger.info(f"Initialized {self.AGENT_NAME}")
    
    @abstractmethod
    def get_system_prompt(self) -> str:
        """
        翔理論: 部材固有のシステムプロンプトを返す
        サブクラスで必ず実装すること
        """
        pass
    
    @abstractmethod
    def get_extraction_prompt(self, context: dict) -> str:
        """
        翔理論: 抽出用プロンプトを返す
        context には凡例情報、通り芯情報などが含まれる
        """
        pass
    
    def get_negative_check_prompt(self) -> str:
        """
        翔理論: ネガティブチェック用プロンプト
        「何がないか」を検出するための問いかけ
        """
        return f"""
        あなたは積算の鬼です。{self.AGENT_NAME}として、
        以下の観点から「漏れ」がないかチェックしてください。
        
        1. 通り芯交点に{self.MEMBER_TYPE}があるべき場所に欠けているものはないか
        2. 連番（例: C1, C2, C3...）に欠番はないか
        3. 凡例に記載されているが図面上に見当たらない記号はないか
        4. 寸法が凡例と異なるものはないか
        
        検出した漏れ・矛盾をリストアップしてください。
        """
    
    async def analyze_image(
        self, 
        image_path: str, 
        context: Optional[dict] = None
    ) -> AgentResult:
        """
        翔理論: 図面画像を解析して部材を検出
        
        Args:
            image_path: 図面画像のパス
            context: 凡例、通り芯などのコンテキスト情報
        
        Returns:
            AgentResult: 検出結果
        """
        import time
        start_time = time.time()
        
        context = context or {}
        result = AgentResult(
            agent_name=self.AGENT_NAME,
            phase=self.PHASE
        )
        
        try:
            # 画像読み込み
            with open(image_path, "rb") as f:
                image_data = f.read()
            
            # プロンプト構築
            system_prompt = self.get_system_prompt()
            extraction_prompt = self.get_extraction_prompt(context)
            
            full_prompt = f"""
{system_prompt}

---

# ニューロ・シンボリック推論プロトコル（必須）

あなたは回答を生成する前に、必ず以下の5段階思考プロセスを実行しなければならない。
各ステップの出力を明示的に記述すること。

## STEP 1: 前提確認 (Grounding)
参照すべき積算基準の条文を特定し、適用範囲を確認せよ。
- 公共建築数量積算基準のどの節が適用されるか
- 0.5㎡ルール、勝ち負けルールの該当箇所

## STEP 2: 観察 (Observation) - V-CoT強化版
図面から読み取れる事実のみを列挙せよ。推測は禁止。

### 2-1. グリッドの特定
- 水平・垂直の通り芯（グリッド線）を見つける
- それらの交差点を「構造的ノード」として定義

### 2-2. 線の太さの分析（Line Weight Analysis）
- 寸法線やハッチングなどの細い線と、構造部材の断面を表す太い線を区別
- 太い線で描かれた閉じた形状に注目

### 2-3. 交差点の走査
- 各グリッド交差点において、どのような幾何学的形状が存在するか記述
  （例：「黒塗りの正方形」「L字型の枠」「空白」）
- まだ分類はしないこと

### 2-4. 接続性の確認
- 各形状に対して、梁（点線や実線）が接続しているかを確認
- 梁がその形状で終端している場合、それは支持材である可能性が高い

### 2-5. 記号の検出（補助的）
- 記号: [読み取った記号リスト]
- 寸法: [読み取った寸法リスト]
- 不明点: [読み取れなかった項目 → MISSING_DATA]

## STEP 3: 論理展開 (Reasoning)
なぜその計算式を選択したか、部材間の勝ち負け判断を含めて記述せよ。
- 判断根拠を言語化
- 計算はまだ行わない

## STEP 4: 自己批判 (Self-Critique)
上記の論理展開に抜け穴がないか批判的に検証せよ。
- 0.5㎡ルールの見落としはないか
- 勝ち負けの逆転はないか
- 連番の欠番はないか

## STEP 5: 最終回答 (Final Answer)
検証済みのロジックに基づき、JSON形式で出力せよ。

---

# MISSING_DATA プロトコル（絶対規約）

図面から必要な情報が読み取れない、または曖昧である場合：
- 推測で数値を埋めてはならない
- 必ず "MISSING_DATA" フラグを立てよ
- 不足している情報の種類を具体的に報告せよ

例:
{{
    "label": "C1",
    "width_mm": "MISSING_DATA",
    "missing_reason": "寸法表記が不鮮明で読み取れない"
}}

---

{extraction_prompt}

---

# 形状ベースフォールバックプロトコル【v2.0 翔理論強化】

**記号が読み取れない場合でも、以下の手順で部材を検出せよ**

## フォールバック実行条件
- 記号検出（Phase 2）で検出数が少ない場合
- 低解像度画像で文字認識が困難な場合
- 記号がそもそも図面に記載されていない場合

## フォールバック手法

### 1. 通り芯交点推論（柱・梁に適用）
FOR 各通り芯交点:
    1. 交点座標を取得
    2. 半径500mm以内に閉じた矩形を探索
    3. 矩形発見 → 柱候補として登録
    4. 交点を結ぶ細長い矩形 → 大梁候補

### 2. 形状パターン認識（壁・スラブに適用）
壁の形状パターン:
    - 平行な2本の線（間隔100-300mm）
    - アスペクト比 > 5:1（細長い矩形）

スラブの形状パターン:
    - 梁で囲まれた閉じた領域
    - ハッチングまたは塗りつぶし

### 3. 構造的推論（全部材に適用）
ラーメン構造の場合:
    - 通り芯交点に柱があるはず
    - 通り芯上に大梁があるはず
    - 柱がある場所に梁がないのは異常 → WARNING

壁式構造の場合:
    - 外周に壁があるはず
    - 開口部の周囲に壁があるはず

### 4. フォールバック時のラベル付与
記号が読めない場合のラベル命名規則:
    - 柱: "C?-1", "C?-2", ...
    - 梁: "G?-1", "B?-1", ...
    - 壁: "W?-1" または "雑壁-1", ...
    
confidence を 0.6 に設定し WARNING を付与

### 5. 確信度調整
フォールバック検出時の確信度:
    - 形状パターン一致 + 構造的に妥当: 0.7
    - 形状パターンのみ: 0.6
    - 構造的推論のみ: 0.5
    - 不確実: 0.4 → WARNING「人間レビュー推奨」

---

# 出力形式（JSON厳守）

```json
{{
    "reasoning": {{
        "step1_grounding": "適用基準の確認結果",
        "step2_observation": "観察した事実のリスト",
        "step3_reasoning": "論理展開の説明",
        "step4_critique": "自己批判の結果",
        "missing_data": ["不足情報1", "不足情報2"]
    }},
    "members": [
        {{
            "label": "記号",
            "center": [x, y],
            "geometry": [[x1,y1], [x2,y2], ...],
            "width_mm": 幅または"MISSING_DATA",
            "depth_mm": 奥行または"MISSING_DATA",
            "height_mm": 高さ,
            "confidence": 0.0-1.0,
            "missing_reason": "null または理由"
        }}
    ],
    "warnings": ["警告1", "警告2"],
    "errors": ["エラー1"],
    "needs_human_review": true/false
}}
```
"""

            
            # Gemini Vision API 呼び出し
            response = self.model.generate_content([
                full_prompt,
                {"mime_type": "image/png", "data": image_data}
            ])
            
            # 結果パース
            result = self._parse_response(response.text, result)
            result.token_usage = response.usage_metadata.total_token_count
            
        except Exception as e:
            logger.error(f"{self.AGENT_NAME} analysis failed: {e}")
            result.errors.append(f"解析エラー: {str(e)}")
        
        result.processing_time_ms = (time.time() - start_time) * 1000
        return result
    
    def _parse_response(self, response_text: str, result: AgentResult) -> AgentResult:
        """AI応答をパースしてAgentResultに変換"""
        import json
        import re
        
        try:
            # JSON部分を抽出
            json_match = re.search(r'\{[\s\S]*\}', response_text)
            if json_match:
                data = json.loads(json_match.group())
                
                for m in data.get("members", []):
                    member = DetectedMember(
                        label=m.get("label", "?"),
                        member_type=self.MEMBER_TYPE,
                        center=tuple(m.get("center", [0, 0])),
                        geometry=[tuple(p) for p in m.get("geometry", [])],
                        width_mm=m.get("width_mm", 0),
                        depth_mm=m.get("depth_mm", 0),
                        height_mm=m.get("height_mm", 0),
                        confidence=m.get("confidence", 0),
                        parent_id=m.get("parent_id") or m.get("parent_wall_id") or m.get("parent_column"),
                        raw_response=response_text,
                        from_grid=m.get("from_grid"),
                        to_grid=m.get("to_grid"),
                        grid_location=m.get("grid_location"),
                        direction=m.get("direction"),
                        length_mm=m.get("length_mm", 0),
                        thickness_mm=m.get("thickness_mm", 0),
                    )
                    result.members.append(member)
                
                result.warnings.extend(data.get("warnings", []))
                result.errors.extend(data.get("errors", []))
        
        except json.JSONDecodeError as e:
            result.errors.append(f"JSON解析エラー: {e}")
            result.warnings.append(f"生応答: {response_text[:200]}")
        
        return result
    
    def classify_confidence(self, confidence: float) -> ConfidenceLevel:
        """確信度をレベルに分類"""
        if confidence >= 0.9:
            return ConfidenceLevel.HIGH
        elif confidence >= 0.7:
            return ConfidenceLevel.MEDIUM
        else:
            return ConfidenceLevel.LOW
