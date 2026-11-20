import math
import io
from typing import List, Dict, Any, Optional
import numpy as np
import pandas as pd
from scipy import stats

def calculate_calibration_curve(
    standards: List[Dict[str, float]], 
    unknowns: Optional[List[Dict[str, Any]]] = None,
    force_zero: bool = False
) -> Dict[str, Any]:
    """
    計算 ICP-MS 線性回歸檢量線
    standards: [{"concentration": 0.0, "signal": 120.0}, ...]
    unknowns: [{"sample_id": "Sample-1", "signal": 4500.0, "dilution_factor": 1.0}, ...]
    """
    if len(standards) < 3:
        raise ValueError("建立檢量線至少需要 3 組有效標準品數據點！")

    x = np.array([float(s["concentration"]) for s in standards], dtype=float)
    y = np.array([float(s["signal"]) for s in standards], dtype=float)

    if len(np.unique(x)) < 2:
        raise ValueError("標準品濃度必須包含至少 2 種不同數值！")

    if force_zero:
        # 強制通過原點 y = ax
        slope = np.sum(x * y) / np.sum(x ** 2)
        intercept = 0.0
        y_pred = slope * x
        ss_res = np.sum((y - y_pred) ** 2)
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot != 0 else 0.0
        r_value = math.sqrt(max(0.0, r_squared))
        # 殘差標準差
        n = len(x)
        sy = math.sqrt(ss_res / (n - 1)) if n > 1 else 0.0
    else:
        # 一般最小平方法 y = ax + b
        res = stats.linregress(x, y)
        slope = float(res.slope)
        intercept = float(res.intercept)
        r_squared = float(res.rvalue ** 2)
        r_value = float(res.rvalue)
        # 估計標準誤 (Standard Error of the estimate)
        y_pred = slope * x + intercept
        residuals = y - y_pred
        n = len(x)
        sy = math.sqrt(np.sum(residuals ** 2) / (n - 2)) if n > 2 else 0.0

    # LOD / LOQ 計算 (依 IUPAC 定義：LOD = 3.3 * sy / slope, LOQ = 10 * sy / slope)
    lod = (3.3 * sy / slope) if slope != 0 else 0.0
    loq = (10.0 * sy / slope) if slope != 0 else 0.0

    # 未知樣品濃度反算
    unknown_results = []
    if unknowns:
        for u in unknowns:
            s_id = str(u.get("sample_id", "Unknown"))
            sig = float(u.get("signal", 0.0))
            df = float(u.get("dilution_factor", 1.0))
            if df <= 0:
                df = 1.0

            # x = (y - b) / a
            if slope != 0:
                calc_conc = (sig - intercept) / slope
                final_conc = calc_conc * df
            else:
                calc_conc = 0.0
                final_conc = 0.0

            is_below_lod = calc_conc < lod
            is_below_loq = calc_conc < loq

            unknown_results.append({
                "sample_id": s_id,
                "raw_signal": sig,
                "dilution_factor": df,
                "instrument_conc": round(calc_conc, 4),
                "final_conc": round(final_conc, 4),
                "is_below_lod": is_below_lod,
                "is_below_loq": is_below_loq
            })

    return {
        "slope": round(slope, 6),
        "intercept": round(intercept, 6),
        "r_squared": round(r_squared, 6),
        "r_value": round(r_value, 6),
        "residual_std": round(sy, 6),
        "lod": round(lod, 4),
        "loq": round(loq, 4),
        "formula": f"y = {slope:.4g}x {'+' if intercept >= 0 else '-'} {abs(intercept):.4g}",
        "standards": [
            {
                "concentration": float(standards[i]["concentration"]),
                "signal": float(standards[i]["signal"]),
                "fitted_signal": round(float(y_pred[i]), 4)
            } for i in range(len(standards))
        ],
        "unknowns": unknown_results
    }

def export_to_excel_bytes(calc_data: Dict[str, Any], title: str = "ICP-MS 檢量線計算報表") -> bytes:
    """生成並輸出格式化 Excel 試算表二進位資料"""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        # 工作表 1：摘要與回歸方程式
        summary_rows = [
            {"項目": "檢量線回歸方程式", "數值": calc_data.get("formula")},
            {"項目": "決定係數 (R²)", "數值": calc_data.get("r_squared")},
            {"項目": "相關係數 (r)", "數值": calc_data.get("r_value")},
            {"項目": "斜率 (Slope, a)", "數值": calc_data.get("slope")},
            {"項目": "截距 (Intercept, b)", "數值": calc_data.get("intercept")},
            {"項目": "偵測極限 (LOD, 3.3 s/m)", "數值": calc_data.get("lod")},
            {"項目": "定量極限 (LOQ, 10 s/m)", "數值": calc_data.get("loq")},
        ]
        pd.DataFrame(summary_rows).to_excel(writer, sheet_name="檢量線參數", index=False)

        # 工作表 2：標準品數據
        std_df = pd.DataFrame(calc_data.get("standards", []))
        if not std_df.empty:
            std_df.rename(columns={
                "concentration": "標準濃度 (ppb/ppm)",
                "signal": "儀器訊號 (cps)",
                "fitted_signal": "回歸擬合訊號 (cps)"
            }, inplace=True)
            std_df.to_excel(writer, sheet_name="標準品數據", index=False)

        # 工作表 3：未知樣品分析結果
        unk_df = pd.DataFrame(calc_data.get("unknowns", []))
        if not unk_df.empty:
            unk_df.rename(columns={
                "sample_id": "樣品編號",
                "raw_signal": "儀器測得訊號",
                "dilution_factor": "稀釋倍率",
                "instrument_conc": "儀器直讀濃度",
                "final_conc": "最終樣品濃度 (含稀釋)",
                "is_below_lod": "低於 LOD",
                "is_below_loq": "低於 LOQ"
            }, inplace=True)
            unk_df.to_excel(writer, sheet_name="未知樣品結果", index=False)

    output.seek(0)
    return output.getvalue()
