"""手拾いの式と根拠画像を、数量の確定前に照合する。"""

import ast
import base64
import binascii
import math
import operator

from . import s1_page_roles as roles
from . import s3_lists as lists


# 手拾い 1 件（部材 1 つ）の数量の上限。建物 1 棟の部材 1 件として明らかにあり得ない桁を止める。
# 寸法を mm のまま式に入れると ㎡ は 10^6 倍、m³ は 10^9 倍になる（3000×2000 → 6,000,000㎡）。
# これより大きい本当の値は、区画に分けて手拾いする（理由は decisions.tsv の L2 の行）。
MAX_PER_MEMBER = {"㎡": 5000, "m³": 5000}
TOO_LARGE = "桁が大きすぎます。寸法が mm のまま入っていないか確かめてください"


def too_large(amount, unit):
    """手拾い 1 件の数量が上限を超えるか。単位が分からない時は判定しない（別の確かめで止まる）。"""
    limit = MAX_PER_MEMBER.get(unit)
    return limit is not None and isinstance(amount, (int, float)) and amount > limit


def evaluate(formula):
    """数量の算術（数と＋－×÷・括弧）だけを読み、式の値を返す。読めない式は None。"""
    operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}

    def read(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            return operations[type(node.op)](read(node.left), read(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -read(node.operand)
        raise ValueError("数量の算術でない")

    if not isinstance(formula, str) or not formula.strip():
        return None
    formula = roles.norm(formula).translate(str.maketrans({"×": "*", "÷": "/"}))
    try:
        value = read(ast.parse(formula.strip(), mode="eval").body)
    except (SyntaxError, ValueError, ArithmeticError, RecursionError):
        return None
    return value if math.isfinite(value) else None


def matches(formula, amount):
    """数量の算術だけを受け、式に書いた結果を確かめる。"""
    if not lists._positive_number(amount):
        return False
    value = evaluate(formula)
    return value is not None and math.isclose(value, amount)


def png_crop(image):
    if isinstance(image, str):
        try:
            image = base64.b64decode(image, validate=True)
        except (ValueError, binascii.Error):
            return False
    return isinstance(image, bytes) and image.startswith(b"\x89PNG\r\n\x1a\n")
