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
from tools.qc.service import (
    DEMO_QC_PATH,
    calculate_qc,
    export_qc_excel_bytes,
    generate_qc_template_csv,
    parse_qc_file,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")

TOOL_ID = "qc"


class CalculateQcRequest(BaseModel):
    rows: List[Dict[str, Any]]
    use_fixed_limits: bool = False
    fixed_min: float = 80.0
    fixed_max: float = 120.0
    enable_run_7: bool = True
    enable_trend_6: bool = True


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

    return templates.TemplateResponse(
        request=request,
        name="tool_qc.html",
        context={
            "user": user,
            "meta": meta,
            "records": records,
            "all_tools": all_tools,
        },
    )


@router.get("/api/load_demo")
def handle_load_demo():
    """一鍵載入 DOC文件/lcs_pb_recovery.csv 範例資料"""
    try:
        if not DEMO_QC_PATH.exists():
            raise ValueError("找不到範例檔案 DOC文件/lcs_pb_recovery.csv。")
        with open(DEMO_QC_PATH, "rb") as f:
            raw_rows = parse_qc_file(f.read(), DEMO_QC_PATH.name)
        result = calculate_qc(
            raw_rows,
            use_fixed_limits=False,
            fixed_min=80.0,
            fixed_max=120.0,
            enable_run_7=True,
            enable_trend_6=True,
        )
        return JSONResponse(
            content={
                "success": True,
                "filename": DEMO_QC_PATH.name,
                "raw_rows": raw_rows,
                "result": result,
            }
        )
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})


@router.get("/api/template")
def handle_download_template():
    """下載標準 QC 管制圖 CSV 範本"""
    csv_bytes = generate_qc_template_csv()
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=QC_Control_Chart_Template.csv"},
    )


@router.post("/api/upload")
async def handle_upload(file: UploadFile = File(...)):
    """解析同仁上傳的 CSV / Excel 品管回收率檔"""
    try:
        content = await file.read()
        raw_rows = parse_qc_file(content, file.filename or "qc_data.csv")
        return JSONResponse(content={"success": True, "filename": file.filename, "raw_rows": raw_rows})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"解析檔案失敗: {str(e)}"})


@router.post("/api/calculate")
def handle_calculate(payload: CalculateQcRequest):
    """執行 QC 管制界線與趨勢異常計算"""
    try:
        if not payload.rows:
            raise ValueError("請至少輸入一筆品管回收率資料。")
        result = calculate_qc(
            rows=payload.rows,
            use_fixed_limits=payload.use_fixed_limits,
            fixed_min=payload.fixed_min,
            fixed_max=payload.fixed_max,
            enable_run_7=payload.enable_run_7,
            enable_trend_6=payload.enable_trend_6,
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
        elif "groups" in payload and "group_keys" in payload:
            calc_result = payload
        else:
            rows = payload.get("rows", [])
            if not rows:
                raise ValueError("沒有可匯出的計算結果。")
            calc_result = calculate_qc(
                rows=rows,
                use_fixed_limits=bool(payload.get("use_fixed_limits", False)),
                fixed_min=float(payload.get("fixed_min", 80.0)),
                fixed_max=float(payload.get("fixed_max", 120.0)),
                enable_run_7=bool(payload.get("enable_run_7", True)),
                enable_trend_6=bool(payload.get("enable_trend_6", True)),
            )

        excel_bytes = export_qc_excel_bytes(calc_result)
        filename = f"QC_Control_Chart_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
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
    """儲存 QC 管制圖分析紀錄至實驗室共享資料庫"""
    user = get_current_user_from_request(request, db)
    creator = (
        payload.creator_name.strip()
        if (payload.creator_name and payload.creator_name.strip())
        else (user.full_name if user else "實驗室同仁")
    )

    record = ToolRecord(
        tool_id=TOOL_ID,
        title=payload.title.strip() or "未命名 QC 管制圖分析",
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
