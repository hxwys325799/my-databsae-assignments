"""订单：下单事务、库存校验、订单查询。

下单的核心一致性由数据库保证：
  1. 事务内用 SELECT ... FOR UPDATE 按菜品编号顺序锁定库存行；
  2. 校验全部菜品库存后再写 orders / order_item；
  3. AFTER INSERT 触发器按单点或套餐组成自动扣减库存；
  4. 任意一步失败（含 CHECK 约束）整个事务回滚，不会产生半张订单。
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import secrets

import pymysql

from .config import Settings
from .db import connection, execute, fetch_all, fetch_one, transaction
from .errors import bad_request, conflict, not_found
from .validation import int_field, text_field


def _normalise_order_payload(payload) -> tuple[str, list[tuple[str, int, int]]]:
    if not isinstance(payload, dict):
        raise bad_request("请求体必须是 JSON 对象")
    customer = text_field(
        payload, "customer_name", "顾客称呼", required=False, max_len=32, default="堂食顾客"
    ) or "堂食顾客"
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise bad_request("订单至少需要包含一件商品")
    if len(raw_items) > 50:
        raise bad_request("单笔订单最多 50 行商品")
    merged: dict[tuple[str, int], int] = {}
    for index, raw in enumerate(raw_items, 1):
        if not isinstance(raw, dict):
            raise bad_request(f"订单第 {index} 行格式错误")
        item_type = str(raw.get("item_type", "")).strip().upper()
        if item_type not in ("DISH", "COMBO"):
            raise bad_request(f"订单第 {index} 行商品类型必须是 DISH 或 COMBO")
        item_id = int_field(raw, "item_id", f"订单第 {index} 行商品编号", minimum=1)
        quantity = int_field(raw, "quantity", f"订单第 {index} 行数量", minimum=1, maximum=99)
        key = (item_type, item_id)
        merged[key] = merged.get(key, 0) + quantity
        if merged[key] > 99:
            raise bad_request("同一商品在订单中的数量合计不能超过 99")
    return customer, [(kind, item_id, qty) for (kind, item_id), qty in merged.items()]


def create_order(settings: Settings, payload: dict) -> dict:
    customer_name, lines = _normalise_order_payload(payload)
    try:
        with transaction(settings) as conn:
            # ---- 1. 锁定订单引用的套餐，读取套餐组成 ----
            combo_ids = sorted({item_id for kind, item_id, _ in lines if kind == "COMBO"})
            combo_data: dict[int, tuple[dict, list[dict]]] = {}
            for combo_id in combo_ids:
                combo = fetch_one(
                    conn,
                    """SELECT combo_id, combo_name, combo_price
                       FROM combo WHERE combo_id = %s AND is_active = 1 FOR UPDATE""",
                    [combo_id],
                )
                if not combo:
                    raise conflict(
                        "COMBO_UNAVAILABLE", f"套餐（编号 {combo_id}）不存在或已下架",
                        {"item_type": "COMBO", "item_id": combo_id},
                    )
                components = fetch_all(
                    conn,
                    """SELECT ci.dish_id, ci.quantity, d.dish_name, d.is_active
                       FROM combo_item AS ci
                       JOIN dish AS d ON d.dish_id = ci.dish_id
                       WHERE ci.combo_id = %s ORDER BY ci.dish_id""",
                    [combo_id],
                )
                if not components:
                    raise conflict("COMBO_UNAVAILABLE", f"套餐「{combo['combo_name']}」未配置菜品，无法出售")
                for component in components:
                    if not component["is_active"]:
                        raise conflict(
                            "COMBO_UNAVAILABLE",
                            f"套餐「{combo['combo_name']}」中的菜品「{component['dish_name']}」已下架",
                        )
                combo_data[combo_id] = (combo, components)

            # ---- 2. 汇总所有菜品需求（含套餐展开）并按编号顺序加锁 ----
            required: dict[int, int] = defaultdict(int)
            for kind, item_id, qty in lines:
                if kind == "DISH":
                    required[item_id] += qty
                else:
                    for component in combo_data[item_id][1]:
                        required[component["dish_id"]] += qty * int(component["quantity"])
            dish_ids = sorted(required)
            placeholders = ", ".join(["%s"] * len(dish_ids))
            dish_rows = fetch_all(
                conn,
                f"""SELECT dish_id, dish_name, price, stock_quantity, unit, is_active
                    FROM dish WHERE dish_id IN ({placeholders})
                    ORDER BY dish_id FOR UPDATE""",
                dish_ids,
            )
            dishes = {row["dish_id"]: row for row in dish_rows}

            # ---- 3. 业务校验：存在、在售、库存充足 ----
            for dish_id in dish_ids:
                dish = dishes.get(dish_id)
                if not dish:
                    raise conflict("ITEM_UNAVAILABLE", f"菜品（编号 {dish_id}）不存在")
                if not dish["is_active"]:
                    raise conflict("ITEM_UNAVAILABLE", f"菜品「{dish['dish_name']}」已下架")
                need = required[dish_id]
                stock = int(dish["stock_quantity"])
                if stock < need:
                    raise conflict(
                        "INSUFFICIENT_STOCK",
                        f"库存不足：「{dish['dish_name']}」需要 {need}{dish['unit']}，当前仅剩 {stock}{dish['unit']}",
                        {"dish_id": dish_id, "dish_name": dish["dish_name"],
                         "required": need, "available": stock, "unit": dish["unit"]},
                    )

            # ---- 4. 服务端按数据库当前价格计算总额，不信任前端金额 ----
            total = Decimal("0.00")
            resolved: list[tuple[str, int, int, str, Decimal]] = []
            for kind, item_id, qty in lines:
                if kind == "DISH":
                    info = dishes[item_id]
                    name, price = info["dish_name"], Decimal(str(info["price"]))
                else:
                    info = combo_data[item_id][0]
                    name, price = info["combo_name"], Decimal(str(info["combo_price"]))
                total += price * qty
                resolved.append((kind, item_id, qty, name, price))
            total = total.quantize(Decimal("0.01"))

            # ---- 5. 写订单主表与明细；明细 AFTER INSERT 触发器扣库存 ----
            order_no = datetime.now().strftime("SO%Y%m%d%H%M%S%f") + secrets.token_hex(2).upper()
            order_id = execute(
                conn,
                "INSERT INTO orders (order_no, customer_name, total_amount) VALUES (%s, %s, %s)",
                [order_no, customer_name, total],
            )
            for kind, item_id, qty, name, price in resolved:
                execute(
                    conn,
                    """INSERT INTO order_item
                       (order_id, item_type, dish_id, combo_id, item_name, unit_price, quantity)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    [order_id, kind, item_id if kind == "DISH" else None,
                     item_id if kind == "COMBO" else None, name, price, qty],
                )
    except pymysql.err.IntegrityError as exc:
        code = exc.args[0] if exc.args else 0
        if code == 3819:
            raise conflict("INSUFFICIENT_STOCK", "库存不足，订单已回滚") from exc
        if code == 1062:
            raise conflict("ORDER_DUPLICATED", "订单号冲突，请重试") from exc
        raise conflict("ORDER_CONFLICT", "订单数据与当前菜品状态冲突，订单已回滚") from exc
    except pymysql.err.OperationalError as exc:
        if exc.args and exc.args[0] == 3819:
            # MySQL 8+/26 将 CHECK 约束失败报告为 OperationalError(3819)
            raise conflict("INSUFFICIENT_STOCK", "库存不足，订单已回滚") from exc
        if exc.args and exc.args[0] in (1205, 1213):
            raise conflict("CONCURRENT_CONFLICT", "订单并发冲突，请重试") from exc
        raise
    return get_order(settings, order_id)


def _order_items(conn, order_ids: list[int]) -> dict[int, list[dict]]:
    if not order_ids:
        return {}
    rows = fetch_all(
        conn,
        f"""SELECT order_item_id, order_id, item_type, dish_id, combo_id,
                   item_name, unit_price, quantity
            FROM order_item
            WHERE order_id IN ({', '.join(['%s'] * len(order_ids))})
            ORDER BY order_item_id""",
        order_ids,
    )
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        subtotal = (Decimal(str(row["unit_price"])) * row["quantity"]).quantize(Decimal("0.01"))
        row["subtotal"] = subtotal
        grouped.setdefault(row["order_id"], []).append(row)
    return grouped


def get_order(settings: Settings, order_id: int) -> dict:
    with connection(settings) as conn:
        order = fetch_one(
            conn,
            """SELECT order_id, order_no, customer_name, total_amount, created_at
               FROM orders WHERE order_id = %s""",
            [order_id],
        )
        if not order:
            raise not_found(f"订单 {order_id} 不存在")
        items = _order_items(conn, [order_id]).get(order_id, [])
    order["items"] = items
    order["item_lines"] = len(items)
    order["total_quantity"] = sum(i["quantity"] for i in items)
    return order


def list_orders(settings: Settings, limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    with connection(settings) as conn:
        orders = fetch_all(
            conn,
            """SELECT order_id, order_no, customer_name, total_amount, created_at
               FROM orders ORDER BY created_at DESC, order_id DESC LIMIT %s""",
            [limit],
        )
        items_by_order = _order_items(conn, [o["order_id"] for o in orders])
    for order in orders:
        items = items_by_order.get(order["order_id"], [])
        order["items"] = items
        order["item_lines"] = len(items)
        order["total_quantity"] = sum(i["quantity"] for i in items)
    return orders
