import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_TEF_PATH = PROJECT_ROOT / "DOC文件" / "WHO2005_TEF.csv"
DEMO_SAMPLES_PATH = PROJECT_ROOT / "DOC文件" / "dioxin_congeners.csv"

FALLBACK_WHO2005_TEF: List[Dict[str, Any]] = [
    {"congener": "2,3,7,8-TeCDD", "tef": 1.0, "category": "PCDD"},
    {"congener": "1,2,3,7,8-PeCDD", "tef": 1.0, "category": "PCDD"},
    {"congener": "1,2,3,4,7,8-HxCDD", "tef": 0.1, "category": "PCDD"},
    {"congener": "1,2,3,6,7,8-HxCDD", "tef": 0.1, "category": "PCDD"},
    {"congener": "1,2,3,7,8,9-HxCDD", "tef": 0.1, "category": "PCDD"},
    {"congener": "1,2,3,4,6,7,8-HpCDD", "tef": 0.01, "category": "PCDD"},
    {"congener": "OCDD", "tef": 0.0003, "category": "PCDD"},
    {"congener": "2,3,7,8-TeCDF", "tef": 0.1, "category": "PCDF"},
    {"congener": "1,2,3,7,8-PeCDF", "tef": 0.03, "category": "PCDF"},
    {"congener": "2,3,4,7,8-PeCDF", "tef": 0.3, "category": "PCDF"},
    {"congener": "1,2,3,4,7,8-HxCDF", "tef": 0.1, "category": "PCDF"},
    {"congener": "1,2,3,6,7,8-HxCDF", "tef": 0.1, "category": "PCDF"},
    {"congener": "2,3,4,6,7,8-HxCDF", "tef": 0.1, "category": "PCDF"},
    {"congener": "1,2,3,7,8,9-HxCDF", "tef": 0.1, "category": "PCDF"},
    {"congener": "1,2,3,4,6,7,8-HpCDF", "tef": 0.01, "category": "PCDF"},
    {"congener": "1,2,3,4,7,8,9-HpCDF", "tef": 0.01, "category": "PCDF"},
    {"congener": "OCDF", "tef": 0.0003, "category": "PCDF"},
]

ND_KEYWORDS = {"nd", "<dl", "<lod", "未檢出", "n.d.", "n.d"}


def _infer_category(congener: str) -> str:
    upper = congener.strip().upper()
    if upper.endswith("CDD"):
        return "PCDD"
    if upper.endswith("CDF"):
        return "PCDF"
    return "其他"


def _read_tabular_bytes(file_contents: bytes, filename: str) -> pd.DataFrame:
    """讀取 CSV 或 Excel 位元組內容，支援常見編碼備援。"""
    lower_name = (filename or "").lower()
    if lower_name.endswith(".csv"):
        for encoding in ("utf-8-sig", "utf-8", "cp950", "big5"):
            try:
                return pd.read_csv(io.BytesIO(file_contents), dtype=str, encoding=encoding)
            except UnicodeDecodeError:
                continue
        raise ValueError("無法辨識 CSV 檔案編碼，請儲存為 UTF-8 格式後重試。")
    if lower_name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(file_contents), dtype=str)
    raise ValueError("僅支援 .csv、.xlsx 或 .xls 格式檔案。")


def _clean_cell(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    if s.lower() == "nan":
        return ""
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        s = s[1:-1].strip()
    return s


def _normalize_col_key(col_name: Any) -> str:
    return str(col_name).strip().replace(" ", "").replace("_", "").lower()


def _find_column(cols_map: Dict[str, Any], candidates: List[str], fallback_idx: Optional[int], df_cols: List[Any]) -> Optional[Any]:
    for key, orig in cols_map.items():
        if any(cand in key for cand in candidates):
            return orig
    if fallback_idx is not None and fallback_idx < len(df_cols):
        return df_cols[fallback_idx]
    return None


def load_default_tef() -> List[Dict[str, Any]]:
    """讀取預設 WHO 2005 TEF 標準表；若檔案不存在則使用內建備援表。"""
    if DEFAULT_TEF_PATH.exists():
        try:
            with open(DEFAULT_TEF_PATH, "rb") as f:
                return parse_tef_file(f.read(), DEFAULT_TEF_PATH.name)
        except Exception:
            pass
    return [dict(item) for item in FALLBACK_WHO2005_TEF]


def parse_tef_file(file_contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """解析使用者上傳或預設之 TEF 標準表 (CSV / Excel)。"""
    df = _read_tabular_bytes(file_contents, filename)
    if df.empty or len(df.columns) < 2:
        raise ValueError("TEF 標準表至少需包含同源物名稱 (Congener) 與係數 (TEF) 兩欄。")

    cols_map = {_normalize_col_key(c): c for c in df.columns}
    df_cols = list(df.columns)
    cong_col = _find_column(cols_map, ["congener", "同源物", "化合物", "名稱"], 0, df_cols)
    tef_col = _find_column(cols_map, ["tef", "毒性當量因子", "係數"], 1, df_cols)

    tef_list: List[Dict[str, Any]] = []
    seen = set()
    for _, row in df.iterrows():
        cong = _clean_cell(row[cong_col])
        tef_str = _clean_cell(row[tef_col])
        if not cong:
            continue
        try:
            tef_val = float(tef_str)
        except (ValueError, TypeError):
            raise ValueError(f"同源物「{cong}」的 TEF 係數「{tef_str}」不是有效數字。")
        if tef_val < 0:
            raise ValueError(f"同源物「{cong}」的 TEF 係數不可為負數。")

        key = cong.lower()
        if key in seen:
            continue
        seen.add(key)
        tef_list.append({
            "congener": cong,
            "tef": tef_val,
            "category": _infer_category(cong),
        })

    if not tef_list:
        raise ValueError("未能自 TEF 檔案中讀取到任何有效係數。")
    return tef_list


def parse_sample_file(file_contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """解析戴奧辛樣品檢測數據檔 (CSV / Excel)。"""
    df = _read_tabular_bytes(file_contents, filename)
    if df.empty:
        raise ValueError("上傳的檔案沒有任何資料列。")

    cols_map = {_normalize_col_key(c): c for c in df.columns}
    df_cols = list(df.columns)

    sample_col = _find_column(cols_map, ["sampleid", "sample", "樣品編號", "樣品"], 0, df_cols)
    cong_col = _find_column(cols_map, ["congener", "同源物", "化合物"], 1, df_cols)
    conc_col = _find_column(cols_map, ["conc", "實測濃度", "濃度"], 2, df_cols)
    dl_col = _find_column(cols_map, ["dl", "lod", "偵測極限"], 3, df_cols)
    rec_col = _find_column(cols_map, ["13crecovery", "recovery", "回收率"], 4, df_cols)

    rows: List[Dict[str, Any]] = []
    for _, r in df.iterrows():
        sample = _clean_cell(r[sample_col]) if sample_col is not None else ""
        congener = _clean_cell(r[cong_col]) if cong_col is not None else ""
        conc = _clean_cell(r[conc_col]) if conc_col is not None else ""
        dl = _clean_cell(r[dl_col]) if dl_col is not None else ""
        recovery = _clean_cell(r[rec_col]) if rec_col is not None else ""

        if not sample and not congener and not conc:
            continue

        rows.append({
            "sample": sample,
            "congener": congener,
            "conc": conc,
            "dl": dl,
            "recovery": recovery,
        })

    if not rows:
        raise ValueError("未能自檔案中解析出有效樣品數據。")
    return rows


def _parse_non_negative_float(raw: str) -> Tuple[Optional[float], Optional[str]]:
    if raw == "":
        return None, "missing"
    try:
        val = float(raw)
    except (ValueError, TypeError):
        return None, "invalid"
    if val < 0:
        return None, "negative"
    return val, None


def calculate_teq(
    rows: List[Dict[str, Any]],
    tef_list: Optional[List[Dict[str, Any]]] = None,
    recovery_min: float = 40.0,
    recovery_max: float = 120.0,
    nd_mode: str = "middle",
) -> Dict[str, Any]:
    """
    計算戴奧辛 TEQ：
    - 同步產出 Lower (ND=0)、Middle (ND=1/2 DL)、Upper (ND=DL) 三種邊界值
    - 13C 回收率超出 [recovery_min, recovery_max] 僅醒目標記警示，不排除於 TEQ 計算之外
    """
    active_tef = tef_list if tef_list else load_default_tef()
    tef_lookup = {item["congener"].strip().lower(): item for item in active_tef}

    if nd_mode not in ("lower", "middle", "upper"):
        nd_mode = "middle"

    if recovery_min > recovery_max:
        recovery_min, recovery_max = recovery_max, recovery_min

    detailed_rows: List[Dict[str, Any]] = []
    samples_acc: Dict[str, Dict[str, Any]] = {}
    qc_abnormal_list: List[Dict[str, Any]] = []
    error_list: List[Dict[str, Any]] = []

    for idx, raw_row in enumerate(rows, start=1):
        sample_id = _clean_cell(raw_row.get("sample")) or f"未命名樣品_{idx}"
        raw_cong = _clean_cell(raw_row.get("congener"))
        raw_conc = _clean_cell(raw_row.get("conc"))
        raw_dl = _clean_cell(raw_row.get("dl"))
        raw_rec = _clean_cell(raw_row.get("recovery"))

        row_errors: List[str] = []

        # 1. 同源物與 TEF 對應
        tef_entry = tef_lookup.get(raw_cong.lower())
        if tef_entry:
            canonical_cong = tef_entry["congener"]
            tef_val = float(tef_entry["tef"])
            category = tef_entry.get("category") or _infer_category(canonical_cong)
        else:
            canonical_cong = raw_cong or "(空白)"
            tef_val = 0.0
            category = "未知"
            row_errors.append("找不到對應的 TEF 同源物名稱")

        # 2. 實測濃度與 ND 判斷
        is_nd = raw_conc.lower() in ND_KEYWORDS
        conc_val: Optional[float] = None
        if not is_nd:
            conc_val, conc_err = _parse_non_negative_float(raw_conc)
            if conc_err == "missing":
                row_errors.append("濃度欄位空白")
            elif conc_err == "invalid":
                row_errors.append(f"濃度「{raw_conc}」非有效數字或 ND")
            elif conc_err == "negative":
                row_errors.append("濃度不可為負數")

        # 3. 偵測極限 DL 解析
        dl_val, dl_err = _parse_non_negative_float(raw_dl)
        if dl_err == "negative":
            row_errors.append("偵測極限 (DL) 不可為負數")
        elif dl_err == "invalid":
            row_errors.append(f"偵測極限「{raw_dl}」格式無效")
        elif is_nd and dl_err == "missing":
            row_errors.append("ND 項目缺少偵測極限 (DL)")

        # 4. 13C 回收率品管檢查（只標記、不排除計算）
        rec_val: Optional[float] = None
        is_qc_abnormal = False
        qc_status = "未提供"
        if raw_rec != "":
            try:
                rec_val = float(raw_rec)
                if rec_val < recovery_min:
                    is_qc_abnormal = True
                    qc_status = f"過低 (< {recovery_min:g}%)"
                elif rec_val > recovery_max:
                    is_qc_abnormal = True
                    qc_status = f"過高 (> {recovery_max:g}%)"
                else:
                    qc_status = "合格"
            except (ValueError, TypeError):
                row_errors.append(f"回收率「{raw_rec}」格式無效")
                qc_status = "格式異常"

        # 5. 計算三種 ND 模式之有效濃度與 TEQ
        has_error = len(row_errors) > 0
        dl_eff = dl_val if (dl_val is not None and dl_val >= 0) else 0.0

        if tef_entry is None or (not is_nd and conc_val is None):
            c_lower = c_middle = c_upper = 0.0
            teq_lower = teq_middle = teq_upper = 0.0
        else:
            if is_nd:
                c_lower = 0.0
                c_middle = 0.5 * dl_eff
                c_upper = dl_eff
            else:
                c_lower = c_middle = c_upper = float(conc_val)

            teq_lower = c_lower * tef_val
            teq_middle = c_middle * tef_val
            teq_upper = c_upper * tef_val

        # 初始化樣品彙總
        if sample_id not in samples_acc:
            samples_acc[sample_id] = {
                "sample": sample_id,
                "congener_count": 0,
                "nd_count": 0,
                "qc_abnormal_count": 0,
                "error_count": 0,
                "teq_lower": 0.0,
                "teq_middle": 0.0,
                "teq_upper": 0.0,
                "pcdd_teq_lower": 0.0,
                "pcdd_teq_middle": 0.0,
                "pcdd_teq_upper": 0.0,
                "pcdf_teq_lower": 0.0,
                "pcdf_teq_middle": 0.0,
                "pcdf_teq_upper": 0.0,
            }

        s_acc = samples_acc[sample_id]
        s_acc["congener_count"] += 1
        if is_nd:
            s_acc["nd_count"] += 1
        if is_qc_abnormal:
            s_acc["qc_abnormal_count"] += 1
        if has_error:
            s_acc["error_count"] += 1

        s_acc["teq_lower"] += teq_lower
        s_acc["teq_middle"] += teq_middle
        s_acc["teq_upper"] += teq_upper

        if category == "PCDD":
            s_acc["pcdd_teq_lower"] += teq_lower
            s_acc["pcdd_teq_middle"] += teq_middle
            s_acc["pcdd_teq_upper"] += teq_upper
        elif category == "PCDF":
            s_acc["pcdf_teq_lower"] += teq_lower
            s_acc["pcdf_teq_middle"] += teq_middle
            s_acc["pcdf_teq_upper"] += teq_upper

        detail_item = {
            "row_index": idx,
            "sample": sample_id,
            "congener": canonical_cong,
            "raw_congener": raw_cong,
            "category": category,
            "conc_display": "ND" if is_nd else raw_conc,
            "conc_val": conc_val,
            "is_nd": is_nd,
            "dl": dl_val,
            "dl_display": raw_dl,
            "tef": tef_val,
            "recovery": rec_val,
            "recovery_display": raw_rec,
            "is_qc_abnormal": is_qc_abnormal,
            "qc_status": qc_status,
            "has_error": has_error,
            "error_messages": row_errors,
            "teq_lower": teq_lower,
            "teq_middle": teq_middle,
            "teq_upper": teq_upper,
            "contrib_lower_pct": 0.0,
            "contrib_middle_pct": 0.0,
            "contrib_upper_pct": 0.0,
        }
        detailed_rows.append(detail_item)

        if is_qc_abnormal:
            qc_abnormal_list.append({
                "sample": sample_id,
                "congener": canonical_cong,
                "recovery": rec_val,
                "qc_status": qc_status,
                "teq_middle": teq_middle,
            })

        if has_error:
            error_list.append({
                "row_index": idx,
                "sample": sample_id,
                "congener": canonical_cong,
                "reasons": "；".join(row_errors),
            })

    # 回填每個同源物在該樣品內的毒性貢獻百分比 (%)
    for item in detailed_rows:
        s_acc = samples_acc[item["sample"]]
        for mode_key in ("lower", "middle", "upper"):
            total_m = s_acc[f"teq_{mode_key}"]
            item[f"contrib_{mode_key}_pct"] = (item[f"teq_{mode_key}"] / total_m * 100.0) if total_m > 0 else 0.0

    sample_summaries = list(samples_acc.values())

    return {
        "parameters": {
            "nd_mode": nd_mode,
            "recovery_min": recovery_min,
            "recovery_max": recovery_max,
            "tef_table": active_tef,
        },
        "overview": {
            "total_samples": len(sample_summaries),
            "total_rows": len(detailed_rows),
            "total_nd_rows": sum(s["nd_count"] for s in sample_summaries),
            "total_qc_abnormal": len(qc_abnormal_list),
            "total_errors": len(error_list),
        },
        "sample_summaries": sample_summaries,
        "detailed_rows": detailed_rows,
        "qc_abnormal_list": qc_abnormal_list,
        "error_list": error_list,
    }


def generate_sample_template_csv() -> bytes:
    """產生標準 CSV 範本檔案（含 S01 與 17 種標準同源物列）。"""
    tef_list = load_default_tef()
    template_rows = [
        {
            "Sample": "S01",
            "Congener": item["congener"],
            "Conc (pg/g)": "ND" if idx == 0 else "",
            "DL (pg/g)": "0.10",
            "13C Recovery (%)": "80.0",
        }
        for idx, item in enumerate(tef_list)
    ]
    df = pd.DataFrame(template_rows)
    return df.to_csv(index=False).encode("utf-8-sig")


def _style_worksheet(ws, header_fill_hex: str = "1E3A8A") -> None:
    header_fill = PatternFill(start_color=header_fill_hex, end_color=header_fill_hex, fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val_str = str(cell.value or "")
            # 中文字元估計較寬
            width = sum(2 if ord(ch) > 127 else 1 for ch in val_str)
            if width > max_len:
                max_len = width
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 42)


def export_teq_excel_bytes(calc_result: Dict[str, Any]) -> bytes:
    """匯出三工作表 Excel 報表：樣品TEQ總覽、同源物計算明細、品管異常與TEF標準。"""
    output = io.BytesIO()
    params = calc_result.get("parameters", {})
    rec_min = params.get("recovery_min", 40.0)
    rec_max = params.get("recovery_max", 120.0)

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        # Sheet 1: 樣品TEQ總覽
        summary_rows = []
        for s in calc_result.get("sample_summaries", []):
            summary_rows.append({
                "樣品編號": s["sample"],
                "同源物項數": s["congener_count"],
                "ND 未檢出項數": s["nd_count"],
                "TEQ_Lower (ND=0, pg TEQ/g)": round(s["teq_lower"], 6),
                "TEQ_Middle (ND=1/2 DL, pg TEQ/g)": round(s["teq_middle"], 6),
                "TEQ_Upper (ND=DL, pg TEQ/g)": round(s["teq_upper"], 6),
                "PCDD 貢獻 (1/2 DL)": round(s["pcdd_teq_middle"], 6),
                "PCDF 貢獻 (1/2 DL)": round(s["pcdf_teq_middle"], 6),
                f"13C 回收率異常筆數 ({rec_min:g}%~{rec_max:g}%)": s["qc_abnormal_count"],
            })
        df_summary = pd.DataFrame(summary_rows)
        if df_summary.empty:
            df_summary = pd.DataFrame([{"說明": "無樣品總覽資料"}])
        df_summary.to_excel(writer, sheet_name="樣品TEQ總覽", index=False)

        # Sheet 2: 同源物計算明細
        detail_rows = []
        for d in calc_result.get("detailed_rows", []):
            detail_rows.append({
                "樣品編號": d["sample"],
                "類別": d["category"],
                "同源物名稱": d["congener"],
                "實測濃度 (pg/g)": d["conc_display"],
                "偵測極限 DL (pg/g)": d["dl"] if d["dl"] is not None else "",
                "TEF 係數": d["tef"],
                "TEQ (ND=0, pg TEQ/g)": round(d["teq_lower"], 6),
                "TEQ (ND=1/2 DL, pg TEQ/g)": round(d["teq_middle"], 6),
                "TEQ (ND=DL, pg TEQ/g)": round(d["teq_upper"], 6),
                "毒性佔比_1/2 DL (%)": round(d["contrib_middle_pct"], 2),
                "13C 回收率 (%)": d["recovery"] if d["recovery"] is not None else "",
                "品管狀態": d["qc_status"],
                "資料警示": "；".join(d.get("error_messages", [])),
            })
        df_details = pd.DataFrame(detail_rows)
        if df_details.empty:
            df_details = pd.DataFrame([{"說明": "無同源物明細資料"}])
        df_details.to_excel(writer, sheet_name="同源物計算明細", index=False)

        # Sheet 3: 品管異常與TEF標準
        qc_list = calc_result.get("qc_abnormal_list", [])
        qc_rows = [
            {
                "樣品編號": q["sample"],
                "同源物名稱": q["congener"],
                "13C 回收率 (%)": q["recovery"],
                "合格範圍": f"{rec_min:g}% ~ {rec_max:g}%",
                "異常狀態": q["qc_status"],
                "備註": "僅警示提醒，仍照常計入總 TEQ",
            }
            for q in qc_list
        ]
        df_qc = pd.DataFrame(qc_rows) if qc_rows else pd.DataFrame([{"說明": f"所有提供回收率之項目均在 {rec_min:g}% ~ {rec_max:g}% 合格範圍內！"}])
        df_qc.to_excel(writer, sheet_name="品管異常與TEF標準", index=False, startrow=0)

        tef_start_row = len(df_qc) + 3
        tef_rows = [
            {
                "同源物名稱 (Congener)": t["congener"],
                "類別": t.get("category", _infer_category(t["congener"])),
                "TEF 係數": t["tef"],
            }
            for t in params.get("tef_table", load_default_tef())
        ]
        df_tef = pd.DataFrame(tef_rows)
        df_tef.to_excel(writer, sheet_name="品管異常與TEF標準", index=False, startrow=tef_start_row)

        # 美化工作表樣式
        wb = writer.book
        _style_worksheet(wb["樣品TEQ總覽"], "312E81")
        _style_worksheet(wb["同源物計算明細"], "1E3A8A")
        _style_worksheet(wb["品管異常與TEF標準"], "B45309")

        ws3 = wb["品管異常與TEF標準"]
        tef_header_row = tef_start_row + 1
        tef_fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
        tef_font = Font(bold=True, color="FFFFFF")
        for cell in ws3[tef_header_row]:
            cell.fill = tef_fill
            cell.font = tef_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

    output.seek(0)
    return output.getvalue()
