"""手拾いの式と根拠画像を、数量の確定前に照合する。"""

import ast
import base64
import binascii
import math
import operator

from . import s1_page_roles as roles
from . import s3_lists as lists


def matches(formula, amount):
    """数量の算術だけを受け、式に書いた結果を確かめる。"""
    operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}

    def read(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            return operations[type(node.op)](read(node.left), read(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -read(node.operand)
        raise ValueError("数量の算術でない")

    if not isinstance(formula, str) or not formula.strip() or not lists._positive_number(amount):
        return False
    formula = roles.norm(formula).translate(str.maketrans({"×": "*", "÷": "/"}))
    try:
        expression = ast.parse(formula.strip(), mode="eval")
        return math.isclose(read(expression.body), amount)
    except (SyntaxError, ValueError, ArithmeticError, RecursionError):
        return False


def png_crop(image):
    if isinstance(image, str):
        try:
            image = base64.b64decode(image, validate=True)
        except (ValueError, binascii.Error):
            return False
    return isinstance(image, bytes) and image.startswith(b"\x89PNG\r\n\x1a\n")
