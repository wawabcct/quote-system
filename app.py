"""Streamlit 本地报价界面。

启动：streamlit run app.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config import OUTPUT_DIR, ensure_dirs, load_all
from src.exporter import export_quote
from src.geometry import ring_volume_cm3, weight_g
from src.ingest import list_drawings
from src.models import DrawingResult
from src.pipeline import process_drawing, reprice
from src import overrides

st.set_page_config(page_title="图纸智能报价", page_icon="📐", layout="wide")

DEFAULT_FOLDER = r"D:\MLLM - FDE练手项目\DX101A"
if not Path(DEFAULT_FOLDER).exists():
    # 换机器/打包分发后没有该目录，默认指向桌面，避免空白路径
    _desktop = Path.home() / "Desktop"
    DEFAULT_FOLDER = str(_desktop if _desktop.exists() else Path.home())


@st.cache_resource
def get_cfg():
    return load_all()


def init_state():
    st.session_state.setdefault("results", [])
    st.session_state.setdefault("folder", DEFAULT_FOLDER)


def run_batch(folder: str, use_cache: bool):
    cfg = get_cfg()
    files = list_drawings(folder)
    if not files:
        st.warning("目录中没有找到 JPG/PNG/PDF 图纸")
        return

    progress = st.progress(0.0, text="准备识别…")
    status = st.empty()
    results = []
    t0 = time.time()
    for i, f in enumerate(files, 1):
        progress.progress((i - 1) / len(files), text=f"[{i}/{len(files)}] {f.name}")
        try:
            r = process_drawing(f, cfg, use_cache=use_cache)
        except Exception as e:
            r = DrawingResult(file=str(f), status="识别失败", warnings=[f"{type(e).__name__}: {e}"])
        results.append(r)
    progress.progress(1.0, text=f"完成，用时 {time.time() - t0:.1f}s")
    status.success(f"已识别 {len(results)} 张图纸")
    st.session_state.results = results


def build_table(results):
    cfg = get_cfg()
    mats = cfg["materials"].get("materials", {})
    rows = []
    for i, r in enumerate(results, 1):
        vol = r.volume_override or r.volume_cm3
        m = mats.get(r.material_key, {})
        density = m.get("density_g_cm3") or r.density or 0
        price_kg = m.get("price_per_kg") or r.price_per_kg or 0
        w = weight_g(vol, density) if vol else None
        cost = round(w / 1000 * price_kg, 2) if w and price_kg else None
        coeff = r.coeff or 1.0
        unit_price = round(cost * coeff, 2) if cost is not None else None
        rows.append({
            "序号": i,
            "文件": Path(r.file).name,
            "图号": r.drawing_no,
            "品号": r.part_no,
            "型号": r.model,
            "材质": r.material_key or "",
            "规格": f"{r.od:g}*{r.id:g}*{r.height:g}" if r.od and r.id and r.height else "",
            "外径mm": r.od,
            "内径mm": r.id,
            "高mm": r.height,
            "体积cm³": round(vol, 2) if vol else None,
            "体积覆盖": r.volume_override,
            "重量g": round(w, 1) if w else None,
            "材料单价元/kg": price_kg,
            "材料成本元": cost,
            "最严公差mm": r.tightest_tol,
            "IT": r.it_grade,
            "报价系数": round(coeff, 2),
            "单价元/件": unit_price,
            "状态": r.status,
            "估算": "是" if r.spec_estimated else "",
            "备注": "；".join(r.warnings),
        })
    return pd.DataFrame(rows)


def apply_edits(results, df, cfg):
    by_name = {Path(r.file).name: r for r in results}
    for _, row in df.iterrows():
        name = row["文件"]
        r = by_name.get(name)
        if not r:
            continue
        mat = row.get("材质") or r.material_key
        r.material_key = mat
        for key, attr in (("外径mm", "od"), ("内径mm", "id"), ("高mm", "height")):
            v = row.get(key)
            if v is not None and pd.notna(v) and float(v) > 0:
                setattr(r, attr, float(v))
        vo = row.get("体积覆盖")
        r.volume_override = float(vo) if vo and pd.notna(vo) and float(vo) > 0 else None
        coeff = row.get("报价系数")
        manual_coeff = float(coeff) if coeff and pd.notna(coeff) and float(coeff) > 0 else None
        if r.od and r.id and r.height:
            r.spec_estimated = False
            r.spec_raw = f"{r.od:g}*{r.id:g}*{r.height:g}"
            r.warnings = [w for w in r.warnings if "估算" not in w and "未识别到规格" not in w]
        # 先按参数自动算一次系数，用户改过才覆盖并持久化
        reprice(r, cfg, material_key=r.material_key, volume_override=r.volume_override)
        auto_coeff = r.coeff
        user_coeff = None
        if manual_coeff is not None and auto_coeff is not None and abs(manual_coeff - auto_coeff) > 1e-9:
            user_coeff = manual_coeff
        reprice(r, cfg, material_key=r.material_key,
                volume_override=r.volume_override, coeff_override=user_coeff)
        overrides.update(name, {
            "od": r.od, "id": r.id, "height": r.height,
            "material_key": r.material_key,
            "volume_override": r.volume_override,
            "coeff": user_coeff,
        })
    return results


def main():
    init_state()
    ensure_dirs()
    cfg = get_cfg()

    st.title("📐 图纸识别 · 自动报价系统")
    st.caption("OCR + 规则解析，全程本地运行；参数在 config/*.yaml 中维护")

    with st.sidebar:
        st.header("识别设置")
        folder = st.text_input("图纸目录", value=st.session_state.folder)
        st.session_state.folder = folder
        use_cache = st.checkbox("使用识别缓存", value=True)
        if st.button("开始批量识别", type="primary", use_container_width=True):
            run_batch(folder, use_cache)

        st.divider()
        st.subheader("当前参数")
        mats = cfg["materials"].get("materials", {})
        for k, v in mats.items():
            st.caption(f"**{k}**　ρ={v.get('density_g_cm3')} g/cm³　{v.get('price_per_kg')} 元/kg")
        st.caption("精度系数：" + "、".join(f"IT{x['grade']}×{x['coeff']}" for x in cfg["pricing"].get("precision_coeff", [])))
        st.caption("⚠️ 参数为占位值，正式报价前请在 config 中替换")

        st.divider()
        st.caption(f"报价单保存位置：\n{OUTPUT_DIR}")
        if st.button("打开报价单文件夹", use_container_width=True):
            try:
                os.startfile(str(OUTPUT_DIR))  # type: ignore[attr-defined]
            except Exception as e:
                st.warning(f"无法打开文件夹：{e}")

    results = st.session_state.results
    if not results:
        st.info("在左侧输入图纸目录，点击「开始批量识别」。首次识别每张图约需数十秒，之后走缓存。")
        st.stop()

    df = build_table(results)
    tab_quote, tab_detail, tab_issue = st.tabs(["报价单", "尺寸明细", "异常复核"])

    with tab_quote:
        st.subheader("报价单（可直接修改 材质 / 外径 / 内径 / 高 / 体积覆盖 / 报价系数）")
        st.caption("「估算」=是 表示图纸标题栏没有规格，外径/内径/高由尺寸自动推算，请核对后保存。")
        edited = st.data_editor(
            df,
            key="quote_editor",
            use_container_width=True,
            hide_index=True,
            column_config={
                "文件": st.column_config.TextColumn(width="medium", disabled=True),
                "材质": st.column_config.SelectboxColumn(
                    options=list(cfg["materials"].get("materials", {}).keys())
                ),
                "外径mm": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.2f"),
                "内径mm": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.2f"),
                "高mm": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.2f"),
                "体积覆盖": st.column_config.NumberColumn(min_value=0.0, step=0.1, format="%.2f"),
                "报价系数": st.column_config.NumberColumn(min_value=0.0, step=0.05, format="%.2f"),
                "单价元/件": st.column_config.NumberColumn(format="%.2f", disabled=True),
            },
            disabled=["序号", "图号", "品号", "型号", "规格", "体积cm³", "重量g",
                      "材料单价元/kg", "材料成本元", "最严公差mm", "IT", "单价元/件",
                      "状态", "估算", "备注"],
        )

        # 用编辑后的值即时重算
        mats = cfg["materials"].get("materials", {})
        recalc = edited.copy()
        for idx, row in recalc.iterrows():
            m = mats.get(row["材质"], {})
            density = m.get("density_g_cm3") or 0
            price_kg = m.get("price_per_kg") or 0
            od, id_, h = row.get("外径mm"), row.get("内径mm"), row.get("高mm")
            vol = row["体积覆盖"] if pd.notna(row.get("体积覆盖")) and row["体积覆盖"] else ring_volume_cm3(od, id_, h)
            w = weight_g(vol, density) if vol else None
            cost = round(w / 1000 * price_kg, 2) if w and price_kg else None
            coeff = row["报价系数"] if pd.notna(row["报价系数"]) else 1.0
            if od and id_ and h:
                recalc.at[idx, "规格"] = f"{float(od):g}*{float(id_):g}*{float(h):g}"
            recalc.at[idx, "体积cm³"] = round(vol, 2) if vol else None
            recalc.at[idx, "重量g"] = round(w, 1) if w else None
            recalc.at[idx, "材料单价元/kg"] = price_kg
            recalc.at[idx, "材料成本元"] = cost
            recalc.at[idx, "单价元/件"] = round(cost * coeff, 2) if cost is not None else None
            if not vol:
                recalc.at[idx, "状态"] = "待补参数"

        st.dataframe(
            recalc[["序号", "图号", "型号", "材质", "规格", "外径mm", "内径mm", "高mm",
                    "体积cm³", "重量g", "材料成本元", "报价系数", "单价元/件", "状态", "估算"]],
            use_container_width=True, hide_index=True,
        )
        total = pd.to_numeric(recalc["单价元/件"], errors="coerce").sum()
        c1, c2, c3 = st.columns(3)
        c1.metric("图纸数量", len(recalc))
        c2.metric("合计金额（元/件）", f"{total:,.2f}")
        c3.metric("需复核", int((recalc["状态"] != "ok").sum()))

        if st.button("保存修改并导出 Excel", type="primary"):
            results = apply_edits(st.session_state.results, edited, cfg)
            st.session_state.results = results
            out = OUTPUT_DIR / f"报价单_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
            export_quote(results, out, cfg)
            st.success(f"已生成：{out}")
            st.download_button(
                "下载报价单", data=out.read_bytes(), file_name=out.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

    with tab_detail:
        names = [Path(r.file).name for r in results]
        pick = st.selectbox("选择图纸", names)
        r = results[names.index(pick)]
        left, right = st.columns([1, 1])
        with left:
            try:
                st.image(r.file, caption=pick, use_container_width=True)
            except Exception as e:
                st.warning(f"图片预览失败：{e}")
        with right:
            st.write(
                f"**图号** {r.drawing_no or '-'}　**品号** {r.part_no or '-'}　**型号** {r.model or '-'}"
            )
            st.write(f"**材质** {r.material or '-'}　**规格** {r.spec_raw or '-'}　**单位** {r.unit or '-'}")
            st.write(f"**体积** {r.effective_volume or '-'} cm³　**重量** {r.weight_g or '-'} g")
            if r.warnings:
                st.warning("；".join(r.warnings))
            items = pd.DataFrame([
                {
                    "序号": it.seq, "图纸尺寸(原文)": it.raw, "特征类型": it.feature_type,
                    "公称值": it.nominal, "上偏差": it.tol_upper, "下偏差": it.tol_lower,
                    "公差带": it.tolerance, "IT": it.it_grade,
                    "工艺尺寸": "是" if it.is_process else "",
                    "置信度": it.confidence,
                }
                for it in r.items
            ])
            st.dataframe(items, use_container_width=True, hide_index=True, height=520)

    with tab_issue:
        issues = []
        for r in results:
            for w in r.warnings:
                issues.append({"文件": Path(r.file).name, "图号": r.drawing_no, "问题": w, "建议": "人工核对图纸后修正"})
            if r.status != "ok" and not r.warnings:
                issues.append({"文件": Path(r.file).name, "图号": r.drawing_no, "问题": r.status, "建议": "检查参数或识别结果"})
        if issues:
            st.dataframe(pd.DataFrame(issues), use_container_width=True, hide_index=True)
        else:
            st.success("无异常")


if __name__ == "__main__":
    main()
