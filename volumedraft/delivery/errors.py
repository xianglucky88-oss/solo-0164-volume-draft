"""送标服务的稳定错误码与异常。

错误码是跨端协议的一部分：验收与离线复核据此区分
“查询主动排除的块”与“所选块缺资料”等情形。
"""

from __future__ import annotations


class DeliveryError(ValueError):
    """输入或登记不合法；消息面向调用方，``code`` 为稳定协议码。"""

    def __init__(self, message: str, code: str = "INVALID_REQUEST", details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# 块资料状态码
BLOCK_USED = "used"
BLOCK_EXCLUDED = "excluded"
BLOCK_NOT_SELECTED = "not_selected"
BLOCK_MISSING = "block_missing"          # 所选块没有任何可用资料
BLOCK_CONFLICT = "block_conflict"        # 同块同版资料内容互相冲突
BLOCK_EXPIRED = "block_expired"          # 所选块资料均已过期
BLOCK_RANGE_MISMATCH = "block_range_mismatch"
BLOCK_HASH_INVALID = "block_hash_invalid"
BLOCK_VERSION_MISMATCH = "block_version_mismatch"
BLOCK_STATION_MISMATCH = "block_station_mismatch"
ROW_MISSING = "row_missing"             # 块资料存在但缺少所需行

# 查询/报告复核码
QUERY_INVALID = "query_invalid"
UNKNOWN_BLOCK = "unknown_block"
UNKNOWN_REFERENCE = "unknown_reference"
UNKNOWN_CANDIDATE = "unknown_candidate"
VERSION_MISMATCH = "version_mismatch"
QUERY_ID_MISMATCH = "query_id_mismatch"
UNKNOWN_QUERY = "unknown_query"

BLOCK_SET_SUBSTITUTED = "block_set_substituted"
EXCLUDED_BLOCKS_SUBSTITUTED = "excluded_blocks_substituted"
EXCLUDE_REFS_SUBSTITUTED = "exclude_refs_substituted"
REFERENCE_SET_SUBSTITUTED = "reference_set_substituted"
STATUS_MISMATCH = "status_mismatch"
CANDIDATE_SET_MISMATCH = "candidate_set_mismatch"
CANDIDATE_ITEM_MISSING = "candidate_item_missing"
CANDIDATE_ITEM_EXTRA = "candidate_item_extra"
REFERENCE_DENOMINATOR_MISMATCH = "reference_denominator_mismatch"
ADD_SCORE_MISMATCH = "add_score_mismatch"
ADD_RATIO_MISMATCH = "add_ratio_mismatch"
REDUCED_DENOMINATOR_MISMATCH = "reduced_denominator_mismatch"
REDUCED_ADD_SCORE_MISMATCH = "reduced_add_score_mismatch"
REDUCED_ADD_RATIO_MISMATCH = "reduced_add_ratio_mismatch"
ITEM_EXCLUDE_REFS_MISMATCH = "item_exclude_refs_mismatch"
RANK_MISMATCH = "rank_mismatch"
RATIO_FORMAT_INVALID = "ratio_format_invalid"
RATIO_NOT_DERIVED = "ratio_not_derived"
ARCHIVE_SEAL_MISMATCH = "archive_seal_mismatch"
REPORT_SEAL_MISMATCH = "report_seal_mismatch"
REVIEW_EXCEPTION = "review_exception"

# 资料摄入日志类别
INGEST_ACCEPTED = "accepted"
INGEST_DUPLICATE = "duplicate"
INGEST_PADDING = "padding_ignored"
INGEST_EXPIRED = "expired"
INGEST_INVALID = "invalid"
INGEST_CONFLICT = "conflict"
INGEST_VERSION = "version_mismatch"
