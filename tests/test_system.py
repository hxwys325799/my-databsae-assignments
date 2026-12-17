"""真实 MySQL 上的集成测试（使用独立测试库，不影响演示库）。

运行（在 campus-canteen 目录）：
    python -m unittest tests.test_system -v

连接参数沿用 DB_HOST / DB_PORT / DB_USER / DB_PASSWORD 环境变量。
测试会在同一 MySQL 实例上创建并最终删除 canteen_nutrition_test 数据库。
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4

import pymysql
from pymysql.cursors import DictCursor


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from canteen.config import Settings, load_dotenv  # noqa: E402
from canteen.server import create_server  # noqa: E402
from init_db import init_database  # noqa: E402


TEST_DATABASE = "canteen_nutrition_test"


class SystemIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_dotenv()
        cls.base_settings = Settings.from_env()
        cls.settings = replace(cls.base_settings, db_name=TEST_DATABASE)
        init_database(argparse.Namespace(
            host=cls.settings.db_host,
            port=cls.settings.db_port,
            user=cls.settings.db_user,
            password=cls.settings.db_password,
            database=TEST_DATABASE,
        ))
        cls.server = create_server(replace(
            cls.settings, app_host="127.0.0.1", app_port=0,
        ))
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        conn = pymysql.connect(
            host=cls.settings.db_host, port=cls.settings.db_port,
            user=cls.settings.db_user, password=cls.settings.db_password,
            charset="utf8mb4", autocommit=True,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE}")
        finally:
            conn.close()

    # ------------------------------------------------------------- test helpers
    def call(self, method: str, path: str, payload: dict | None = None, raw: bytes | None = None):
        data = raw if raw is not None else (
            json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        )
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        try:
            with urlopen(request, timeout=25) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def ok(self, method: str, path: str, payload: dict | None = None, status: int = 200):
        code, body = self.call(method, path, payload)
        self.assertEqual(code, status, msg=body)
        self.assertTrue(body["ok"], msg=body)
        return body["data"]

    def db(self, autocommit: bool = True):
        return pymysql.connect(
            host=self.settings.db_host, port=self.settings.db_port,
            user=self.settings.db_user, password=self.settings.db_password,
            database=self.settings.db_name, charset="utf8mb4",
            cursorclass=DictCursor, autocommit=autocommit,
        )

    def scalar(self, sql: str, params=()):
        conn = self.db()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
                return next(iter(row.values()))
        finally:
            conn.close()

    def dish(self, dish_id: int) -> dict:
        return self.ok("GET", f"/api/dishes/{dish_id}")

    # ------------------------------------------------------------------- tests
    def test_01_seed_and_read_only_endpoints(self):
        health = self.ok("GET", "/api/health")
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["database_name"], TEST_DATABASE)
        self.assertEqual(health["trigger_count"], 1)
        self.assertEqual(health["view_count"], 6)
        self.assertEqual(len(self.ok("GET", "/api/categories")), 6)
        dishes = self.ok("GET", "/api/dishes")
        self.assertEqual(len(dishes), 25)
        self.assertTrue(all(d["is_active"] == 1 for d in dishes))
        self.assertEqual(len(self.ok("GET", "/api/combos")), 6)
        summary = self.ok("GET", "/api/stats/summary")
        self.assertEqual(summary["active_dishes"], 25)
        self.assertEqual(summary["active_combos"], 6)
        self.assertEqual(summary["total_orders"], 28)
        self.assertAlmostEqual(summary["total_revenue"], 779.50, places=2)
        self.assertEqual(summary["low_stock_count"], 3)
        orders = self.ok("GET", "/api/orders?limit=5")
        self.assertEqual(len(orders), 5)
        self.assertEqual(orders[0]["order_no"], "DEMO0001")
        self.assertEqual(len(self.ok("GET", "/api/stats/nutrition?type=dishes")), 25)
        self.assertEqual(len(self.ok("GET", "/api/stats/nutrition?type=combos")), 6)
        self.assertEqual(len(self.ok("GET", "/api/stats/nutrition?type=categories")), 6)
        top = self.ok("GET", "/api/stats/sales-ranking?type=dish&limit=3")
        self.assertEqual(top[0]["dish_name"], "杂粮饭")
        self.assertEqual(top[0]["total_qty"], 24)
        top_combo = self.ok("GET", "/api/stats/sales-ranking?type=combo&limit=3")
        self.assertEqual(top_combo[0]["combo_name"], "元气鸡腿饭套餐")
        self.assertEqual(top_combo[0]["total_qty"], 7)

    def test_02_dish_crud_validation_and_deactivation_guard(self):
        unique = uuid4().hex[:6]
        name = f"自动化测试·藜麦鸡胸沙拉{unique}"
        payload = {
            "dish_name": name, "category_id": 3, "price": 11.5,
            "stock_quantity": 15, "unit": "份", "calories_kcal": 286.0,
            "protein_g": 23.2, "fat_g": 9.5, "carbohydrate_g": 24.6,
            "sodium_mg": 430.0, "description": "集成测试菜品",
        }
        created = self.ok("POST", "/api/dishes", payload, 201)
        dish_id = created["dish_id"]
        self.assertEqual(created["dish_name"], name)
        self.assertEqual(created["stock_status"], "ok")
        self.assertEqual(created["calories_kcal"], 286.0)

        code, body = self.call("POST", "/api/dishes", payload)
        self.assertEqual(code, 409)
        self.assertEqual(body["error"]["code"], "DUPLICATE_DISH")

        updated = self.ok("PUT", f"/api/dishes/{dish_id}", {
            "price": 12.8, "stock_quantity": 12, "protein_g": 25.5, "calories_kcal": 300.0,
        })
        self.assertEqual(updated["price"], 12.8)
        self.assertEqual(updated["stock_quantity"], 12)
        self.assertEqual(updated["protein_g"], 25.5)
        self.assertEqual(updated["dish_name"], name)

        code, body = self.call("PUT", f"/api/dishes/{dish_id}", {"stock_quantity": -1})
        self.assertEqual(code, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(self.dish(dish_id)["stock_quantity"], 12)

        code, body = self.call("DELETE", "/api/dishes/6")
        self.assertEqual(code, 409)
        self.assertEqual(body["error"]["code"], "DISH_IN_USE_BY_COMBO")
        self.assertEqual(self.dish(6)["is_active"], 1)

        removed = self.ok("DELETE", f"/api/dishes/{dish_id}")
        self.assertEqual(removed["is_active"], 0)
        self.assertNotIn(dish_id, [d["dish_id"] for d in self.ok("GET", "/api/dishes")])
        all_rows = self.ok("GET", "/api/dishes?include_inactive=1")
        self.assertIn(dish_id, [d["dish_id"] for d in all_rows])

    def test_03_combo_crud_and_nutrition_aggregation(self):
        unique = uuid4().hex[:6]
        name = f"自动化测试·番茄炒蛋轻享套餐{unique}"
        bad = {
            "combo_name": name + "高价", "combo_price": 99.0, "description": "",
            "items": [{"dish_id": 5, "quantity": 1}, {"dish_id": 1, "quantity": 1}],
        }
        code, body = self.call("POST", "/api/combos", bad)
        self.assertEqual(code, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")

        payload = {
            "combo_name": name, "combo_price": 8.80, "description": "番茄炒蛋配杂粮饭",
            "items": [{"dish_id": 5, "quantity": 1}, {"dish_id": 1, "quantity": 1}],
        }
        created = self.ok("POST", "/api/combos", payload, 201)
        combo_id = created["combo_id"]
        self.assertEqual(created["item_count"], 2)
        self.assertAlmostEqual(created["original_price"], 9.50, places=2)
        self.assertAlmostEqual(created["savings"], 0.70, places=2)
        self.assertAlmostEqual(created["calories_kcal"], 388.0, places=1)
        self.assertAlmostEqual(created["protein_g"], 15.7, places=1)

        code, body = self.call("POST", "/api/combos", payload)
        self.assertEqual(code, 409)
        self.assertEqual(body["error"]["code"], "DUPLICATE_COMBO")

        updated = self.ok("PUT", f"/api/combos/{combo_id}", {
            "combo_price": 9.50, "description": "加量版：两份杂粮饭",
            "items": [{"dish_id": 5, "quantity": 1}, {"dish_id": 1, "quantity": 2}],
        })
        self.assertEqual(updated["combo_name"], name)
        self.assertAlmostEqual(updated["original_price"], 11.00, places=2)
        self.assertAlmostEqual(updated["savings"], 1.50, places=2)
        self.assertAlmostEqual(updated["calories_kcal"], 608.0, places=1)
        self.assertEqual({i["dish_id"]: i["quantity"] for i in updated["items"]}, {1: 2, 5: 1})

        code, body = self.call("PUT", f"/api/combos/{combo_id}", {"items": [{"dish_id": 5, "quantity": 1}]})
        self.assertEqual(code, 400)
        self.assertEqual(body["error"]["code"], "VALIDATION_ERROR")

        deleted = self.ok("DELETE", f"/api/combos/{combo_id}")
        self.assertTrue(deleted["deleted"])
        self.assertNotIn(combo_id, [c["combo_id"] for c in self.ok("GET", "/api/combos")])

    def test_04_order_transaction_totals_and_stock_trigger(self):
        before = {d: self.dish(d)["stock_quantity"] for d in [5, 12, 13, 1, 15, 6]}
        before_orders = self.scalar("SELECT COUNT(*) FROM orders")
        payload = {
            "customer_name": "自动化测试同学",
            "total_amount": 0.01,  # 客户端篡改金额应被忽略
            "items": [
                {"item_type": "DISH", "item_id": 5, "quantity": 2},
                {"item_type": "COMBO", "item_id": 4, "quantity": 1},
            ],
        }
        order = self.ok("POST", "/api/orders", payload, 201)
        self.assertEqual(order["customer_name"], "自动化测试同学")
        self.assertEqual(order["item_lines"], 2)
        self.assertEqual(order["total_quantity"], 3)
        self.assertAlmostEqual(order["total_amount"], 31.50, places=2)
        by_type = {i["item_type"]: i for i in order["items"]}
        self.assertEqual(by_type["DISH"]["item_name"], "番茄炒蛋")
        self.assertAlmostEqual(by_type["DISH"]["unit_price"], 8.00, places=2)
        self.assertAlmostEqual(by_type["COMBO"]["unit_price"], 15.50, places=2)
        self.assertAlmostEqual(by_type["COMBO"]["subtotal"], 15.50, places=2)

        after = {d: self.dish(d)["stock_quantity"] for d in [5, 12, 13, 1, 15, 6]}
        self.assertEqual(after[5], before[5] - 2, "单点菜品库存应被触发器扣减 2")
        for dish_id in [12, 13, 1, 15]:
            self.assertEqual(after[dish_id], before[dish_id] - 1, f"套餐组成菜品 {dish_id} 应扣减 1")
        self.assertEqual(after[6], before[6], "未售菜品库存不应变化")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM orders"), before_orders + 1)
        total_items = self.scalar("SELECT SUM(quantity * unit_price) FROM order_item WHERE order_id=%s", [order["order_id"]])
        self.assertEqual(total_items, Decimal("31.50"))

    def test_05_insufficient_stock_rolls_back_whole_order(self):
        good_id = 9
        low_id = 8
        before_good = self.dish(good_id)["stock_quantity"]
        before_low = self.dish(low_id)["stock_quantity"]
        before_orders = self.scalar("SELECT COUNT(*) FROM orders")
        before_items = self.scalar("SELECT COUNT(*) FROM order_item")
        code, body = self.call("POST", "/api/orders", {
            "customer_name": "原子性测试",
            "items": [
                {"item_type": "DISH", "item_id": good_id, "quantity": 1},
                {"item_type": "DISH", "item_id": low_id, "quantity": before_low + 1},
            ],
        })
        self.assertEqual(code, 409)
        self.assertEqual(body["error"]["code"], "INSUFFICIENT_STOCK")
        self.assertEqual(body["error"]["details"]["dish_id"], low_id)
        self.assertEqual(body["error"]["details"]["required"], before_low + 1)
        self.assertEqual(body["error"]["details"]["available"], before_low)
        self.assertEqual(self.dish(good_id)["stock_quantity"], before_good, "先校验成功的行也必须回滚")
        self.assertEqual(self.dish(low_id)["stock_quantity"], before_low)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM orders"), before_orders)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM order_item"), before_items)

        code, body = self.call("POST", "/api/orders", {
            "customer_name": "无效套餐测试",
            "items": [{"item_type": "COMBO", "item_id": 99999, "quantity": 1}],
        })
        self.assertEqual(code, 409)
        self.assertEqual(body["error"]["code"], "COMBO_UNAVAILABLE")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM orders"), before_orders)

    def test_06_database_constraints_and_trigger_failure_atomicity(self):
        before = self.dish(8)["stock_quantity"]
        conn = self.db()
        try:
            with conn.cursor() as cur:
                with self.assertRaises((pymysql.err.IntegrityError, pymysql.err.OperationalError)) as ctx:
                    cur.execute("UPDATE dish SET stock_quantity = -1 WHERE dish_id = 8")
                self.assertEqual(ctx.exception.args[0], 3819)
        finally:
            conn.close()
        self.assertEqual(self.dish(8)["stock_quantity"], before, "CHECK 约束必须阻止库存变为负数")

        before_orders = self.scalar("SELECT COUNT(*) FROM orders")
        before_items = self.scalar("SELECT COUNT(*) FROM order_item")
        conn = self.db(autocommit=False)
        order_no = "TEST-ROLLBACK-" + uuid4().hex[:8]
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO orders (order_no, customer_name, total_amount) VALUES (%s, %s, %s)",
                            [order_no, "触发器回滚测试", Decimal("0.00")])
                order_id = cur.lastrowid
                with self.assertRaises((pymysql.err.IntegrityError, pymysql.err.OperationalError)) as ctx:
                    cur.execute(
                        """INSERT INTO order_item
                           (order_id, item_type, dish_id, combo_id, item_name, unit_price, quantity)
                           VALUES (%s, 'DISH', 8, NULL, '清蒸鲈鱼', 16.00, %s)""",
                        [order_id, before + 1],
                    )
                self.assertEqual(ctx.exception.args[0], 3819)
            conn.rollback()
        finally:
            conn.close()
        self.assertEqual(self.dish(8)["stock_quantity"], before, "触发器扣减失败后库存应恢复")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM orders WHERE order_no=%s", [order_no]), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM orders"), before_orders)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM order_item"), before_items)

    def test_07_views_match_base_table_statistics(self):
        conn = self.db()
        try:
            with conn.cursor() as cur:
                # 菜品营养视图 vs dish 基表
                cur.execute("SELECT dish_id, dish_name, calories_kcal, protein_g FROM v_dish_nutrition ORDER BY dish_id")
                view_dishes = cur.fetchall()
                cur.execute("SELECT dish_id, dish_name, calories_kcal, protein_g FROM dish WHERE is_active=1 ORDER BY dish_id")
                self.assertEqual(view_dishes, cur.fetchall())

                # 套餐营养视图 vs 菜品营养加权求和
                cur.execute("""SELECT combo_id, calories_kcal, protein_g, fat_g, carbohydrate_g, sodium_mg
                               FROM v_combo_nutrition ORDER BY combo_id""")
                view_combos = cur.fetchall()
                cur.execute("""SELECT cb.combo_id,
                                      ROUND(SUM(ci.quantity*d.calories_kcal),1) AS calories_kcal,
                                      ROUND(SUM(ci.quantity*d.protein_g),1) AS protein_g,
                                      ROUND(SUM(ci.quantity*d.fat_g),1) AS fat_g,
                                      ROUND(SUM(ci.quantity*d.carbohydrate_g),1) AS carbohydrate_g,
                                      ROUND(SUM(ci.quantity*d.sodium_mg),1) AS sodium_mg
                               FROM combo cb JOIN combo_item ci ON ci.combo_id=cb.combo_id
                               JOIN dish d ON d.dish_id=ci.dish_id WHERE cb.is_active=1
                               GROUP BY cb.combo_id ORDER BY cb.combo_id""")
                self.assertEqual(view_combos, cur.fetchall())

                # 菜品销量排行视图 vs 单点销量 + 套餐组成销量
                cur.execute("""SELECT d.dish_id,
                                      COALESCE((SELECT SUM(quantity) FROM order_item oi
                                                WHERE oi.item_type='DISH' AND oi.dish_id=d.dish_id),0) +
                                      COALESCE((SELECT SUM(oi.quantity*ci.quantity) FROM order_item oi
                                                JOIN combo_item ci ON ci.combo_id=oi.combo_id
                                                WHERE oi.item_type='COMBO' AND ci.dish_id=d.dish_id),0) AS total_qty
                               FROM dish d WHERE d.is_active=1 ORDER BY d.dish_id""")
                manual = {r["dish_id"]: r["total_qty"] for r in cur.fetchall()}
                cur.execute("SELECT dish_id, total_qty FROM v_dish_sales_ranking ORDER BY dish_id")
                view_rank = {r["dish_id"]: r["total_qty"] for r in cur.fetchall()}
                expected_rank = {k: v for k, v in manual.items() if v > 0}
                self.assertEqual(view_rank, expected_rank)

                # 套餐销量排行视图 vs 订单明细
                cur.execute("""SELECT combo_id, COALESCE(SUM(quantity),0) AS qty,
                                      COALESCE(SUM(quantity*unit_price),0.00) AS amount
                               FROM order_item WHERE item_type='COMBO' GROUP BY combo_id ORDER BY combo_id""")
                manual_sales = {r["combo_id"]: (r["qty"], r["amount"]) for r in cur.fetchall()}
                cur.execute("SELECT combo_id, total_qty, sales_amount FROM v_combo_sales_ranking ORDER BY combo_id")
                for row in cur.fetchall():
                    self.assertEqual((row["total_qty"], row["sales_amount"]), manual_sales[row["combo_id"]])

                # 分类概览
                cur.execute("SELECT COUNT(*) AS n FROM v_nutrition_by_category")
                self.assertEqual(cur.fetchone()["n"], 6)
        finally:
            conn.close()

    def test_08_concurrent_orders_never_oversell(self):
        stock = 5
        created = self.ok("POST", "/api/dishes", {
            "dish_name": "并发测试·限量酸奶碗" + uuid4().hex[:5], "category_id": 6,
            "price": 6.00, "stock_quantity": stock, "unit": "杯",
            "calories_kcal": 150.0, "protein_g": 7.0, "fat_g": 4.0,
            "carbohydrate_g": 22.0, "sodium_mg": 60.0,
        }, 201)
        dish_id = created["dish_id"]

        def place(number: int):
            status, body = self.call("POST", "/api/orders", {
                "customer_name": f"并发同学{number}",
                "items": [{"item_type": "DISH", "item_id": dish_id, "quantity": 1}],
            })
            return status, body

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(place, range(12)))
        successes = [body for status, body in results if status == 201]
        failures = [body for status, body in results if status != 201]
        self.assertEqual(len(successes), stock, msg=[(s, b.get("error")) for s, b in results])
        self.assertEqual(len(failures), 12 - stock)
        self.assertTrue(all(b["error"]["code"] == "INSUFFICIENT_STOCK" for b in failures))
        self.assertEqual(self.dish(dish_id)["stock_quantity"], 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM order_item WHERE dish_id=%s AND item_type='DISH'", [dish_id]), stock)
        self.assertEqual(self.scalar("SELECT COALESCE(SUM(quantity),0) FROM order_item WHERE dish_id=%s AND item_type='DISH'", [dish_id]), stock)
        self.assertEqual(self.scalar("SELECT MIN(stock_quantity) FROM dish WHERE dish_id=%s", [dish_id]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
