import io
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd

# 智慧單位正規化係數字典 (目標基準: ug/L 或 ppb)
UNIT_CONVERSION_MAP = {
    # 微克級 (係數 1.0)
    "ug/l": 1.0,
    "µg/l": 1.0,
    "μg/l": 1.0,
    "ppb": 1.0,
    "ng/ml": 1.0,
    # 毫克級 (係數 1000.0)
    "mg/l": 1000.0,
    "ppm": 1000.0,
}

def normalize_unit_and_factor(unit_str: str) -> Tuple[float, str, bool]:
    """
    正規化單位字串並取得換算至 ug/L 的係數。
    回傳: (係數, 正規化單位名稱, 是否已知單位)
    """
    if not unit_str:
        return 1.0, "ug/L", True

    clean = str(unit_str).strip().lower()
    # 替換特殊微符號
    clean = clean.replace("µ", "u").replace("μ", "u")

    if clean in ["ug/l", "ppb", "ng/ml"]:
        return 1.0, "µg/L", True
    elif clean in ["mg/l", "ppm"]:
        return 1000.0, "mg/L", True
    else:
        # 未知單位，預設係數 1.0 並標註警告
        return 1.0, unit_str.strip(), False

def convert_sample_record(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    單筆樣品換算核心函式 (寬容模式，不拋錯中斷)
    """
    sample_id = str(row.get("sample_id", "")).strip()
    sample_type = str(row.get("sample_type", "水樣")).strip()
    element = str(row.get("element", "")).strip()
    raw_unit = str(row.get("unit", "ug/L")).strip()

    # 1. 稀釋倍數防呆處理 (若缺失或 <= 0 預設補為 1.0)
    try:
        raw_df = row.get("dilution_factor")
        df = float(raw_df) if raw_df is not None and str(raw_df).strip() != "" else 1.0
        if df <= 0:
            df = 1.0
    except Exception:
        df = 1.0

    # 2. 定容體積與樣品重處理
    v_val: Optional[float] = None
    m_val: Optional[float] = None
    try:
        raw_v = row.get("final_volume_ml")
        if raw_v is not None and str(raw_v).strip() != "":
            v_val = float(raw_v)
    except Exception:
        v_val = None

    try:
        raw_m = row.get("sample_weight_g")
        if raw_m is not None and str(raw_m).strip() != "":
            m_val = float(raw_m)
    except Exception:
        m_val = None

    # 3. 單位正規化
    factor, norm_unit, is_known_unit = normalize_unit_and_factor(raw_unit)

    # 4. 上機濃度轉換
    raw_conc_str = row.get("raw_concentration")
    if raw_conc_str is None or str(raw_conc_str).strip() == "":
        return {
            "sample_id": sample_id,
            "sample_type": sample_type,
            "element": element,
            "raw_concentration": None,
            "raw_unit": raw_unit,
            "dilution_factor": df,
            "final_volume_ml": v_val,
            "sample_weight_g": m_val,
            "base_concentration_ug_l": None,
            "report_concentration": None,
            "report_unit": "µg/L" if "水" in sample_type else "mg/kg",
            "status": "missing_conc",
            "status_text": "上機濃度缺失 (待補填)",
            "is_converted": False
        }

    try:
        raw_conc = float(raw_conc_str)
    except Exception:
        return {
            "sample_id": sample_id,
            "sample_type": sample_type,
            "element": element,
            "raw_concentration": raw_conc_str,
            "raw_unit": raw_unit,
            "dilution_factor": df,
            "final_volume_ml": v_val,
            "sample_weight_g": m_val,
            "base_concentration_ug_l": None,
            "report_concentration": None,
            "report_unit": "µg/L" if "水" in sample_type else "mg/kg",
            "status": "invalid_num",
            "status_text": "濃度非有效數字",
            "is_converted": False
        }

    # 基準微克濃度
    base_ug_l = raw_conc * factor

    # 5. 基質分流計算
    is_water = ("水" in sample_type) or (sample_type.lower() == "water")

    if is_water:
        # 水樣公式: 上機基準濃度 * DF
        report_conc = base_ug_l * df
        report_unit = "µg/L"
        status = "normal"
        status_text = "正常換算"
    else:
        # 土壤 / 食品公式: (上機基準濃度 * DF * V) / (m * 1000)
        report_unit = "mg/kg"
        if v_val is None or m_val is None or m_val <= 0:
            return {
                "sample_id": sample_id,
                "sample_type": sample_type,
                "element": element,
                "raw_concentration": raw_conc,
                "raw_unit": raw_unit,
                "dilution_factor": df,
                "final_volume_ml": v_val,
                "sample_weight_g": m_val,
                "base_concentration_ug_l": round(base_ug_l, 4),
                "report_concentration": None,
                "report_unit": report_unit,
                "status": "missing_params",
                "status_text": "缺少定容體積或樣品重",
                "is_converted": False
            }
        
        report_conc = (base_ug_l * df * v_val) / (m_val * 1000.0)
        status = "normal"
        status_text = "正常換算"

    if factor != 1.0:
        status_text += f" (已自動由 {raw_unit} 換算)"

    return {
        "sample_id": sample_id,
        "sample_type": sample_type,
        "element": element,
        "raw_concentration": raw_conc,
        "raw_unit": raw_unit,
        "dilution_factor": df,
        "final_volume_ml": v_val,
        "sample_weight_g": m_val,
        "base_concentration_ug_l": round(base_ug_l, 4),
        "report_concentration": round(report_conc, 3),
        "report_unit": report_unit,
        "status": status,
        "status_text": status_text,
        "is_converted": True
    }

def convert_batch_samples(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """批次換算多筆樣品"""
    results = [convert_sample_record(r) for r in rows]
    total_count = len(results)
    success_count = sum(1 for r in results if r["is_converted"])
    missing_count = total_count - success_count

    return {
        "total_count": total_count,
        "success_count": success_count,
        "missing_count": missing_count,
        "items": results
    }

def parse_uploaded_file(file_contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """解析上傳之 Excel 或 CSV 檔案"""
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_contents), dtype=str)
    else:
        df = pd.read_excel(io.BytesIO(file_contents), dtype=str)

    # 智慧比對欄位名稱
    cols = {str(c).strip().replace(" ", "").lower(): c for c in df.columns}

    id_col = next((cols[k] for k in cols if any(w in k for w in ["編號", "id", "sample_id", "樣品"])), df.columns[0])
    type_col = next((cols[k] for k in cols if any(w in k for w in ["類型", "基質", "type", "matrix"])), None)
    elem_col = next((cols[k] for k in cols if any(w in k for w in ["元素", "element", "分析項目", "項目"])), None)
    conc_col = next((cols[k] for k in cols if any(w in k for w in ["上機濃度", "濃度", "conc", "reading"])), None)
    unit_col = next((cols[k] for k in cols if any(w in k for w in ["單位", "unit"])), None)
    df_col = next((cols[k] for k in cols if any(w in k for w in ["稀釋", "倍數", "dilution", "df"])), None)
    v_col = next((cols[k] for k in cols if any(w in k for w in ["定容", "體積", "vol", "volume"])), None)
    m_col = next((cols[k] for k in cols if any(w in k for w in ["重量", "樣品重", "weight", "wt"])), None)

    records = []
    for _, r in df.iterrows():
        s_id = str(r[id_col]).strip() if id_col and not pd.isna(r[id_col]) else ""
        if not s_id or s_id.lower() == "nan":
            continue

        s_type = str(r[type_col]).strip() if type_col and not pd.isna(r[type_col]) else "水樣"
        elem = str(r[elem_col]).strip() if elem_col and not pd.isna(r[elem_col]) else ""
        conc = str(r[conc_col]).strip() if conc_col and not pd.isna(r[conc_col]) else ""
        unit = str(r[unit_col]).strip() if unit_col and not pd.isna(r[unit_col]) else "ug/L"
        dil = str(r[df_col]).strip() if df_col and not pd.isna(r[df_col]) else "1"
        v_str = str(r[v_col]).strip() if v_col and not pd.isna(r[v_col]) else ""
        m_str = str(r[m_col]).strip() if m_col and not pd.isna(r[m_col]) else ""

        records.append({
            "sample_id": s_id,
            "sample_type": s_type,
            "element": elem,
            "raw_concentration": conc if conc != "nan" else "",
            "unit": unit if unit != "nan" else "ug/L",
            "dilution_factor": dil if dil != "nan" else "1",
            "final_volume_ml": v_str if v_str != "nan" else "",
            "sample_weight_g": m_str if m_str != "nan" else ""
        })

    return records

def export_conversion_to_excel(items: List[Dict[str, Any]], title: str = "稀釋與單位換算報表") -> bytes:
    """匯出包含原始輸入與換算後報告濃度的 Excel 報表"""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        rows = []
        for it in items:
            rows.append({
                "樣品編號": it.get("sample_id"),
                "樣品類型": it.get("sample_type"),
                "分析元素": it.get("element"),
                "上機原始讀值": it.get("raw_concentration"),
                "原始單位": it.get("raw_unit"),
                "稀釋倍數": it.get("dilution_factor"),
                "定容體積 (mL)": it.get("final_volume_ml"),
                "樣品重 (g)": it.get("sample_weight_g"),
                "★ 換算後報告濃度": it.get("report_concentration"),
                "★ 法定報告單位": it.get("report_unit"),
                "處理狀態": it.get("status_text")
            })

        df_out = pd.DataFrame(rows)
        df_out.to_excel(writer, sheet_name="換算報告結果", index=False)

    output.seek(0)
    return output.getvalue()
