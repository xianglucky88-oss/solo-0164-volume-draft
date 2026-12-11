"""与旧选样入口（volumedraft）的适配层。

确认后的名单必须能“直接进入旧选样入口”：成员逐字转成
:class:`volumedraft.Candidate`，规则转成 :class:`volumedraft.Policy`，
再交给 :func:`volumedraft.prepare` 与 :func:`volumedraft.solve`。
任何转换或可行性失败都意味着关批校验不通过。
"""

from volumedraft import Candidate, Policy, Quota, prepare, solve

from .types import is_int, is_positive_int


def _as_quota(spec):
    if not isinstance(spec, dict):
        raise ValueError("quota must be an object")
    group = spec.get("group")
    minimum = spec.get("minimum")
    maximum = spec.get("maximum")
    if not isinstance(group, str) or not group:
        raise ValueError("quota group must be a nonempty string")
    if not is_int(minimum) or not is_int(maximum):
        raise ValueError("quota bounds must be integers")
    return Quota(group, minimum, maximum)


def validate_rules_shape(rules):
    """开始帧处的规则形状校验（不依赖名单，失败抛 ValueError）。

    旧入口特有的可行性语义仍在关批时由 build_policy/prepare 复核。
    """
    if not isinstance(rules, dict):
        raise ValueError("rules must be an object")
    size = rules.get("sample_size")
    if not is_positive_int(size):
        raise ValueError("sample_size must be a positive integer")
    ridge = rules.get("ridge", 1)
    if not is_positive_int(ridge):
        raise ValueError("ridge must be a positive integer")

    quota_specs = rules.get("quotas", [])
    if not isinstance(quota_specs, list):
        raise ValueError("quotas must be a list")
    groups = set()
    for spec in quota_specs:
        quota = _as_quota(spec)
        if quota.group in groups:
            raise ValueError("duplicate group quota")
        groups.add(quota.group)

    required = rules.get("required", [])
    excluded = rules.get("excluded", [])
    if not isinstance(required, list) or not isinstance(excluded, list):
        raise ValueError("required and excluded must be lists")
    if any(not isinstance(name, str) or not name for name in required):
        raise ValueError("required names must be nonempty strings")
    if any(not isinstance(name, str) or not name for name in excluded):
        raise ValueError("excluded names must be nonempty strings")
    if len(set(required)) != len(required) or len(set(excluded)) != len(excluded):
        raise ValueError("duplicate names in required or excluded")
    if set(required) & set(excluded):
        raise ValueError("required and excluded overlap")
    return True


def build_policy(rules):
    """把开始帧携带的规则对象转成旧入口的 Policy（失败抛 ValueError）。"""
    validate_rules_shape(rules)
    size = rules["sample_size"]
    ridge = rules.get("ridge", 1)
    quotas = tuple(_as_quota(item) for item in rules.get("quotas", []))
    return Policy(size, ridge=ridge, quotas=quotas,
                  required=frozenset(rules.get("required", [])),
                  excluded=frozenset(rules.get("excluded", [])))


def build_candidate(member):
    """把完整候选内容转成旧入口的 Candidate（失败抛 ValueError）。"""
    if not isinstance(member, dict):
        raise ValueError("member must be an object")
    name = member.get("name")
    group = member.get("group")
    features = member.get("features")
    quality = member.get("quality", 1)
    if not isinstance(name, str) or not name:
        raise ValueError("member name must be a nonempty string")
    if not isinstance(group, str) or not group:
        raise ValueError("member group must be a nonempty string")
    if not isinstance(features, list) or not features:
        raise ValueError("features must be a nonempty list")
    if any(not is_int(value) for value in features):
        raise ValueError("features must be integers")
    if not is_positive_int(quality):
        raise ValueError("quality must be a positive integer")
    return Candidate(name, group, tuple(features), quality)


def run_legacy_entry(members, rules, node_budget=20_000):
    """完整走一遍旧选样入口，返回 (candidates, policy, result_dict)。

    名单先经旧入口构造与可行性校验（prepare），再执行选样（solve）。
    任何一步失败都向上抛 ValueError，由关批流程按规则拒绝处理。
    """
    candidates = tuple(build_candidate(member) for member in members)
    policy = build_policy(rules)
    batch = prepare(candidates, policy)
    result = solve(batch, node_budget=node_budget)
    result_dict = {
        "names": list(result.names),
        "value": result.value,
        "status": result.status,
        "visited": result.visited,
    }
    return candidates, policy, result_dict
