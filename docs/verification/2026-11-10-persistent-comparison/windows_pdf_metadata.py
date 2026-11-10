"""Existing Windows pypdf bridge, synthetic proof only; no files/network read.
Input is bounded base64 PDF on stdin, output metadata bound to PDF SHA256.
"""
import base64
import hashlib
import io
import json
import sys
from decimal import Decimal
import pypdf

MAX_INPUT = 2 * 1024 * 1024


def extract(data):
    if not data or len(data)>MAX_INPUT:
        raise ValueError("synthetic input size limit")
    reader=pypdf.PdfReader(io.BytesIO(data),strict=True)
    if reader.is_encrypted or len(reader.pages)!=1:
        raise ValueError("one unencrypted page required")
    page=reader.pages[0]
    if Decimal(str(page.user_unit))!=1:
        raise ValueError("UserUnit other than 1 is unsupported")
    media=[str(x) for x in page.mediabox]
    crop=[str(x) for x in page.cropbox]
    m=list(map(Decimal,media));c=list(map(Decimal,crop))
    if not(m[0]<=c[0]<c[2]<=m[2] and m[1]<=c[1]<c[3]<=m[3]):
        raise ValueError("CropBox outside MediaBox is unsupported")
    rotation=page.rotation
    if rotation not in (0,90,180,270):
        raise ValueError("unsupported rotation")
    return {"source_sha256":hashlib.sha256(data).hexdigest(),"page_index":0,"page_count":1,
            "crop_box_pt_decimal":crop,"media_box_pt_decimal":media,"rotation":rotation,"user_unit":"1",
            "parser":"pypdf","parser_version":pypdf.__version__,
            "precision":"pypdf numeric representation, not arbitrary token-exact decimal proof"}


if __name__=='__main__':
    encoded=sys.stdin.buffer.read((MAX_INPUT*4//3)+9)
    if len(encoded)>(MAX_INPUT*4//3)+4:
        raise ValueError("encoded input size limit")
    print(json.dumps(extract(base64.b64decode(encoded,validate=True))))
