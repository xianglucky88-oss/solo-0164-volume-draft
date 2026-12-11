"""同版送标服务：规范序列化、哈希与精确有理数工具。

所有跨站/跨端传递的资料都以 JSON 字典表示；哈希与去重基于
``canonical_dumps`` 的确定性字节串，与键顺序、空白和外层包装无关。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from fractions import Fraction
from typing import Any


def canonical_dumps(obj: Any) -> str:
    """返回确定性的规范 JSON 文本（键排序、无多余空白、禁止 NaN/Inf）。"""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_hash(obj: Any) -> str:
    """返回规范对象的 SHA-256 十六进制摘要。"""
    return hashlib.sha256(canonical_dumps(obj).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_iso(value: str | None) -> datetime | None:
    """解析 ISO-8601 时间；朴素时间按 UTC 处理。"""
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("invalid ISO-8601 timestamp")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def as_utc(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    parsed = parse_iso(value)
    assert parsed is not None
    return parsed


def ratio_parts(value: Fraction | int, denominator: int | None = None) -> dict[str, int | str]:
    """把精确倍率序列化为约分后的 ``{num, den, text}``。"""
    if isinstance(value, Fraction):
        fraction = value
    elif denominator is None:
        fraction = Fraction(int(value), 1)
    else:
        fraction = Fraction(int(value), int(denominator))
    return {"num": fraction.numerator, "den": fraction.denominator, "text": f"{fraction.numerator}/{fraction.denominator}"}


def parse_ratio(value: Any) -> Fraction:
    """宽容地把报告中的倍率表示解析回 Fraction。

    支持 ``{"num": n, "den": d}``、``"n/d"``、``"n"`` 以及 int。
    浮点倍率一律拒绝——本服务只产出精确倍率。
    """
    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool):
        raise ValueError("ratio must not be boolean")
    if isinstance(value, int):
        return Fraction(value, 1)
    if isinstance(value, float):
        raise ValueError("floating-point ratios are not exact")
    if isinstance(value, dict):
        if "num" in value and "den" in value:
            num, den = value["num"], value["den"]
            if isinstance(num, bool) or isinstance(den, bool) or not isinstance(num, int) or not isinstance(den, int):
                raise ValueError("ratio parts must be integers")
            if den == 0:
                raise ValueError("ratio denominator is zero")
            return Fraction(num, den)
        if "text" in value:
            return parse_ratio(value["text"])
    if isinstance(value, str):
        text = value.strip()
        if "/" in text:
            left, right = text.split("/", 1)
            return Fraction(int(left.strip()), int(right.strip()))
        return Fraction(int(text), 1)
    raise ValueError(f"unrecognized exact ratio: {value!r}")


def as_int_score(value: Any) -> int:
    """读取整数行列式分值，接受裸 int 或 ``{"value": n}`` 包装。"""
    if isinstance(value, dict):
        if "value" not in value:
            raise ValueError("score object missing value")
        value = value["value"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("score must be an integer")
    return value
