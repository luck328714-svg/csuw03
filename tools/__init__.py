import importlib
import json
from pathlib import Path
from typing import List, Dict, Any
from fastapi import FastAPI

REGISTERED_TOOLS: List[Dict[str, Any]] = []

def load_and_register_tools(app: FastAPI):
    """
    動態掃描 tools/ 目錄下的所有子資料夾：
    只要子目錄內含有 config.json 與 routes.py，系統便會自動將其掛載為獨立工具路由，
    並於首頁儀表板自動生成卡片，無須修改核心程式碼！
    """
    global REGISTERED_TOOLS
    REGISTERED_TOOLS.clear()
    
    current_dir = Path(__file__).resolve().parent

    for item in sorted(current_dir.iterdir()):
        if item.is_dir() and not item.name.startswith("__") and not item.name.startswith("."):
            config_file = item / "config.json"
            if config_file.exists():
                try:
                    with open(config_file, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    
                    tool_id = meta.get("id", item.name)
                    meta["folder_name"] = item.name
                    meta["route_prefix"] = f"/tools/{tool_id}"
                    
                    # 動態載入 routes.py
                    routes_path = item / "routes.py"
                    if routes_path.exists():
                        module_name = f"tools.{item.name}.routes"
                        mod = importlib.import_module(module_name)
                        if hasattr(mod, "router"):
                            app.include_router(mod.router, prefix=meta["route_prefix"], tags=[meta.get("name", tool_id)])
                    
                    REGISTERED_TOOLS.append(meta)
                except Exception as e:
                    print(f"[Tools Loader] 載入工具 '{item.name}' 失敗: {e}")

def get_registered_tools() -> List[Dict[str, Any]]:
    return REGISTERED_TOOLS
