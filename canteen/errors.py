"""统一的业务异常类型。"""


class ApiError(Exception):
    """可直接转换为 JSON 错误响应的业务异常。"""

    def __init__(self, status: int, code: str, message: str, details=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def bad_request(message: str, details=None) -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", message, details)


def not_found(message: str = "记录不存在") -> ApiError:
    return ApiError(404, "NOT_FOUND", message)


def conflict(code: str, message: str, details=None) -> ApiError:
    return ApiError(409, code, message, details)
