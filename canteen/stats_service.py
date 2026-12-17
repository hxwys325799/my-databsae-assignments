"""统计服务：只读视图驱动的销量排行、营养统计和首页概览。"""

from .config import Settings
from .db import connection, fetch_all, fetch_one
from .errors import bad_request


def sales_ranking(settings: Settings, kind: str = "dish", limit: int = 10) -> list[dict]:
    kind = (kind or "dish").lower()
    limit = max(1, min(int(limit), 100))
    if kind == "dish":
        sql = "SELECT * FROM v_dish_sales_ranking ORDER BY sales_rank, total_qty DESC, dish_id LIMIT %s"
    elif kind == "combo":
        sql = "SELECT * FROM v_combo_sales_ranking ORDER BY sales_rank, total_qty DESC, combo_id LIMIT %s"
    else:
        raise bad_request("排行类型只能是 dish 或 combo")
    with connection(settings) as conn:
        return fetch_all(conn, sql, [limit])


def nutrition_stats(settings: Settings, kind: str = "dishes") -> list[dict]:
    kind = (kind or "dishes").lower()
    sqls = {
        "dishes": """SELECT n.*, c.sort_order AS category_sort
                     FROM v_dish_nutrition AS n
                     JOIN dish_category AS c ON c.category_id = n.category_id
                     ORDER BY c.sort_order, n.dish_id""",
        "combos": "SELECT * FROM v_combo_nutrition ORDER BY combo_id",
        "categories": """SELECT n.*, c.sort_order AS category_sort
                         FROM v_nutrition_by_category AS n
                         JOIN dish_category AS c ON c.category_id = n.category_id
                         ORDER BY c.sort_order, n.category_id""",
    }
    if kind not in sqls:
        raise bad_request("营养统计类型只能是 dishes、combos 或 categories")
    with connection(settings) as conn:
        return fetch_all(conn, sqls[kind])


def dashboard_summary(settings: Settings) -> dict:
    with connection(settings) as conn:
        dishes = fetch_one(
            conn,
            """SELECT COUNT(*) AS active_dishes,
                      COALESCE(SUM(stock_quantity), 0) AS total_stock,
                      ROUND(COALESCE(AVG(calories_kcal), 0), 1) AS avg_dish_calories
               FROM dish WHERE is_active = 1""",
        )
        combos = fetch_one(conn, "SELECT COUNT(*) AS active_combos FROM combo WHERE is_active = 1")
        orders = fetch_one(
            conn,
            """SELECT COUNT(*) AS total_orders,
                      ROUND(COALESCE(SUM(total_amount), 0), 2) AS total_revenue
               FROM orders""",
        )
        today = fetch_one(
            conn,
            """SELECT COUNT(*) AS today_orders,
                      ROUND(COALESCE(SUM(total_amount), 0), 2) AS today_revenue
               FROM orders WHERE DATE(created_at) = CURDATE()""",
        )
        low_stock = fetch_all(
            conn,
            """SELECT d.dish_id, d.dish_name, d.stock_quantity, d.unit, c.category_name
               FROM dish AS d JOIN dish_category AS c ON c.category_id = d.category_id
               WHERE d.is_active = 1 AND d.stock_quantity <= 10
               ORDER BY d.stock_quantity, d.dish_id LIMIT 20""",
        )
        top_dish = fetch_one(conn, "SELECT * FROM v_dish_sales_ranking ORDER BY sales_rank, total_qty DESC, dish_id LIMIT 1")
        top_combo = fetch_one(conn, "SELECT * FROM v_combo_sales_ranking ORDER BY sales_rank, total_qty DESC, combo_id LIMIT 1")
    return {
        **dishes,
        **combos,
        **orders,
        **today,
        "low_stock_count": len(low_stock),
        "low_stock": low_stock,
        "top_dish": top_dish,
        "top_combo": top_combo,
    }
