from datetime import datetime
import io
import json
from pathlib import Path
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Request, Response, UploadFile, File, Form, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.orm import Session
import pandas as pd

from database.connection import get_db
from database.models import ToolRecord, User
from auth.service import get_current_user_from_request
from tools.icp_ms_calibration.service import calculate_calibration_curve, export_to_excel_bytes

router = APIRouter()
templates = Jinja2Templates(directory="templates")

TOOL_ID = "icp_ms_calibration"

class StandardPoint(BaseModel):
    concentration: float
    signal: float

class UnknownSample(BaseModel):
    sample_id: str
    signal: float
    dilution_factor: float = 1.0

class CalculationRequest(BaseModel):
    title: Optional[str] = "ICP-MS 檢量線計算"
    force_zero: bool = False
    standards: List[StandardPoint]
    unknowns: Optional[List[UnknownSample]] = []
    notes: Optional[str] = ""

class SaveRecordRequest(BaseModel):
    title: str
    creator_name: Optional[str] = "實驗室同仁"
    parameters: Dict[str, Any]
    results: Dict[str, Any]
    notes: Optional[str] = ""

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def get_tool_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_request(request, db)
    
    # 載入本工具之元數據
    config_path = Path(__file__).parent / "config.json"
    with open(config_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    # 取得歷史全實驗室共享紀錄（前 10 筆）
    records = db.query(ToolRecord).filter(
        ToolRecord.tool_id == TOOL_ID
    ).order_by(ToolRecord.created_at.desc()).limit(10).all()

    # 取得所有註冊工具以供側邊/頂部導覽切換
    from tools import get_registered_tools
    all_tools = get_registered_tools()

    return templates.TemplateResponse(
        request=request,
        name="tool_icp_ms.html", 
        context={
            "user": user,
            "meta": meta,
            "records": records,
            "all_tools": all_tools
        }
    )

@router.post("/api/calculate")
def handle_calculate(payload: CalculationRequest):
    try:
        standards_data = [{"concentration": s.concentration, "signal": s.signal} for s in payload.standards]
        unknowns_data = [
            {"sample_id": u.sample_id, "signal": u.signal, "dilution_factor": u.dilution_factor}
            for u in payload.unknowns
        ] if payload.unknowns else []

        result = calculate_calibration_curve(
            standards=standards_data,
            unknowns=unknowns_data,
            force_zero=payload.force_zero
        )
        return JSONResponse(content={"success": True, "data": result})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": str(e)})

@router.post("/api/upload")
async def handle_excel_upload(file: UploadFile = File(...)):
    """解析使用者上傳之 Excel / CSV 檔案"""
    try:
        contents = await file.read()
        filename = file.filename.lower()
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(contents))
        else:
            df = pd.read_excel(io.BytesIO(contents))
        
        # 智慧欄位比對
        cols = {str(c).strip().lower(): c for c in df.columns}
        
        # 尋找濃度欄位與訊號欄位
        conc_col = next((cols[k] for k in cols if any(w in k for w in ["conc", "濃度", "ppm", "ppb", "x"])), None)
        sig_col = next((cols[k] for k in cols if any(w in k for w in ["sig", "cps", "intensity", "訊號", "強度", "y"])), None)

        if not conc_col or not sig_col:
            # 預設前兩欄為 x, y
            if len(df.columns) >= 2:
                conc_col = df.columns[0]
                sig_col = df.columns[1]
            else:
                raise ValueError("檔案欄位不足，請確保包含『濃度』與『儀器訊號』兩欄！")

        standards = []
        for _, row in df.iterrows():
            try:
                c_val = float(row[conc_col])
                s_val = float(row[sig_col])
                if not pd.isna(c_val) and not pd.isna(s_val):
                    standards.append({"concentration": c_val, "signal": s_val})
            except Exception:
                continue

        if len(standards) < 3:
            raise ValueError("有效數據列不足 3 筆，請檢查檔案格式！")

        return JSONResponse(content={"success": True, "standards": standards})
    except Exception as e:
        return JSONResponse(status_code=400, content={"success": False, "error": f"解析檔案失敗: {str(e)}"})

@router.post("/api/export")
def handle_export_excel(payload: Dict[str, Any]):
    """匯出格式化 Excel 報表"""
    try:
        excel_bytes = export_to_excel_bytes(payload)
        filename = f"ICP_MS_Calibration_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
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
    """一鍵儲存計算結果至全實驗室共享資料庫 (免登入即可儲存)"""
    user = get_current_user_from_request(request, db)
    creator = payload.creator_name.strip() if (payload.creator_name and payload.creator_name.strip()) else (user.full_name if user else "實驗室同仁")

    record = ToolRecord(
        tool_id=TOOL_ID,
        title=payload.title.strip() or "未命名 ICP-MS 分析",
        creator_name=creator,
        parameters=payload.parameters,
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
