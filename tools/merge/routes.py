from datetime import datetime
import io
import json
from pathlib import Path
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Request, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import ToolRecord
from auth.service import get_current_user_from_request
from tools.merge.service import (
    DEFAULT_PESTICIDE_LIMITS,
    parse_limits_csv,
    parse_batch_csv,
    process_merge_and_evaluate,
    export_merged_excel_bytes
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")

TOOL_ID = "merge"

class SaveRecordRequest(BaseModel):
    title: str
    creator_name: Optional[str] = "實驗室同仁"
    parameters: Optional[Dict[str, Any]] = None
    results: Dict[str, Any]
    notes: Optional[str] = ""

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def get_tool_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)

    config_path = Path(__file__).parent / "config.json"
    with open(config_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    # 取得歷史全實驗室共享紀錄（前 10 筆）
    records = db.query(ToolRecord).filter(
        ToolRecord.tool_id == TOOL_ID
    ).order_by(ToolRecord.created_at.desc()).limit(10).all()

    from tools import get_registered_tools
    all_tools = get_registered_tools()

    return templates.TemplateResponse(
        request=request,
        name="tool_merge.html",
        context={
            "user": user,
            "meta": meta,
            "records": records,
            "all_tools": all_tools,
            "default_limits": DEFAULT_PESTICIDE_LIMITS
        }
    )

@router.get("/api/load_demo")
def handle_load_demo():
    """自動自 DOC2 資料夾載入三週蔬菜批次檔與農藥標準檔"""
    try:
        base_doc2 = Path(__file__).resolve().parent.parent.parent / "DOC2"
        if not base_doc2.exists():
            base_doc2 = Path(__file__).resolve().parent.parent.parent / "DOC文件"

        # 1. 讀取 limits
        limits_file = base_doc2 / "pesticide_limits.csv"
        limits = DEFAULT_PESTICIDE_LIMITS
        if limits_file.exists():
            with open(limits_file, "rb") as f:
                limits = parse_limits_csv(f.read())

        # 2. 讀取批次檔案
        all_records = []
        loaded_files = []
        for batch_p in sorted(base_doc2.glob("batch_*.csv")):
            with open(batch_p, "rb") as f:
                recs = parse_batch_csv(f.read(), batch_p.name)
                all_records.extend(recs)
                loaded_files.append(batch_p.name)

        if not all_records:
            raise ValueError("DOC2 中未找到有效的 batch_*.csv 批次檔案！")

        merged_result = process_merge_and_evaluate(all_records, limits)

        return JSONResponse(content={
            "success": True,
            "loaded_files": loaded_files,
            "data": merged_result
        })
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})

@router.post("/api/upload_batches")
async def handle_upload_batches(
    files: List[UploadFile] = File(...),
    limits_file: Optional[UploadFile] = File(None)
):
    """接收同仁上傳之多個批次檔與自訂標準檔"""
    try:
        limits = DEFAULT_PESTICIDE_LIMITS
        if limits_file and limits_file.filename:
            l_content = await limits_file.read()
            limits = parse_limits_csv(l_content)

        all_records = []
        loaded_filenames = []
        for f in files:
            content = await f.read()
            recs = parse_batch_csv(content, f.filename)
            all_records.extend(recs)
            loaded_filenames.append(f.filename)

        if not all_records:
            raise ValueError("未能自上傳檔案中解析出任何有效檢驗數據！")

        merged_result = process_merge_and_evaluate(all_records, limits)

        return JSONResponse(content={
            "success": True,
            "loaded_files": loaded_filenames,
            "data": merged_result
        })
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"整合檔案失敗: {str(e)}"})

@router.post("/api/export")
def handle_export(payload: Dict[str, Any]):
    """匯出雙工作表 Excel 報表"""
    try:
        excel_bytes = export_merged_excel_bytes(payload)
        filename = f"Pesticide_Merged_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return StreamingResponse(
            io.BytesIO(excel_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/save")
def handle_save_record(
    payload: SaveRecordRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """一鍵儲存彙整結果至全實驗室共享資料庫"""
    user = get_current_user_from_request(request, db)
    creator = payload.creator_name.strip() if (payload.creator_name and payload.creator_name.strip()) else (user.full_name if user else "實驗室同仁")

    record = ToolRecord(
        tool_id=TOOL_ID,
        title=payload.title.strip() or "未命名多批次農殘彙整",
        creator_name=creator,
        parameters=payload.parameters or {},
        results=payload.results,
        notes=payload.notes
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return JSONResponse(content={
        "success": True,
        "record_id": record.id,
        "creator": record.creator_name,
        "created_at": record.created_at.strftime("%Y-%m-%d %H:%M")
    })
