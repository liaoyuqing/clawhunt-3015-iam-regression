"""IAM 错误。

403 的响应体固定收敛为 {error, code, reason}：不返回角色、会所、范围等内部诊断，
避免把“谁在哪个会所有什么角色”回给调用方；诊断信息只进服务端日志。
"""

from __future__ import annotations

from typing import Sequence


class IamError(Exception):
    status_code: int = 400
    error_code: str = "iam_error"

    def __init__(
        self,
        message: str,
        *,
        reason: str | None = None,
        code: str | None = None,
        roles: Sequence[str] = (),
        site_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.code = code
        self.roles = tuple(roles)
        self.site_code = site_code

    def to_body(self) -> dict[str, object]:
        body: dict[str, object] = {"error": self.error_code, "message": self.message}
        if self.reason is not None:
            body["reason"] = self.reason
        if self.code is not None:
            body["code"] = self.code
        if self.roles:
            body["roles"] = list(self.roles)
        if self.site_code is not None:
            body["site"] = self.site_code
        return body


class Unauthenticated(IamError):
    status_code = 401
    error_code = "unauthenticated"


class SiteContextRequired(IamError):
    status_code = 400
    error_code = "site_context_required"


class PermissionDenied(IamError):
    status_code = 403
    error_code = "permission_denied"

    def to_body(self) -> dict[str, object]:
        """只回 error / code / reason；roles、site、message 一律不出口。"""
        body: dict[str, object] = {"error": self.error_code}
        if self.code is not None:
            body["code"] = self.code
        if self.reason is not None:
            body["reason"] = self.reason
        return body


class UnknownPermission(IamError):
    status_code = 404
    error_code = "unknown_permission"


class RecordNotFound(IamError):
    status_code = 404
    error_code = "record_not_found"


class ProbeMethodNotAllowed(IamError):
    status_code = 405
    error_code = "probe_method_not_supported"
