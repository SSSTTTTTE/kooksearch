from functools import lru_cache
import os
from pathlib import Path
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "KOOK 趣味单抓取"
    app_version: str = "V0.0.2"
    host: str = "0.0.0.0"
    port: int = 3001
    data_dir: Path = Path("data")
    database_url: str = "sqlite:///data/app.sqlite3"
    session_secret: str = "change-me-in-production"
    admin_email: str = "admin@example.com"
    admin_password: str = "phase0"
    app_env: str = "development"


@lru_cache
def get_settings() -> Settings:
    settings = Settings(
        data_dir=Path(os.getenv("DATA_DIR", "data")),
        database_url=os.getenv("DATABASE_URL", "sqlite:///data/app.sqlite3"),
        session_secret=os.getenv("SESSION_SECRET", "change-me-in-production"),
        admin_email=os.getenv("ADMIN_EMAIL", "admin@example.com"),
        admin_password=os.getenv("ADMIN_PASSWORD", "phase0"),
        app_env=os.getenv("APP_ENV", "development"),
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "media").mkdir(exist_ok=True)
    (settings.data_dir / "exports").mkdir(exist_ok=True)
    (settings.data_dir / "browser_profiles").mkdir(exist_ok=True)
    if settings.app_env == "production" and settings.admin_password == "phase0":
        import warnings

        warnings.warn(
            "当前使用默认管理员密码 phase0，请在生产环境通过 ADMIN_PASSWORD 环境变量修改为强密码。",
            stacklevel=2,
        )
    return settings
