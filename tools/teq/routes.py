from datetime import datetime
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth.service import get_current_user_from_request
from database.connection import get_db
from database.models import ToolRecord
from tools.teq.service import (
    DEMO_SAMPLES_PATH,
    calculate_teq,
    export_teq_excel_bytes,
    generate_sample_template_csv,
    load_default_tef,
    parse_sample_file,
    parse_tef_file,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")

TOOL_ID = "teq"


class CalculateTeqRequest(BaseModel):
    rows: List[Dict[str, Any]]
    tef_table: Optional[List[Dict[str, Any]]] = None
    recovery_min: float = 40.0
    recovery_max: float = 120.0
    nd_mode: str = "middle"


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

    records = (
        db.query(ToolRecord)
        .filter(ToolRecord.tool_id == TOOL_ID)
        .order_by(ToolRecord.created_at.desc())
        .limit(10)
        .all()
    )

    from tools import get_registered_tools

    all_tools = get_registered_tools()
    default_tef = load_default_tef()

    return templates.TemplateResponse(
        request=request,
        name="tool_teq.html",
        context={
            "user": user,
            "meta": meta,
            "records": records,
            "all_tools": all_tools,
            "default_tef": default_tef,
        },
    )


@router.get("/api/default_tef")
def handle_get_default_tef():
    """取得預設 WHO 2005 TEF 標準表"""
    return JSONResponse(content={"success": True, "tef_table": load_default_tef()})


@router.get("/api/load_demo")
def handle_load_demo():
    """一鍵載入 DOC文件/dioxin_congeners.csv 與 WHO2005_TEF.csv 範例資料"""
    try:
        if not DEMO_SAMPLES_PATH.exists():
            raise ValueError("找不到範例檔案 DOC文件/dioxin_congeners.csv。")
        with open(DEMO_SAMPLES_PATH, "rb") as f:
            raw_rows = parse_sample_file(f.read(), DEMO_SAMPLES_PATH.name)
        tef_table = load_default_tef()
        result = calculate_teq(raw_rows, tef_table, recovery_min=40.0, recovery_max=120.0, nd_mode="middle")
        return JSONResponse(
            content={
                "success": True,
                "filename": DEMO_SAMPLES_PATH.name,
                "raw_rows": raw_rows,
                "tef_table": tef_table,
                "result": result,
            }
        )
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})


@router.get("/api/template")
def handle_download_template():
    """下載標準戴奧辛樣品 CSV 範本"""
    csv_bytes = generate_sample_template_csv()
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=Dioxin_TEQ_Template.csv"},
    )


@router.post("/api/upload_samples")
async def handle_upload_samples(file: UploadFile = File(...)):
    """解析同仁上傳的樣品 CSV / Excel 檔案"""
    try:
        content = await file.read()
        raw_rows = parse_sample_file(content, file.filename or "samples.csv")
        return JSONResponse(content={"success": True, "filename": file.filename, "raw_rows": raw_rows})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"解析樣品檔案失敗: {str(e)}"})


@router.post("/api/upload_tef")
async def handle_upload_tef(file: UploadFile = File(...)):
    """上傳替換自訂 TEF 標準表"""
    try:
        content = await file.read()
        tef_table = parse_tef_file(content, file.filename or "custom_tef.csv")
        return JSONResponse(content={"success": True, "filename": file.filename, "tef_table": tef_table})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"解析 TEF 標準檔失敗: {str(e)}"})


@router.post("/api/calculate")
def handle_calculate(payload: CalculateTeqRequest):
    """計算戴奧辛 TEQ（含 Lower/Middle/Upper 與 13C 回收率品管檢查）"""
    try:
        if not payload.rows:
            raise ValueError("請至少輸入一筆樣品同源物資料。")
        result = calculate_teq(
            rows=payload.rows,
            tef_list=payload.tef_table,
            recovery_min=payload.recovery_min,
            recovery_max=payload.recovery_max,
            nd_mode=payload.nd_mode,
        )
        return JSONResponse(content={"success": True, "result": result})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})


@router.post("/api/export")
def handle_export(payload: Dict[str, Any]):
    """匯出三工作表 Excel 報表"""
    try:
        if "result" in payload and isinstance(payload["result"], dict):
            calc_result = payload["result"]
        elif "sample_summaries" in payload and "detailed_rows" in payload:
            calc_result = payload
        else:
            rows = payload.get("rows", [])
            if not rows:
                raise ValueError("沒有可匯出的計算結果。")
            calc_result = calculate_teq(
                rows=rows,
                tef_list=payload.get("tef_table"),
                recovery_min=float(payload.get("recovery_min", 40.0)),
                recovery_max=float(payload.get("recovery_max", 120.0)),
                nd_mode=str(payload.get("nd_mode", "middle")),
            )

        excel_bytes = export_teq_excel_bytes(calc_result)
        filename = f"Dioxin_TEQ_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        return StreamingResponse(
            io.BytesIO(excel_bytes),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/save")
def handle_save_record(
    payload: SaveRecordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """儲存戴奧辛 TEQ 計算紀錄至實驗室共享資料庫"""
    user = get_current_user_from_request(request, db)
    creator = (
        payload.creator_name.strip()
        if (payload.creator_name and payload.creator_name.strip())
        else (user.full_name if user else "實驗室同仁")
    )

    record = ToolRecord(
        tool_id=TOOL_ID,
        title=payload.title.strip() or "未命名戴奧辛 TEQ 分析",
        creator_name=creator,
        parameters=payload.parameters or {},
        results=payload.results,
        notes=payload.notes,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return JSONResponse(
        content={
            "success": True,
            "record_id": record.id,
            "creator": record.creator_name,
            "created_at": record.created_at.strftime("%Y-%m-%d %H:%M"),
        }
    )
