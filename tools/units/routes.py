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
from tools.units.service import (
    convert_batch_samples,
    parse_uploaded_file,
    export_conversion_to_excel
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")

TOOL_ID = "units"

class SampleRow(BaseModel):
    sample_id: str
    sample_type: str = "水樣"
    element: Optional[str] = ""
    raw_concentration: Optional[Any] = None
    unit: str = "ug/L"
    dilution_factor: Optional[Any] = 1.0
    final_volume_ml: Optional[Any] = None
    sample_weight_g: Optional[Any] = None

class ConvertRequest(BaseModel):
    items: List[SampleRow]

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
        name="tool_units.html",
        context={
            "user": user,
            "meta": meta,
            "records": records,
            "all_tools": all_tools
        }
    )

@router.post("/api/convert")
def handle_convert(payload: ConvertRequest):
    """執行批次樣品換算"""
    try:
        raw_items = [row.dict() for row in payload.items]
        res = convert_batch_samples(raw_items)
        return JSONResponse(content={"success": True, "data": res})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})

@router.post("/api/upload")
async def handle_file_upload(file: UploadFile = File(...)):
    """解析同仁上傳的 Excel 或 CSV 檔案"""
    try:
        contents = await file.read()
        records = parse_uploaded_file(contents, file.filename)
        if not records:
            raise ValueError("未能自檔案中解析出有效樣品資料！")
        return JSONResponse(content={"success": True, "items": records, "filename": file.filename})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"解析檔案失敗: {str(e)}"})

@router.post("/api/export")
def handle_export(payload: Dict[str, Any]):
    """匯出格式化 Excel 試算表"""
    try:
        items = payload.get("items", [])
        if not items:
            raise ValueError("無資料可匯出！")
        excel_bytes = export_conversion_to_excel(items)
        filename = f"Dilution_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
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
    """一鍵儲存換算結果至全實驗室共享資料庫"""
    user = get_current_user_from_request(request, db)
    creator = payload.creator_name.strip() if (payload.creator_name and payload.creator_name.strip()) else (user.full_name if user else "實驗室同仁")

    record = ToolRecord(
        tool_id=TOOL_ID,
        title=payload.title.strip() or "未命名稀釋換算批次",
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
