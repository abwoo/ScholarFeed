"""Chinese error details shared by all API routers.

Every user-facing ``detail`` / ``reason`` string in an HTTP response
comes from this table (or from a fixed template built on it), never
from a raw upstream message or a bare ``str(e)``. Machine-readable
codes travel separately (``code`` fields on sync rejections), so a
client can branch on the code while the user reads Chinese.
"""
from __future__ import annotations

PAPER_NOT_FOUND = "找不到这篇论文"
SUBSCRIPTION_NOT_FOUND = "订阅不存在"
DIGEST_NOT_FOUND = "找不到该日报"
COLLECTION_NOT_FOUND = "集合不存在"
NAME_EMPTY = "名称不能为空"
READ_STATUS_INVALID = "read_status 只能是 all、read 或 unread"
FREQUENCY_INVALID = "更新频率无效，请使用 hourly、daily、alternate_days、weekly 或 manual（unknown_frequency）"
OPML_TOO_LARGE = "OPML 文件过大（超过 5MB），请拆分后导入"
INTERNAL_ERROR = "服务器内部错误，请稍后重试"

# Sync rejection reasons (``reason`` is Chinese; ``code`` keeps the
# machine-readable value the client used to branch on).
SYNC_REASON = {
    "missing_id": "缺少订阅 ID",
    "empty_name": "名称不能为空",
    "remote_newer": "对方更新",
    "unknown_frequency": "更新频率无效",
}


def sync_rejection(entry_id: str, code: str) -> dict:
    """One sync ``rejected`` entry: Chinese reason + machine code."""
    return {"id": entry_id,
            "reason": SYNC_REASON.get(code, "同步失败"),
            "code": code}
