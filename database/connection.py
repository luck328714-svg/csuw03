import os
import sys

# 確保 Windows 下能正確載入 sqlite3 動態連結程式庫
if sys.platform == "win32":
    for p in [r"D:\Program Files\QGIS 3.44.8\bin", r"C:\Program Files\QGIS 3.44.8\bin"]:
        if os.path.exists(p):
            try:
                os.add_dll_directory(p)
            except Exception:
                pass

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

if os.environ.get("VERCEL"):
    DATABASE_URL = "sqlite:////tmp/lab_toolbox.db"
else:
    DATABASE_URL = "sqlite:///./lab_toolbox.db"

engine = create_engine(
    DATABASE_URL, connect_args={"check_same_thread": False}
)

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
