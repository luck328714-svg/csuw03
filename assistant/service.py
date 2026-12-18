import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = PROJECT_ROOT / "tools"
GEMINI_MODEL = "gemini-2.5-flash"


def _get_gemini_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    env_local = PROJECT_ROOT / ".env.local"
    if env_local.exists():
        try:
            for line in env_local.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == "GEMINI_API_KEY":
                    return v.strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


def collect_tools_knowledge() -> List[Dict[str, str]]:
    """掃描 tools/ 目錄下所有工具的 config.json 與 SPEC.md 摘要。"""
    knowledge: List[Dict[str, str]] = []
    if not TOOLS_DIR.exists():
        return knowledge

    for item in sorted(TOOLS_DIR.iterdir()):
        if not item.is_dir() or item.name.startswith(("__", ".")):
            continue
        config_path = item / "config.json"
        if not config_path.exists():
            continue
        try:
            meta = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        tool_id = meta.get("id", item.name)
        spec_text = ""
        spec_path = item / "SPEC.md"
        if spec_path.exists():
            try:
                spec_text = spec_path.read_text(encoding="utf-8")[:3500]
            except Exception:
                spec_text = ""

        knowledge.append({
            "id": tool_id,
            "name": meta.get("name", tool_id),
            "category": meta.get("category", ""),
            "description": meta.get("description", ""),
            "route_prefix": f"/tools/{tool_id}",
            "spec": spec_text,
        })
    return knowledge


def _detect_current_tool(current_path: str, knowledge: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    clean_path = (current_path or "").strip()
    for tool in knowledge:
        if clean_path.startswith(tool["route_prefix"]):
            return tool
    return None


def _build_system_prompt(current_path: str, knowledge: List[Dict[str, str]]) -> str:
    current_tool = _detect_current_tool(current_path, knowledge)
    current_hint = (
        f"使用者目前正在瀏覽的工具頁面是：「{current_tool['name']}」({current_tool['route_prefix']})。"
        if current_tool
        else f"使用者目前位於頁面：{current_path or '/'}。"
    )

    tools_summary_blocks = []
    for t in knowledge:
        block = f"### 工具：{t['name']} ({t['route_prefix']})\n簡介：{t['description']}\n"
        if t["spec"]:
            block += f"規格重點：\n{t['spec']}\n"
        tools_summary_blocks.append(block)

    return (
        "你是「我的實驗室工具箱」的專屬 AI 助手，名叫「實驗室小助手」。\n"
        "請用親切、白話的繁體中文（台灣用語）回答實驗室同仁的問題。\n"
        "遇到專有名詞（如 TEQ、TEF、ND、DL、SD、RSD、Z-score 等）時，請順手用簡短白話解釋。\n"
        "回答要條理分明、簡潔實用，不要貼長段程式碼。\n\n"
        f"{current_hint}\n\n"
        "以下是工具箱內所有可用工具的規格與說明，請優先依據這些內容回答操作問題；"
        "若同仁問一般化學分析或實驗室常識，也可以一併友善解答：\n\n"
        + "\n---\n".join(tools_summary_blocks)
    )


def _fallback_reply(message: str, current_path: str, knowledge: List[Dict[str, str]], reason: str = "") -> str:
    current_tool = _detect_current_tool(current_path, knowledge)
    msg_lower = message.lower()

    if current_tool:
        header = f"目前你正在使用「**{current_tool['name']}**」：\n{current_tool['description']}\n\n"
        if any(k in msg_lower for k in ("怎麼用", "操作", "使用", "步驟")):
            body = (
                "基本操作步驟：\n"
                "1. 在區塊一確認參數設定（或先保持預設）。\n"
                "2. 在區塊二點「一鍵載入範例」試跑，或拖曳上傳 CSV／Excel 檔（也可直接從 Excel 複製貼進表格）。\n"
                "3. 在區塊三查看計算結果表與互動圖表，最後於區塊四匯出 Excel 報表或下載 PNG 圖表。"
            )
        elif any(k in msg_lower for k in ("格式", "欄位", "檔案", "csv", "excel")):
            body = "本工具支援 `.csv`、`.xlsx` 與 `.xls` 檔案上傳，也提供「下載標準範本 (.csv)」按鈕，建議直接下載範本對齊欄位名稱最省事！"
        else:
            body = "你可以先點擊畫面上方的「一鍵載入範例」按鈕，馬上就能看到實際計算結果與圖表呈現喔！"
    else:
        names = "、".join(t["name"] for t in knowledge) if knowledge else "各類分析工具"
        header = f"歡迎使用「我的實驗室工具箱」！目前工具箱內有：{names}。\n\n"
        body = "你可以點選首頁任何一張工具卡片進入操作，或告訴我你想了解哪一個工具的用法。"

    notice = "\n\n（💡 提示：目前處於「基礎說明備援模式」，若管理員於 Vercel 環境變數設定 `GEMINI_API_KEY`，即可啟用完整 AI 自由對話。）"
    return header + body + notice


def ask_lab_assistant(
    message: str,
    current_path: str = "/",
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """呼叫 Google Gemini API 回答問題；未設定金鑰或連線異常時自動切換備援模式。"""
    knowledge = collect_tools_knowledge()
    api_key = _get_gemini_api_key()
    if not api_key:
        return {
            "reply": _fallback_reply(message, current_path, knowledge),
            "mode": "fallback",
        }

    system_prompt = _build_system_prompt(current_path, knowledge)
    contents: List[Dict[str, Any]] = []

    for turn in (history or [])[-8:]:
        role = "model" if turn.get("role") == "assistant" else "user"
        text = str(turn.get("content", "")).strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text[:1500]}]})

    contents.append({"role": "user", "parts": [{"text": message.strip()[:1500]}]})

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1024},
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts") or []
            reply_text = "".join(p.get("text", "") for p in parts).strip()
            if reply_text:
                return {"reply": reply_text, "mode": "gemini"}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, Exception):
        pass

    return {
        "reply": _fallback_reply(message, current_path, knowledge),
        "mode": "fallback",
    }
