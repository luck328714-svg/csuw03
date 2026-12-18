from typing import Dict, List, Optional
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from assistant.service import ask_lab_assistant

router = APIRouter(prefix="/api/assistant", tags=["實驗室小助手"])


class AssistantChatRequest(BaseModel):
    message: str
    current_path: Optional[str] = "/"
    history: Optional[List[Dict[str, str]]] = None


@router.post("/chat")
def handle_assistant_chat(payload: AssistantChatRequest):
    msg = (payload.message or "").strip()
    if not msg:
        return JSONResponse(status_code=400, content={"success": False, "error": "請輸入你想詢問的問題"})
    if len(msg) > 1500:
        return JSONResponse(status_code=400, content={"success": False, "error": "單次提問字數請勿超過 1500 字"})

    res = ask_lab_assistant(
        message=msg,
        current_path=payload.current_path or "/",
        history=payload.history,
    )
    return JSONResponse(content={"success": True, "reply": res["reply"], "mode": res["mode"]})
