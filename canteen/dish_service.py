"""菜品与分类：列表、新增、修改、下架（软删除）。"""

from decimal import Decimal

import pymysql

from .config import Settings
from .db import connection, execute, fetch_all, fetch_one
from .errors import bad_request, conflict, not_found
from .validation import bool_flag, decimal_field, int_field, text_field


LOW_STOCK_THRESHOLD = 10


def _dish_view(row: dict) -> dict:
    stock = int(row["stock_quantity"])
    row["stock_status"] = "out" if stock == 0 else ("low" if stock <= LOW_STOCK_THRESHOLD else "ok")
    row["is_low_stock"] = stock <= LOW_STOCK_THRESHOLD
    return row


def list_categories(settings: Settings) -> list[dict]:
    with connection(settings) as conn:
        return fetch_all(
            conn,
            "SELECT category_id, category_name, sort_order FROM dish_category ORDER BY sort_order, category_id",
        )


def list_dishes(
    settings: Settings,
    *,
    category_id: int | None = None,
    keyword: str = "",
    include_inactive: bool = False,
) -> list[dict]:
    where = ["1 = 1"]
    params: list = []
    if not include_inactive:
        where.append("d.is_active = 1")
    if category_id is not None:
        where.append("d.category_id = %s")
        params.append(category_id)
    if keyword.strip():
        where.append("(d.dish_name LIKE %s OR d.description LIKE %s)")
        like = f"%{keyword.strip()}%"
        params.extend([like, like])
    sql = f"""
        SELECT d.*, c.category_name
        FROM dish AS d
        JOIN dish_category AS c ON c.category_id = d.category_id
        WHERE {' AND '.join(where)}
        ORDER BY c.sort_order, d.dish_id
    """
    with connection(settings) as conn:
        return [_dish_view(row) for row in fetch_all(conn, sql, params)]


def get_dish(settings: Settings, dish_id: int) -> dict:
    with connection(settings) as conn:
        row = fetch_one(
            conn,
            """SELECT d.*, c.category_name
               FROM dish AS d JOIN dish_category AS c ON c.category_id = d.category_id
               WHERE d.dish_id = %s""",
            [dish_id],
        )
    if not row:
        raise not_found(f"菜品 {dish_id} 不存在")
    return _dish_view(row)


def _validated_dish(data: dict, existing: dict | None = None) -> dict:
    if not isinstance(data, dict):
        raise bad_request("请求体必须是 JSON 对象")
    merged = dict(existing) if existing else {}
    for key, value in data.items():
        if existing is None or key in merged:
            merged[key] = value

    return {
        "dish_name": text_field(merged, "dish_name", "菜品名称", max_len=60),
        "category_id": int_field(merged, "category_id", "菜品分类", minimum=1),
        "price": decimal_field(
            merged, "price", "单价", minimum=Decimal("0.01"), maximum=Decimal("9999.99")
        ),
        "stock_quantity": int_field(
            merged, "stock_quantity", "库存", minimum=0, maximum=10000000,
            default=0 if existing is None else existing["stock_quantity"],
        ),
        "unit": text_field(
            merged, "unit", "计量单位", required=False, max_len=10,
            default="份" if existing is None else existing["unit"],
        ) or ("份" if existing is None else existing["unit"]),
        "calories_kcal": decimal_field(
            merged, "calories_kcal", "热量", minimum=Decimal("0"), maximum=Decimal("99999.9"),
            places="0.1", default=0 if existing is None else existing["calories_kcal"],
        ),
        "protein_g": decimal_field(
            merged, "protein_g", "蛋白质", minimum=Decimal("0"), maximum=Decimal("9999.9"),
            places="0.1", default=0 if existing is None else existing["protein_g"],
        ),
        "fat_g": decimal_field(
            merged, "fat_g", "脂肪", minimum=Decimal("0"), maximum=Decimal("9999.9"),
            places="0.1", default=0 if existing is None else existing["fat_g"],
        ),
        "carbohydrate_g": decimal_field(
            merged, "carbohydrate_g", "碳水化合物", minimum=Decimal("0"), maximum=Decimal("9999.9"),
            places="0.1", default=0 if existing is None else existing["carbohydrate_g"],
        ),
        "sodium_mg": decimal_field(
            merged, "sodium_mg", "钠", minimum=Decimal("0"), maximum=Decimal("999999.9"),
            places="0.1", default=0 if existing is None else existing["sodium_mg"],
        ),
        "description": text_field(
            merged, "description", "菜品描述", required=False, max_len=255,
            default="" if existing is None else existing["description"],
        ),
        "is_active": bool_flag(
            merged, "is_active", "上架状态", default=1 if existing is None else existing["is_active"]
        ),
    }


def _raise_dish_integrity(exc: pymysql.err.IntegrityError, dish_name: str):
    code = exc.args[0] if exc.args else 0
    if code == 1062:
        raise conflict("DUPLICATE_DISH", f"菜品「{dish_name}」已存在，请更换名称") from exc
    if code == 1452:
        raise bad_request("所选菜品分类不存在") from exc
    if code == 3819:
        raise bad_request("数据违反数据库约束，请检查价格、库存和营养值") from exc
    raise exc


def create_dish(settings: Settings, data: dict) -> dict:
    values = _validated_dish(data)
    columns = list(values)
    sql = f"INSERT INTO dish ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})"
    try:
        with connection(settings) as conn:
            dish_id = execute(conn, sql, [values[c] for c in columns])
    except pymysql.err.IntegrityError as exc:
        _raise_dish_integrity(exc, values["dish_name"])
    return get_dish(settings, dish_id)


def update_dish(settings: Settings, dish_id: int, data: dict) -> dict:
    if not isinstance(data, dict):
        raise bad_request("请求体必须是 JSON 对象")
    with connection(settings) as conn:
        existing = fetch_one(conn, "SELECT * FROM dish WHERE dish_id = %s", [dish_id])
        if not existing:
            raise not_found(f"菜品 {dish_id} 不存在")
        values = _validated_dish(data, existing)
        if existing["is_active"] == 1 and values["is_active"] == 0:
            used = fetch_one(
                conn,
                """SELECT COUNT(*) AS n FROM combo_item AS ci
                   JOIN combo AS cb ON cb.combo_id = ci.combo_id
                   WHERE ci.dish_id = %s AND cb.is_active = 1""",
                [dish_id],
            )
            if used and used["n"] > 0:
                raise conflict(
                    "DISH_IN_USE_BY_COMBO",
                    f"该菜品正被 {used['n']} 个在售套餐使用，请先调整套餐后再下架",
                )
        assignments = ", ".join(f"{c} = %s" for c in values)
        try:
            execute(conn, f"UPDATE dish SET {assignments} WHERE dish_id = %s", [*values.values(), dish_id])
        except pymysql.err.IntegrityError as exc:
            _raise_dish_integrity(exc, values["dish_name"])
    return get_dish(settings, dish_id)


def delete_dish(settings: Settings, dish_id: int) -> dict:
    """软删除：保留历史订单关联，仅将菜品标记为下架。"""
    return update_dish(settings, dish_id, {"is_active": 0})
