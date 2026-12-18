import os
import sys
from pathlib import Path

# 確保 Windows 下能正確載入 sqlite3 動態連結程式庫
if sys.platform == "win32":
    for p in [r"D:\Program Files\QGIS 3.44.8\bin", r"C:\Program Files\QGIS 3.44.8\bin"]:
        if os.path.exists(p):
            try:
                os.add_dll_directory(p)
            except Exception:
                pass

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker


def _load_env_local_if_needed() -> None:
    """本機開發時若未設定 DATABASE_URL，自動讀取 .env.local 裡的設定。"""
    if os.environ.get("DATABASE_URL"):
        return
    env_local = Path(__file__).resolve().parent.parent / ".env.local"
    if not env_local.exists():
        return
    try:
        for line in env_local.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k == "DATABASE_URL" and v:
                os.environ["DATABASE_URL"] = v
                break
    except Exception:
        pass


_load_env_local_if_needed()

raw_db_url = os.environ.get("DATABASE_URL", "").strip()
if raw_db_url:
    if raw_db_url.startswith("postgres://"):
        raw_db_url = raw_db_url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif raw_db_url.startswith("postgresql://"):
        raw_db_url = raw_db_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    DATABASE_URL = raw_db_url
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
else:
    if os.environ.get("VERCEL"):
        DATABASE_URL = "sqlite:////tmp/lab_toolbox.db"
    else:
        DATABASE_URL = "sqlite:///./lab_toolbox.db"
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from database import models
    Base.metadata.create_all(bind=engine)
    # 若為舊有資料庫，補齊 role 與 status 欄位
    with engine.begin() as conn:
        if DATABASE_URL.startswith("sqlite"):
            cols = [row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()]
            if "role" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'user'"))
            if "status" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'"))
        else:
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'user'"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'active'"))
