"""应用配置：优先读取环境变量，也支持项目根目录下的 .env 文件。"""

from dataclasses import dataclass
from pathlib import Path
import os


PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"


def load_dotenv(path: Path | None = None) -> None:
    """极简 .env 读取器；已存在的进程环境变量优先级更高。"""
    env_path = path or PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "canteen_nutrition"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    static_dir: Path = STATIC_DIR

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            db_host=env.get("DB_HOST", cls.db_host),
            db_port=int(env.get("DB_PORT", str(cls.db_port))),
            db_user=env.get("DB_USER", cls.db_user),
            db_password=env.get("DB_PASSWORD", cls.db_password),
            db_name=env.get("DB_NAME", cls.db_name),
            app_host=env.get("APP_HOST", cls.app_host),
            app_port=int(env.get("APP_PORT", str(cls.app_port))),
        )
