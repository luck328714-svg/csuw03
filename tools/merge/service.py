import io
import re
from typing import List, Dict, Any, Optional, Tuple
import pandas as pd

# 預設農藥示範容許量與 LOQ 字典 (來自 pesticide_limits.csv)
DEFAULT_PESTICIDE_LIMITS: Dict[str, Dict[str, float]] = {
    "Carbofuran": {"limit": 0.02, "loq": 0.01},
    "Imidacloprid": {"limit": 0.5, "loq": 0.01},
    "Acetamiprid": {"limit": 0.2, "loq": 0.01},
    "Chlorpyrifos": {"limit": 0.05, "loq": 0.01},
    "Fipronil": {"limit": 0.005, "loq": 0.01},
}

def normalize_analyte_name(name: str) -> str:
    """農藥名稱正規化 (忽略大小寫、去空格)"""
    if not name:
        return "Unknown"
    clean = str(name).strip()
    clean_lower = clean.lower()

    # 對應到標準化首字大寫名稱
    for std_name in DEFAULT_PESTICIDE_LIMITS.keys():
        if clean_lower == std_name.lower():
            return std_name

    # 若為其他名稱，預設首字大寫
    return clean.capitalize()

def parse_limits_csv(file_contents: bytes) -> Dict[str, Dict[str, float]]:
    """解析自訂上傳的 pesticide_limits.csv"""
    df = pd.read_csv(io.BytesIO(file_contents))
    cols = {str(c).strip().lower(): c for c in df.columns}

    analyte_col = next((cols[k] for k in cols if any(w in k for w in ["analyte", "化合物", "農藥", "項目"])), df.columns[0])
    limit_col = next((cols[k] for k in cols if any(w in k for w in ["limit", "容許量", "標準", "mrl"])), df.columns[1])
    loq_col = next((cols[k] for k in cols if any(w in k for w in ["loq", "定量極限"])), None)

    limits_dict = {}
    for _, r in df.iterrows():
        a_name = normalize_analyte_name(str(r[analyte_col]))
        try:
            lim_val = float(r[limit_col])
        except Exception:
            lim_val = 0.0

        loq_val = 0.01
        if loq_col and not pd.isna(r[loq_col]):
            try:
                loq_val = float(r[loq_col])
            except Exception:
                loq_val = 0.01

        limits_dict[a_name] = {"limit": lim_val, "loq": loq_val}

    return limits_dict

def extract_batch_tag(filename: str) -> str:
    """從檔名萃取批次日期標籤，例如 batch_20260920.csv -> 2026-09-20"""
    match = re.search(r"(\d{4})(\d{2})(\d{2})", filename)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    clean_name = filename.rsplit(".", 1)[0]
    return clean_name

def parse_batch_csv(file_contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """
    解析單一週次/批次的農殘分析檔
    智慧映射第二週不同命名: SampleID, 基質, 化合物, Conc. mg/kg
    """
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_contents), dtype=str)
    else:
        df = pd.read_excel(io.BytesIO(file_contents), dtype=str)

    cols = {str(c).strip().replace(" ", "").lower(): c for c in df.columns}

    id_col = next((cols[k] for k in cols if any(w in k for w in ["sampleid", "sample_id", "樣品", "編號", "id"])), df.columns[0])
    mat_col = next((cols[k] for k in cols if any(w in k for w in ["matrix", "基質", "作物"])), None)
    analyte_col = next((cols[k] for k in cols if any(w in k for w in ["analyte", "化合物", "農藥"])), None)
    conc_col = next((cols[k] for k in cols if any(w in k for w in ["calcconc", "conc", "濃度"])), None)

    batch_tag = extract_batch_tag(filename)
    records = []

    for _, r in df.iterrows():
        s_id = str(r[id_col]).strip() if id_col and not pd.isna(r[id_col]) else ""
        if not s_id or s_id.lower() == "nan":
            continue

        matrix = str(r[mat_col]).strip() if mat_col and not pd.isna(r[mat_col]) else "蔬菜"
        raw_analyte = str(r[analyte_col]).strip() if analyte_col and not pd.isna(r[analyte_col]) else "未知"
        analyte = normalize_analyte_name(raw_analyte)
        raw_conc = str(r[conc_col]).strip() if conc_col and not pd.isna(r[conc_col]) else "<LOQ"

        records.append({
            "batch_tag": batch_tag,
            "filename": filename,
            "sample_id": s_id,
            "matrix": matrix,
            "analyte": analyte,
            "raw_concentration": raw_conc
        })

    return records

def process_merge_and_evaluate(
    batch_records: List[Dict[str, Any]], 
    limits: Optional[Dict[str, Dict[str, float]]] = None
) -> Dict[str, Any]:
    """
    整合多批次樣品，執行合規性比對，產出：
    1. 超標樣品警示清單 (Exceeded List)
    2. 矩陣彙整總表 (Sample Matrix Wide Table)
    """
    if not limits:
        limits = DEFAULT_PESTICIDE_LIMITS

    analyte_keys = list(limits.keys())

    # 1. 將單筆紀錄組織為樣品群組: (batch_tag, sample_id)
    samples_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    exceeded_list: List[Dict[str, Any]] = []

    for r in batch_records:
        key = (r["batch_tag"], r["sample_id"])
        if key not in samples_map:
            samples_map[key] = {
                "batch_tag": r["batch_tag"],
                "sample_id": r["sample_id"],
                "matrix": r["matrix"],
                "analytes": {},
                "has_exceeded": False,
                "exceeded_count": 0
            }

        analyte = r["analyte"]
        raw_conc = r["raw_concentration"]

        # 比對數值
        limit_info = limits.get(analyte, {"limit": 999.0, "loq": 0.01})
        limit_val = limit_info["limit"]

        is_exceeded = False
        numeric_val = None
        status_text = "合格"

        if raw_conc in ["<LOQ", "ND", "nd", ""] or "<" in raw_conc:
            conc_display = "<LOQ"
            is_exceeded = False
            status_text = "合格 (<LOQ)"
        else:
            try:
                numeric_val = float(raw_conc)
                conc_display = f"{numeric_val:.4f}"
                if numeric_val > limit_val:
                    is_exceeded = True
                    ratio = round(numeric_val / limit_val, 2)
                    status_text = f"超標 ({ratio}倍)"
                else:
                    is_exceeded = False
                    status_text = "合格"
            except Exception:
                conc_display = raw_conc
                is_exceeded = False
                status_text = "格式異常"

        samples_map[key]["analytes"][analyte] = {
            "display": conc_display,
            "val": numeric_val,
            "limit": limit_val,
            "is_exceeded": is_exceeded,
            "status_text": status_text
        }

        if is_exceeded:
            samples_map[key]["has_exceeded"] = True
            samples_map[key]["exceeded_count"] += 1
            exceeded_list.append({
                "batch_tag": r["batch_tag"],
                "sample_id": r["sample_id"],
                "matrix": r["matrix"],
                "analyte": analyte,
                "concentration": numeric_val,
                "limit": limit_val,
                "excess_ratio": round(numeric_val / limit_val, 2),
                "severity": "high" if (numeric_val / limit_val) >= 2.0 else "medium"
            })

    # 轉為排序後的樣品列表
    sample_rows = list(samples_map.values())
    sample_rows.sort(key=lambda s: (s["batch_tag"], s["sample_id"]))

    total_samples = len(sample_rows)
    total_exceeded_samples = sum(1 for s in sample_rows if s["has_exceeded"])
    compliance_rate = round(((total_samples - total_exceeded_samples) / total_samples * 100), 1) if total_samples > 0 else 100.0

    return {
        "summary": {
            "total_samples": total_samples,
            "exceeded_samples_count": total_exceeded_samples,
            "total_exceeded_items": len(exceeded_list),
            "compliance_rate": compliance_rate,
            "analytes": analyte_keys,
            "limits": limits
        },
        "exceeded_list": exceeded_list,
        "matrix_table": sample_rows
    }

def export_merged_excel_bytes(merge_result: Dict[str, Any]) -> bytes:
    """匯出含有『超標樣品清單』與『多批次彙整總表』之雙工作表 Excel 檔案"""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        # Sheet 1: 超標樣品清單
        exc_data = []
        for exc in merge_result.get("exceeded_list", []):
            exc_data.append({
                "批次週次": exc["batch_tag"],
                "樣品編號": exc["sample_id"],
                "蔬菜基質": exc["matrix"],
                "違規超標農藥": exc["analyte"],
                "實測濃度 (mg/kg)": exc["concentration"],
                "示範容許量 (mg/kg)": exc["limit"],
                "超標倍數": f"{exc['excess_ratio']} 倍"
            })

        df_exc = pd.DataFrame(exc_data)
        if df_exc.empty:
            df_exc = pd.DataFrame([{"說明": "本批次無任何樣品超過容許量，全數合格！"}])
        df_exc.to_excel(writer, sheet_name="超標樣品清單", index=False)

        # Sheet 2: 多批次彙整總表
        analytes = merge_result["summary"]["analytes"]
        matrix_rows = []
        for s in merge_result.get("matrix_table", []):
            row = {
                "批次週次": s["batch_tag"],
                "樣品編號": s["sample_id"],
                "蔬菜基質": s["matrix"],
                "總體判定": "⚠️ 超標" if s["has_exceeded"] else "✓ 合格"
            }
            for a in analytes:
                a_info = s["analytes"].get(a, {})
                row[f"{a} (mg/kg)"] = a_info.get("display", "-")
            matrix_rows.append(row)

        df_matrix = pd.DataFrame(matrix_rows)
        df_matrix.to_excel(writer, sheet_name="多批次彙整總表", index=False)

    output.seek(0)
    return output.getvalue()
