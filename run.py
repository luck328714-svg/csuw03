import os
import sys
from pathlib import Path

# 確保 Windows 下能正確載入動態庫
if sys.platform == "win32":
    for p in [r"D:\Program Files\QGIS 3.44.8\bin", r"C:\Program Files\QGIS 3.44.8\bin"]:
        if os.path.exists(p):
            try:
                os.add_dll_directory(p)
            except Exception:
                pass

from fastapi import FastAPI, Request, Depends, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from database.connection import init_db, get_db
from database.models import ToolRecord
from auth.routes import router as auth_router
from auth.service import get_current_user_from_request
from tools import load_and_register_tools, get_registered_tools

# 1. 初始化資料庫資料表 (SQLite)
init_db()

# 2. 建立主應用程式
app = FastAPI(
    title="我的實驗室工具箱 (Lab Toolbox)",
    description="專為化學分析與實驗室同仁打造之模組化工具平台",
    version="1.0.0"
)

# 3. 掛載靜態資源目錄 (若有自訂檔案)
static_dir = Path(__file__).resolve().parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# 4. 註冊身分驗證路由 (登入、註冊、登出)
app.include_router(auth_router)

# 5. 自動掃描並掛載 tools/ 目錄下的所有實驗室工具
load_and_register_tools(app)

templates = Jinja2Templates(directory="templates")

# 6. 首頁儀表板路由
@app.get("/", response_class=HTMLResponse)
def index_dashboard(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    # 取得動態註冊之所有工具清單
    tools = get_registered_tools()

    # 取得全實驗室最近共享紀錄 (前 15 筆)
    recent_records = db.query(ToolRecord).order_by(ToolRecord.created_at.desc()).limit(15).all()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "user": user,
            "tools": tools,
            "all_tools": tools,
            "recent_records": recent_records
        }
    )

# 7. SPEC.md 規範檢視路由
@app.get("/spec", response_class=HTMLResponse)
def view_spec(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    spec_path = Path(__file__).resolve().parent / "SPEC.md"
    content = ""
    if spec_path.exists():
        with open(spec_path, "r", encoding="utf-8") as f:
            content = f.read()

    return templates.TemplateResponse(
        "base.html",
        {
            "request": request,
            "user": user,
            "all_tools": get_registered_tools(),
            "custom_content": f"<div class='bg-white p-8 rounded-xl border border-slate-200 shadow-sm prose max-w-none text-xs font-mono whitespace-pre-wrap'>{content}</div>"
        }
    )

if __name__ == "__main__":
    import uvicorn
    print("\n=======================================================")
    print("🔬 我的實驗室工具箱 (Lab Toolbox) 正在啟動中...")
    print("📍 請於瀏覽器打開網址: http://localhost:8000")
    print("=======================================================\n")
    uvicorn.run("run:app", host="0.0.0.0", port=8000, reload=False)
