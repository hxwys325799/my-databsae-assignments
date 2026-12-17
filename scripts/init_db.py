"""一键初始化 MySQL 数据库：建库建表 → 触发器 → 视图 → 演示数据。

用法：
    python scripts/init_db.py --port 3306 --user root --password your_password

警告：会先 DROP 再 CREATE 目标数据库（默认 canteen_nutrition）。
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

import pymysql


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from canteen.config import load_dotenv  # noqa: E402


SQL_FILES = ["schema.sql", "triggers.sql", "views.sql", "seed.sql"]


def split_sql_script(text: str) -> list[str]:
    """按 DELIMITER 规则拆分脚本，保留触发器 BEGIN…END 为一个语句。"""
    statements: list[str] = []
    buffer: list[str] = []
    delimiter = ";"
    quote: str | None = None
    block_comment = False

    def scan_state(line: str) -> None:
        nonlocal quote, block_comment
        i = 0
        while i < len(line):
            ch = line[i]
            nxt = line[i + 1] if i + 1 < len(line) else ""
            if block_comment:
                if ch == "*" and nxt == "/":
                    block_comment = False
                    i += 2
                else:
                    i += 1
                continue
            if quote:
                if ch == "\\":
                    i += 2
                    continue
                if ch == quote:
                    if nxt == quote:  # SQL 中转义的 ''
                        i += 2
                        continue
                    quote = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                quote = ch
            elif ch == "/" and nxt == "*":
                block_comment = True
                i += 2
                continue
            elif ch == "-" and nxt == "-" and (i + 2 == len(line) or line[i + 2].isspace()):
                break
            i += 1

    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if not quote and not block_comment and upper.startswith("DELIMITER "):
            delimiter = stripped.split(None, 1)[1].strip()
            buffer.clear()
            continue
        buffer.append(line)
        scan_state(line)
        if not quote and not block_comment and stripped.endswith(delimiter):
            raw = "\n".join(buffer).rstrip()
            body = raw[: -len(delimiter)].strip()
            meaningful = any(
                part.strip() and not part.strip().startswith("--")
                for part in body.splitlines()
            )
            if meaningful:
                statements.append(body)
            buffer.clear()
    if any(part.strip() for part in buffer):
        raise ValueError("SQL 脚本末尾存在未结束的语句")
    return statements


def init_database(args: argparse.Namespace) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_]+", args.database):
        raise SystemExit("数据库名只能包含字母、数字和下划线")
    try:
        conn = pymysql.connect(
            host=args.host,
            port=args.port,
            user=args.user,
            password=args.password,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=8,
        )
    except pymysql.MySQLError as exc:
        raise SystemExit(
            f"无法连接 MySQL {args.user}@{args.host}:{args.port}：{exc}\n"
            "请检查服务是否启动、端口/密码是否正确。"
        ) from exc

    total = 0
    try:
        with conn.cursor() as cur:
            for filename in SQL_FILES:
                path = PROJECT_ROOT / "database" / filename
                raw = path.read_text(encoding="utf-8")
                script = re.sub(r"\bcanteen_nutrition\b", args.database, raw)
                statements = split_sql_script(script)
                for number, statement in enumerate(statements, 1):
                    try:
                        cur.execute(statement)
                    except pymysql.MySQLError as exc:
                        raise RuntimeError(f"{filename} 第 {number} 条语句失败：{exc}") from exc
                total += len(statements)
                print(f"[OK] {filename}: {len(statements)} 条语句")
    finally:
        conn.close()
    print(f"数据库 {args.database} 初始化完成，共执行 {total} 条语句。")


def main() -> None:
    load_dotenv()
    import os

    parser = argparse.ArgumentParser(description="初始化校园食堂数据库（会重置目标库）")
    parser.add_argument("--host", default=os.getenv("DB_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("DB_PORT", "3306")))
    parser.add_argument("--user", default=os.getenv("DB_USER", "root"))
    parser.add_argument("--password", default=os.getenv("DB_PASSWORD", ""))
    parser.add_argument("--database", default=os.getenv("DB_NAME", "canteen_nutrition"))
    init_database(parser.parse_args())


if __name__ == "__main__":
    main()
