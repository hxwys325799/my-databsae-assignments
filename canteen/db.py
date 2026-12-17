"""数据库连接、事务边界与通用查询辅助。"""

from contextlib import contextmanager
from typing import Any, Iterable

import pymysql
from pymysql.cursors import DictCursor

from .config import Settings
from .errors import ApiError


def connect(settings: Settings, autocommit: bool = True):
    """建立 PyMySQL 连接；连接失败转换为友好的 503 错误。"""
    try:
        return pymysql.connect(
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            database=settings.db_name,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=autocommit,
            connect_timeout=5,
            read_timeout=15,
            write_timeout=15,
        )
    except pymysql.MySQLError as exc:
        raise ApiError(
            503,
            "DATABASE_UNAVAILABLE",
            "无法连接数据库，请确认 MySQL 已启动且配置正确。",
        ) from exc


@contextmanager
def connection(settings: Settings):
    conn = connect(settings)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(settings: Settings):
    """订单、套餐写入的显式事务：正常提交，任何异常整体回滚。"""
    conn = connect(settings, autocommit=False)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_all(conn, sql: str, params: Iterable[Any] | None = None) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params) if params is not None else None)
        return list(cur.fetchall())


def fetch_one(conn, sql: str, params: Iterable[Any] | None = None) -> dict | None:
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params) if params is not None else None)
        return cur.fetchone()


def execute(conn, sql: str, params: Iterable[Any] | None = None) -> int:
    """执行写语句并返回 lastrowid。"""
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params) if params is not None else None)
        return cur.lastrowid


def execute_rowcount(conn, sql: str, params: Iterable[Any] | None = None) -> int:
    with conn.cursor() as cur:
        return cur.execute(sql, tuple(params) if params is not None else None)
