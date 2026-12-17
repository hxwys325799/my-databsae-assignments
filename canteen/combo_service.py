"""套餐搭配：套餐与组成菜品的事务性写入、营养汇总读取。"""

from decimal import Decimal

import pymysql

from .config import Settings
from .db import connection, execute, fetch_all, fetch_one, transaction
from .errors import bad_request, conflict, not_found
from .validation import decimal_field, int_field, text_field


KNOWN_COMBO_FIELDS = {"combo_name", "combo_price", "description", "items"}


def _validate_items(raw_items) -> list[dict]:
    if not isinstance(raw_items, list) or len(raw_items) < 2:
        raise bad_request("套餐至少需要搭配 2 种不同菜品")
    if len(raw_items) > 12:
        raise bad_request("一个套餐最多搭配 12 种菜品")
    result: dict[int, dict] = {}
    for index, item in enumerate(raw_items, 1):
        if not isinstance(item, dict):
            raise bad_request(f"套餐第 {index} 行菜品格式错误")
        dish_id = int_field(item, "dish_id", f"套餐第 {index} 行菜品", minimum=1)
        qty = int_field(item, "quantity", f"套餐第 {index} 行数量", minimum=1, maximum=99)
        if dish_id in result:
            raise bad_request("同一菜品在套餐中只能出现一次")
        result[dish_id] = {"dish_id": dish_id, "quantity": qty}
    return [result[k] for k in sorted(result)]


def _combo_values(data: dict, existing: dict | None = None) -> dict:
    merged = dict(existing) if existing else {}
    for key in KNOWN_COMBO_FIELDS:
        if existing is None or key in data:
            if key in data:
                merged[key] = data[key]
    return {
        "combo_name": text_field(merged, "combo_name", "套餐名称", max_len=80),
        "combo_price": decimal_field(
            merged, "combo_price", "套餐价", minimum=Decimal("0.01"), maximum=Decimal("9999.99")
        ),
        "description": text_field(
            merged, "description", "套餐描述", required=False, max_len=255,
            default="" if existing is None else existing["description"],
        ),
        "items": _validate_items(merged.get("items")),
    }


def _combo_items(conn, combo_ids: list[int] | None = None) -> dict[int, list[dict]]:
    sql = """SELECT ci.combo_id, ci.dish_id, ci.quantity, d.dish_name, d.unit,
                    d.price, d.calories_kcal, d.protein_g, d.fat_g, d.carbohydrate_g,
                    d.sodium_mg, d.is_active
             FROM combo_item AS ci
             JOIN dish AS d ON d.dish_id = ci.dish_id"""
    params: list = []
    if combo_ids is not None:
        if not combo_ids:
            return {}
        sql += f" WHERE ci.combo_id IN ({', '.join(['%s'] * len(combo_ids))})"
        params = combo_ids
    sql += " ORDER BY ci.combo_id, ci.dish_id"
    grouped: dict[int, list[dict]] = {}
    for row in fetch_all(conn, sql, params):
        grouped.setdefault(row.pop("combo_id"), []).append(row)
    return grouped


def _decorate(combo: dict, items: list[dict]) -> dict:
    original = sum((Decimal(str(i["price"])) * i["quantity"] for i in items), Decimal("0.00"))
    combo["items"] = items
    combo["item_count"] = len(items)
    combo["original_price"] = original.quantize(Decimal("0.01"))
    combo["savings"] = max(Decimal("0.00"), original - Decimal(str(combo["combo_price"])))
    return combo


def list_combos(settings: Settings) -> list[dict]:
    with connection(settings) as conn:
        combos = fetch_all(conn, "SELECT * FROM v_combo_nutrition ORDER BY combo_id")
        grouped = _combo_items(conn, [c["combo_id"] for c in combos])
    return [_decorate(c, grouped.get(c["combo_id"], [])) for c in combos]


def get_combo(settings: Settings, combo_id: int) -> dict:
    with connection(settings) as conn:
        combo = fetch_one(conn, "SELECT * FROM v_combo_nutrition WHERE combo_id = %s", [combo_id])
        if not combo:
            raise not_found(f"套餐 {combo_id} 不存在或已下架")
        grouped = _combo_items(conn, [combo_id])
    return _decorate(combo, grouped.get(combo_id, []))


def _raise_combo_integrity(exc: pymysql.err.IntegrityError, name: str):
    code = exc.args[0] if exc.args else 0
    if code == 1062:
        raise conflict("DUPLICATE_COMBO", f"套餐名称「{name}」已存在") from exc
    if code in (1452, 3819):
        raise bad_request("套餐数据不合法或引用了不存在的菜品") from exc
    raise exc


def _load_dishes_for_items(conn, items: list[dict]) -> dict[int, dict]:
    ids = [i["dish_id"] for i in items]
    rows = fetch_all(
        conn,
        f"""SELECT dish_id, dish_name, price, is_active, stock_quantity
            FROM dish WHERE dish_id IN ({', '.join(['%s'] * len(ids))})""",
        ids,
    )
    return {r["dish_id"]: r for r in rows}


def _check_dishes(dish_map: dict[int, dict], items: list[dict]) -> Decimal:
    original = Decimal("0.00")
    for item in items:
        dish = dish_map.get(item["dish_id"])
        if not dish:
            raise bad_request(f"套餐中的菜品编号 {item['dish_id']} 不存在")
        if not dish["is_active"]:
            raise conflict("DISH_INACTIVE", f"菜品「{dish['dish_name']}」已下架，不能加入新套餐")
        original += Decimal(str(dish["price"])) * item["quantity"]
    return original.quantize(Decimal("0.01"))


def create_combo(settings: Settings, data: dict) -> dict:
    if not isinstance(data, dict):
        raise bad_request("请求体必须是 JSON 对象")
    values = _combo_values(data)
    try:
        with transaction(settings) as conn:
            original = _check_dishes(_load_dishes_for_items(conn, values["items"]), values["items"])
            if values["combo_price"] > original:
                raise bad_request(f"套餐价不能高于单品原价合计 ¥{original}")
            combo_id = execute(
                conn,
                "INSERT INTO combo (combo_name, combo_price, description) VALUES (%s, %s, %s)",
                [values["combo_name"], values["combo_price"], values["description"]],
            )
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO combo_item (combo_id, dish_id, quantity) VALUES (%s, %s, %s)",
                    [(combo_id, i["dish_id"], i["quantity"]) for i in values["items"]],
                )
    except pymysql.err.IntegrityError as exc:
        _raise_combo_integrity(exc, values["combo_name"])
    return get_combo(settings, combo_id)


def update_combo(settings: Settings, combo_id: int, data: dict) -> dict:
    if not isinstance(data, dict):
        raise bad_request("请求体必须是 JSON 对象")
    submitted_name = str(data.get("combo_name", "套餐"))[:80]
    try:
        with transaction(settings) as conn:
            existing = fetch_one(
                conn, "SELECT * FROM combo WHERE combo_id = %s AND is_active = 1 FOR UPDATE", [combo_id]
            )
            if not existing:
                raise not_found(f"套餐 {combo_id} 不存在或已下架")
            old_items = _combo_items(conn, [combo_id]).get(combo_id, [])
            existing["items"] = [{"dish_id": i["dish_id"], "quantity": i["quantity"]} for i in old_items]
            values = _combo_values(data, existing)
            original = _check_dishes(_load_dishes_for_items(conn, values["items"]), values["items"])
            if values["combo_price"] > original:
                raise bad_request(f"套餐价不能高于单品原价合计 ¥{original}")
            execute(
                conn,
                "UPDATE combo SET combo_name = %s, combo_price = %s, description = %s WHERE combo_id = %s",
                [values["combo_name"], values["combo_price"], values["description"], combo_id],
            )
            execute(conn, "DELETE FROM combo_item WHERE combo_id = %s", [combo_id])
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO combo_item (combo_id, dish_id, quantity) VALUES (%s, %s, %s)",
                    [(combo_id, i["dish_id"], i["quantity"]) for i in values["items"]],
                )
    except pymysql.err.IntegrityError as exc:
        _raise_combo_integrity(exc, submitted_name)
    return get_combo(settings, combo_id)


def delete_combo(settings: Settings, combo_id: int) -> dict:
    with connection(settings) as conn:
        with conn.cursor() as cur:
            affected = cur.execute("UPDATE combo SET is_active = 0 WHERE combo_id = %s AND is_active = 1", [combo_id])
        if affected == 0:
            raise not_found(f"套餐 {combo_id} 不存在或已下架")
    return {"combo_id": combo_id, "deleted": True}
