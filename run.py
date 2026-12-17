"""启动校园食堂菜品营养与订单管理系统。

用法：
    python run.py                 # 默认 http://127.0.0.1:8000
    python run.py --port 8080
"""

import argparse
import sys

from canteen.config import Settings, load_dotenv
from canteen.server import create_server


def main() -> None:
    load_dotenv()
    base = Settings.from_env()
    parser = argparse.ArgumentParser(description="校园食堂菜品营养与订单管理系统")
    parser.add_argument("--host", default=base.app_host, help="监听地址")
    parser.add_argument("--port", type=int, default=base.app_port, help="监听端口")
    parser.add_argument("--db-port", type=int, default=base.db_port, help="MySQL 端口")
    args = parser.parse_args()

    settings = Settings(
        db_host=base.db_host,
        db_port=args.db_port,
        db_user=base.db_user,
        db_password=base.db_password,
        db_name=base.db_name,
        app_host=args.host,
        app_port=args.port,
        static_dir=base.static_dir,
    )
    server = create_server(settings)
    print("=" * 56)
    print("  校园食堂菜品营养与订单管理系统")
    print(f"  访问地址：http://{args.host}:{args.port}")
    print(f"  数据库：{settings.db_user}@{settings.db_host}:{settings.db_port}/{settings.db_name}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 56, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务……")
    finally:
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # 启动阶段给出可读提示
        print(f"启动失败：{exc}", file=sys.stderr)
        raise
