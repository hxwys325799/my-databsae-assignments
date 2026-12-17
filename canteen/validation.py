"""API 入参校验工具：所有数值在进入 SQL 前都会被类型和范围检查。"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .errors import bad_request


_MISSING = object()


def text_field(
    data: dict,
    field: str,
    label: str,
    *,
    required: bool = True,
    max_len: int = 255,
    default=_MISSING,
) -> str:
    if field not in data or data[field] is None:
        if not required:
            return "" if default is _MISSING else default
        if default is not _MISSING:
            value = default
        else:
            raise bad_request(f"{label}不能为空")
    else:
        value = data[field]
    if not isinstance(value, str):
        raise bad_request(f"{label}必须是文本")
    value = value.strip()
    if not value:
        if required:
            raise bad_request(f"{label}不能为空")
        return ""
    if len(value) > max_len:
        raise bad_request(f"{label}长度不能超过 {max_len} 个字符")
    return value


def int_field(
    data: dict,
    field: str,
    label: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    default=_MISSING,
) -> int:
    if field not in data or data[field] is None:
        if default is _MISSING:
            raise bad_request(f"{label}不能为空")
        value = default
    else:
        value = data[field]
    if isinstance(value, bool):
        raise bad_request(f"{label}必须是整数")
    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError as exc:
            raise bad_request(f"{label}必须是整数") from exc
    elif isinstance(value, float):
        if not value.is_integer():
            raise bad_request(f"{label}必须是整数")
        value = int(value)
    elif not isinstance(value, int):
        raise bad_request(f"{label}必须是整数")
    if minimum is not None and value < minimum:
        raise bad_request(f"{label}不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise bad_request(f"{label}不能大于 {maximum}")
    return value


def decimal_field(
    data: dict,
    field: str,
    label: str,
    *,
    minimum: Decimal | None = None,
    maximum: Decimal | None = None,
    places: str = "0.01",
    default=_MISSING,
) -> Decimal:
    if field not in data or data[field] is None or data[field] == "":
        if default is _MISSING:
            raise bad_request(f"{label}不能为空")
        value = default
    else:
        value = data[field]
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise bad_request(f"{label}必须是数字")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise bad_request(f"{label}必须是数字") from exc
    if not number.is_finite():
        raise bad_request(f"{label}必须是有限数字")
    quantum = Decimal(places)
    number = number.quantize(quantum, rounding=ROUND_HALF_UP)
    if minimum is not None and number < minimum:
        raise bad_request(f"{label}不能小于 {minimum}")
    if maximum is not None and number > maximum:
        raise bad_request(f"{label}不能大于 {maximum}")
    return number


def bool_flag(data: dict, field: str, label: str, *, default=_MISSING) -> int:
    if field not in data or data[field] is None:
        if default is _MISSING:
            raise bad_request(f"{label}不能为空")
        value = default
    else:
        value = data[field]
    if isinstance(value, bool):
        return int(value)
    if value in (0, 1):
        return int(value)
    raise bad_request(f"{label}只能是 0、1、true 或 false")
