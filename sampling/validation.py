"""帧 JSON 解析与形状校验。

UTF-8 解码与 JSON 解析在整帧闭合后进行，因此半字符/半转义切分不会影响
解析结果；非法编码、非法 JSON、非对象、字段形状错都归为非法帧。
"""

import json

from .errors import FramingError
from .legacy import validate_rules_shape
from .types import is_int, is_positive_int

START = "start"
CANDIDATE = "candidate"
END = "end"
_KNOWN_TYPES = frozenset((START, CANDIDATE, END))


def parse_payload(payload):
    """把帧原文（不含两端标记）解析为 JSON 对象，非法时抛 FramingError。"""
    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise FramingError("illegal_frame") from exc
    try:
        # 禁止 NaN/Infinity 等非标准 JSON 字面量
        value = json.loads(text, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise FramingError("illegal_frame") from exc
    if not isinstance(value, dict):
        raise FramingError("illegal_frame")
    frame_type = value.get("type")
    if frame_type not in _KNOWN_TYPES:
        raise FramingError("illegal_frame")
    return value


def _reject_constant(value):
    raise ValueError("non-standard JSON constant")


def _require_int(obj, key, positive=False):
    value = obj.get(key)
    if positive:
        if not is_positive_int(value):
            raise FramingError("illegal_frame")
    elif not is_int(value):
        raise FramingError("illegal_frame")
    return value


def _require_name(obj):
    value = obj.get("name")
    if not isinstance(value, str) or not value:
        raise FramingError("illegal_frame")
    return value


def validate(value):
    """按帧类型做形状校验，返回规范化后的帧字典；形状错抛 FramingError。"""
    frame_type = value["type"]

    if frame_type == START:
        batch_id = _require_int(value, "batch_id", positive=True)
        base_version = _require_int(value, "base_version", positive=False)
        rules = value.get("rules")
        # 规则形状在开始帧即校验，形状错按非法帧在本帧起始字节拒绝
        try:
            validate_rules_shape(rules)
        except (ValueError, TypeError) as exc:
            raise FramingError("illegal_frame") from exc
        return {
            "type": START,
            "batch_id": batch_id,
            "base_version": base_version,
            "rules": rules,
        }

    if frame_type == CANDIDATE:
        batch_id = _require_int(value, "batch_id", positive=True)
        name = _require_name(value)
        revision = _require_int(value, "revision", positive=True)
        has_content = "content" in value
        has_withdraw = "withdraw" in value
        if has_content == has_withdraw:
            # 完整候选内容与撤回必须二选一
            raise FramingError("illegal_frame")
        if has_withdraw:
            if value["withdraw"] is not True:
                raise FramingError("illegal_frame")
            return {
                "type": CANDIDATE,
                "batch_id": batch_id,
                "name": name,
                "revision": revision,
                "withdraw": True,
            }
        content = value["content"]
        if not isinstance(content, dict) or content.get("name") != name:
            raise FramingError("illegal_frame")
        # 完整内容的内部形状由旧入口在关批时最终校验，这里先要求关键键存在
        if not isinstance(content.get("group"), str) or not content["group"]:
            raise FramingError("illegal_frame")
        if not isinstance(content.get("features"), list) or not content["features"]:
            raise FramingError("illegal_frame")
        if any(not is_int(item) for item in content["features"]):
            raise FramingError("illegal_frame")
        if "quality" in content and not is_positive_int(content["quality"]):
            raise FramingError("illegal_frame")
        return {
            "type": CANDIDATE,
            "batch_id": batch_id,
            "name": name,
            "revision": revision,
            "content": content,
        }

    # END
    batch_id = _require_int(value, "batch_id", positive=True)
    member_count = _require_int(value, "member_count", positive=False)
    if member_count < 0:
        raise FramingError("illegal_frame")
    return {
        "type": END,
        "batch_id": batch_id,
        "member_count": member_count,
    }
