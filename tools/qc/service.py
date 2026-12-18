import io
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEMO_QC_PATH = PROJECT_ROOT / "DOC文件" / "lcs_pb_recovery.csv"


def _read_tabular_bytes(file_contents: bytes, filename: str) -> pd.DataFrame:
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


def _parse_date_str(raw: str) -> Tuple[str, Optional[datetime]]:
    cleaned = _clean_cell(raw)
    if not cleaned:
        return "", None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%m/%d/%Y"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%d"), dt
        except ValueError:
            continue
    try:
        ts = pd.to_datetime(cleaned, errors="raise")
        dt = ts.to_pydatetime()
        return dt.strftime("%Y-%m-%d"), dt
    except Exception:
        return cleaned, None


def parse_qc_file(file_contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """解析每日品管回收率資料檔 (CSV / Excel)。"""
    df = _read_tabular_bytes(file_contents, filename)
    if df.empty:
        raise ValueError("上傳的檔案沒有任何資料列。")

    cols_map = {_normalize_col_key(c): c for c in df.columns}
    df_cols = list(df.columns)

    date_col = _find_column(cols_map, ["date", "檢測日期", "日期"], 0, df_cols)
    qc_col = _find_column(cols_map, ["qcsample", "sample", "品管類型", "樣品類型"], 1, df_cols)
    elem_col = _find_column(cols_map, ["element", "analyte", "元素", "分析項目"], 2, df_cols)
    rec_col = _find_column(cols_map, ["recovery", "回收率"], 3, df_cols)

    rows: List[Dict[str, Any]] = []
    for _, r in df.iterrows():
        raw_date = _clean_cell(r[date_col]) if date_col is not None else ""
        qc_sample = _clean_cell(r[qc_col]) if qc_col is not None else ""
        element = _clean_cell(r[elem_col]) if elem_col is not None else ""
        recovery = _clean_cell(r[rec_col]) if rec_col is not None else ""

        if not raw_date and not qc_sample and not element and not recovery:
            continue

        norm_date, _ = _parse_date_str(raw_date)
        rows.append({
            "date": norm_date or raw_date,
            "qc_sample": qc_sample or "未指定",
            "element": element or "未指定",
            "recovery": recovery,
        })

    if not rows:
        raise ValueError("未能自檔案中解析出有效品管數據。")
    return rows


def _mark_monotonic_runs(values: List[float], min_len: int, increasing: bool) -> List[bool]:
    n = len(values)
    flags = [False] * n
    if n < min_len:
        return flags

    run_start = 0
    for i in range(1, n):
        cond = (values[i] > values[i - 1]) if increasing else (values[i] < values[i - 1])
        if not cond:
            if i - run_start >= min_len:
                for k in range(run_start, i):
                    flags[k] = True
            run_start = i
    if n - run_start >= min_len:
        for k in range(run_start, n):
            flags[k] = True
    return flags


def _mark_same_side_runs(values: List[float], mean_val: float, min_len: int, above: bool) -> List[bool]:
    n = len(values)
    flags = [False] * n
    if n < min_len:
        return flags

    run_start = 0
    in_run = False
    for i, v in enumerate(values):
        cond = (v > mean_val) if above else (v < mean_val)
        if cond:
            if not in_run:
                run_start = i
                in_run = True
        else:
            if in_run and (i - run_start >= min_len):
                for k in range(run_start, i):
                    flags[k] = True
            in_run = False
    if in_run and (n - run_start >= min_len):
        for k in range(run_start, n):
            flags[k] = True
    return flags


def calculate_qc(
    rows: List[Dict[str, Any]],
    use_fixed_limits: bool = False,
    fixed_min: float = 80.0,
    fixed_max: float = 120.0,
    enable_run_7: bool = True,
    enable_trend_6: bool = True,
) -> Dict[str, Any]:
    """
    依 (QC Sample, Element) 分組計算統計管制界線、Z-score 與異常趨勢規則。
    """
    if fixed_min > fixed_max:
        fixed_min, fixed_max = fixed_max, fixed_min

    grouped_raw: Dict[str, Dict[str, Any]] = {}
    error_list: List[Dict[str, Any]] = []

    for idx, r in enumerate(rows, start=1):
        raw_date = _clean_cell(r.get("date"))
        norm_date, parsed_dt = _parse_date_str(raw_date)
        qc_sample = _clean_cell(r.get("qc_sample")) or "未指定"
        element = _clean_cell(r.get("element")) or "未指定"
        raw_rec = _clean_cell(r.get("recovery"))

        group_key = f"{qc_sample} - {element}"
        if group_key not in grouped_raw:
            grouped_raw[group_key] = {
                "group_key": group_key,
                "qc_sample": qc_sample,
                "element": element,
                "valid_items": [],
                "error_count": 0,
            }

        row_errs: List[str] = []
        if not raw_date:
            row_errs.append("缺少日期")

        rec_val: Optional[float] = None
        if raw_rec == "":
            row_errs.append("回收率空白")
        else:
            try:
                rec_val = float(raw_rec)
                if rec_val < 0:
                    row_errs.append("回收率不可為負數")
                    rec_val = None
            except (ValueError, TypeError):
                row_errs.append(f"回收率「{raw_rec}」非有效數字")

        if row_errs or rec_val is None:
            grouped_raw[group_key]["error_count"] += 1
            error_list.append({
                "row_index": idx,
                "group_key": group_key,
                "date": norm_date or raw_date or "(空白)",
                "recovery": raw_rec,
                "reasons": "；".join(row_errs),
            })
            continue

        grouped_raw[group_key]["valid_items"].append({
            "row_index": idx,
            "date": norm_date or raw_date,
            "sort_dt": parsed_dt or datetime.max,
            "qc_sample": qc_sample,
            "element": element,
            "recovery": rec_val,
        })

    groups_result: Dict[str, Dict[str, Any]] = {}
    all_abnormal_list: List[Dict[str, Any]] = []

    for g_key, g_data in grouped_raw.items():
        valid_items = sorted(g_data["valid_items"], key=lambda x: (x["sort_dt"], x["row_index"]))
        n = len(valid_items)
        vals = [x["recovery"] for x in valid_items]

        if n == 0:
            mean_val = sd_val = rsd_pct = min_val = max_val = 0.0
        else:
            mean_val = sum(vals) / n
            sd_val = math.sqrt(sum((v - mean_val) ** 2 for v in vals) / (n - 1)) if n >= 2 else 0.0
            rsd_pct = (sd_val / mean_val * 100.0) if mean_val > 0 else 0.0
            min_val = min(vals)
            max_val = max(vals)

        lwl_2sd = mean_val - 2.0 * sd_val
        uwl_2sd = mean_val + 2.0 * sd_val
        lcl_3sd = mean_val - 3.0 * sd_val
        ucl_3sd = mean_val + 3.0 * sd_val

        above_7 = _mark_same_side_runs(vals, mean_val, 7, True) if (enable_run_7 and sd_val > 0) else [False] * n
        below_7 = _mark_same_side_runs(vals, mean_val, 7, False) if (enable_run_7 and sd_val > 0) else [False] * n
        inc_6 = _mark_monotonic_runs(vals, 6, True) if enable_trend_6 else [False] * n
        dec_6 = _mark_monotonic_runs(vals, 6, False) if enable_trend_6 else [False] * n

        points: List[Dict[str, Any]] = []
        red_count = 0
        yellow_count = 0

        for i, item in enumerate(valid_items):
            v = item["recovery"]
            diff = v - mean_val
            z_score = (diff / sd_val) if sd_val > 0 else 0.0

            red_reasons: List[str] = []
            yellow_reasons: List[str] = []

            if sd_val > 0:
                if abs(diff) > 3.0 * sd_val:
                    direction = "高於 +3 SD" if diff > 0 else "低於 -3 SD"
                    red_reasons.append(f"超出 ±3 SD 管制界線 ({direction})")
                elif abs(diff) > 2.0 * sd_val:
                    direction = "高於 +2 SD" if diff > 0 else "低於 -2 SD"
                    yellow_reasons.append(f"落在 ±2 SD～±3 SD 警告區 ({direction})")

            if use_fixed_limits:
                if v < fixed_min:
                    red_reasons.append(f"低於固定法規下限 ({fixed_min:g}%)")
                elif v > fixed_max:
                    red_reasons.append(f"高於固定法規上限 ({fixed_max:g}%)")

            if above_7[i]:
                red_reasons.append("連續 7 點位於中心線上方（系統偏高）")
            if below_7[i]:
                red_reasons.append("連續 7 點位於中心線下方（系統偏低）")
            if inc_6[i]:
                red_reasons.append("連續 6 點單調上升（儀器漂移趨勢）")
            if dec_6[i]:
                red_reasons.append("連續 6 點單調下降（儀器漂移趨勢）")

            all_reasons = red_reasons + yellow_reasons
            if red_reasons:
                level = "red"
                status_label = "異常 (失控／趨勢)"
                red_count += 1
            elif yellow_reasons:
                level = "yellow"
                status_label = "警告 (±2 SD)"
                yellow_count += 1
            else:
                level = "normal"
                status_label = "正常"

            pt = {
                "row_index": item["row_index"],
                "seq": i + 1,
                "date": item["date"],
                "qc_sample": item["qc_sample"],
                "element": item["element"],
                "recovery": v,
                "diff_from_mean": diff,
                "z_score": z_score,
                "level": level,
                "status_label": status_label,
                "rules": all_reasons,
            }
            points.append(pt)

            if level in ("red", "yellow"):
                all_abnormal_list.append({
                    "group_key": g_key,
                    "seq": i + 1,
                    "date": item["date"],
                    "qc_sample": item["qc_sample"],
                    "element": item["element"],
                    "recovery": v,
                    "z_score": z_score,
                    "level": level,
                    "status_label": status_label,
                    "reasons": "；".join(all_reasons),
                })

        groups_result[g_key] = {
            "group_key": g_key,
            "qc_sample": g_data["qc_sample"],
            "element": g_data["element"],
            "stats": {
                "n": n,
                "mean": mean_val,
                "sd": sd_val,
                "rsd_pct": rsd_pct,
                "min": min_val,
                "max": max_val,
                "lwl_2sd": lwl_2sd,
                "uwl_2sd": uwl_2sd,
                "lcl_3sd": lcl_3sd,
                "ucl_3sd": ucl_3sd,
                "red_count": red_count,
                "yellow_count": yellow_count,
                "error_count": g_data["error_count"],
            },
            "points": points,
        }

    group_keys = list(groups_result.keys())
    return {
        "parameters": {
            "use_fixed_limits": use_fixed_limits,
            "fixed_min": fixed_min,
            "fixed_max": fixed_max,
            "enable_run_7": enable_run_7,
            "enable_trend_6": enable_trend_6,
        },
        "overview": {
            "total_groups": len(group_keys),
            "total_valid_points": sum(g["stats"]["n"] for g in groups_result.values()),
            "total_red": sum(g["stats"]["red_count"] for g in groups_result.values()),
            "total_yellow": sum(g["stats"]["yellow_count"] for g in groups_result.values()),
            "total_errors": len(error_list),
        },
        "group_keys": group_keys,
        "groups": groups_result,
        "abnormal_list": all_abnormal_list,
        "error_list": error_list,
    }


def generate_qc_template_csv() -> bytes:
    """產生標準 QC 管制圖 CSV 範本檔案。"""
    sample_rows = [
        {"Date": "2026-08-01", "QC Sample": "LCS", "Element": "Pb", "Recovery (%)": 99.7},
        {"Date": "2026-08-02", "QC Sample": "LCS", "Element": "Pb", "Recovery (%)": 100.0},
        {"Date": "2026-08-03", "QC Sample": "LCS", "Element": "Pb", "Recovery (%)": 101.6},
        {"Date": "2026-08-04", "QC Sample": "LCS", "Element": "Pb", "Recovery (%)": 97.0},
        {"Date": "2026-08-05", "QC Sample": "LCS", "Element": "Pb", "Recovery (%)": 100.3},
    ]
    return pd.DataFrame(sample_rows).to_csv(index=False).encode("utf-8-sig")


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
            width = sum(2 if ord(ch) > 127 else 1 for ch in val_str)
            if width > max_len:
                max_len = width
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)


def export_qc_excel_bytes(calc_result: Dict[str, Any]) -> bytes:
    """匯出三工作表 Excel 報表：各組統計與界線總覽、異常警示清單、完整每日品管明細。"""
    output = io.BytesIO()
    params = calc_result.get("parameters", {})
    use_fixed = params.get("use_fixed_limits", False)

    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        # Sheet 1: 各組統計與界線總覽
        summary_rows = []
        for g_key in calc_result.get("group_keys", []):
            g = calc_result["groups"][g_key]
            st = g["stats"]
            row = {
                "組別 (品管類型 - 元素)": g_key,
                "有效筆數 (N)": st["n"],
                "中心線平均值 Mean (%)": round(st["mean"], 3),
                "標準差 SD (%)": round(st["sd"], 3),
                "相對標準差 RSD (%)": round(st["rsd_pct"], 2),
                "最小值 (%)": round(st["min"], 2),
                "最大值 (%)": round(st["max"], 2),
                "LWL (-2 SD, %)": round(st["lwl_2sd"], 2),
                "UWL (+2 SD, %)": round(st["uwl_2sd"], 2),
                "LCL (-3 SD, %)": round(st["lcl_3sd"], 2),
                "UCL (+3 SD, %)": round(st["ucl_3sd"], 2),
                "紅燈異常數": st["red_count"],
                "黃燈警告數": st["yellow_count"],
            }
            if use_fixed:
                row["固定法規範圍 (%)"] = f"{params.get('fixed_min', 80):g}% ~ {params.get('fixed_max', 120):g}%"
            summary_rows.append(row)

        df_summary = pd.DataFrame(summary_rows)
        if df_summary.empty:
            df_summary = pd.DataFrame([{"說明": "無有效分組統計資料"}])
        df_summary.to_excel(writer, sheet_name="各組統計與界線總覽", index=False)

        # Sheet 2: 異常警示清單
        abn_rows = [
            {
                "組別": a["group_key"],
                "檢測日期": a["date"],
                "回收率 (%)": round(a["recovery"], 2),
                "Z-score (偏離 SD 倍數)": round(a["z_score"], 2),
                "警示等級": a["status_label"],
                "觸發規則說明": a["reasons"],
            }
            for a in calc_result.get("abnormal_list", [])
        ]
        df_abn = pd.DataFrame(abn_rows)
        if df_abn.empty:
            df_abn = pd.DataFrame([{"說明": "本批次所有數據皆在管制與趨勢標準內，無異常警示！"}])
        df_abn.to_excel(writer, sheet_name="異常警示清單", index=False)

        # Sheet 3: 完整每日品管明細
        detail_rows = []
        for g_key in calc_result.get("group_keys", []):
            g = calc_result["groups"][g_key]
            for pt in g["points"]:
                detail_rows.append({
                    "組別": g_key,
                    "序號": pt["seq"],
                    "檢測日期": pt["date"],
                    "品管類型": pt["qc_sample"],
                    "分析元素": pt["element"],
                    "回收率 (%)": round(pt["recovery"], 2),
                    "與中心線差值 (%)": round(pt["diff_from_mean"], 3),
                    "Z-score": round(pt["z_score"], 3),
                    "燈號判定": pt["status_label"],
                    "規則說明": "；".join(pt["rules"]) if pt["rules"] else "正常",
                })
        df_details = pd.DataFrame(detail_rows)
        if df_details.empty:
            df_details = pd.DataFrame([{"說明": "無每日明細資料"}])
        df_details.to_excel(writer, sheet_name="完整每日品管明細", index=False)

        wb = writer.book
        _style_worksheet(wb["各組統計與界線總覽"], "312E81")
        _style_worksheet(wb["異常警示清單"], "B45309")
        _style_worksheet(wb["完整每日品管明細"], "1E3A8A")

    output.seek(0)
    return output.getvalue()
