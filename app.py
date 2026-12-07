"""Streamlit 本地报价界面。

启动：streamlit run app.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config import OUTPUT_DIR, ensure_dirs, load_all, reset_config, save_config
from src.exporter import export_quote
from src.folder_picker import pick_folder
from src.geometry import ring_volume_cm3, weight_g
from src.ingest import list_drawings
from src.material import (
    UNRECOGNIZED,
    UNKNOWN_STATUS,
    material_warning,
    strip_material_warnings,
    strip_unrecognized_warning,
)
from src.models import DrawingResult
from src.pipeline import process_drawing, repricing_from_cache, reprice
from src.pricing import status_for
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


def apply_pending_folder():
    """在输入框创建前应用文件夹选择结果，避免直接改 widget 状态报错。"""
    pending = st.session_state.pop("_pending_folder", None)
    if pending:
        st.session_state["folder"] = pending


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
    pricing = cfg.get("pricing", {})
    fixed_fee = float(pricing.get("fixed_fee_per_piece", 0.0) or 0.0)
    min_price = float(pricing.get("min_unit_price", 0.0) or 0.0)
    rows = []
    for i, r in enumerate(results, 1):
        vol = r.volume_override or r.volume_cm3
        key = r.material_key if r.material_key in mats else ""
        m = mats.get(key, {}) if key else {}
        density = m.get("density_g_cm3") or (r.density if key else None)
        price_kg = m.get("price_per_kg") or (r.price_per_kg if key else None)
        w = weight_g(vol, density) if vol and density else None
        cost = round(w / 1000 * price_kg, 2) if w and price_kg else None
        coeff = r.coeff or 1.0
        if not key:
            unit_price = 0.0
        else:
            unit_price = round(max(cost * coeff + fixed_fee, min_price), 2) if cost is not None else None
        status = r.status
        if not key and status != "识别失败":
            status = UNKNOWN_STATUS
        rows.append({
            "序号": i,
            "文件": Path(r.file).name,
            "图号": r.drawing_no,
            "品号": r.part_no,
            "型号": r.model,
            "材质": key or UNRECOGNIZED,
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
            "状态": status,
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
        raw_mat = row.get("材质")
        if raw_mat is None or pd.isna(raw_mat) or str(raw_mat).strip() in ("", UNRECOGNIZED):
            mat = ""
        else:
            mat = str(raw_mat).strip()
        if mat and mat not in cfg.get("materials", {}).get("materials", {}):
            mat = ""
        if mat != (r.material_key or ""):
            r.material_key = mat
            r.material_source = "manual" if mat else "none"
            r.warnings = strip_material_warnings(r.warnings)
            warning = material_warning("none" if not mat else "manual", mat)
            if warning:
                r.warnings.append(warning)
            material_changed = True
        else:
            r.material_key = mat
            material_changed = False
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
        if material_changed:
            material_override = r.material_key or None
        elif r.material_source == "manual":
            material_override = r.material_key
        else:
            # 文件名/文件夹推断或图纸识别结果不写成人工修正，
            # 保留“请核对”提示，避免下次启动被当成人工确认。
            material_override = None
        overrides.update(name, {
            "od": r.od, "id": r.id, "height": r.height,
            "material_key": material_override,
            "material_source": "manual" if material_override else None,
            "volume_override": r.volume_override,
            "coeff": user_coeff,
        })
    return results


# ---------------------------------------------------------------- 参数设置

def _collect_materials(edited: pd.DataFrame, old_mats: dict) -> dict:
    out: dict = {}
    for _, row in edited.iterrows():
        key = str(row.get("材质代码") or "").strip()
        if not key or key.lower() == "nan" or key in out:
            continue
        density = pd.to_numeric(row.get("密度g/cm³"), errors="coerce")
        price = pd.to_numeric(row.get("单价元/kg"), errors="coerce")
        if pd.isna(density) or pd.isna(price):
            continue
        old = old_mats.get(key, {})
        label = row.get("名称")
        label = str(label).strip() if pd.notna(label) and str(label).strip() else old.get("label", key)
        out[key] = {
            "label": label,
            "aliases": list(old.get("aliases", [key])),
            "density_g_cm3": round(float(density), 4),
            "price_per_kg": float(price),
        }
    return out


def _collect_coeffs(edited: pd.DataFrame) -> list[dict]:
    out: list[dict] = []
    for _, row in edited.iterrows():
        grade = pd.to_numeric(row.get("精度等级"), errors="coerce")
        coeff = pd.to_numeric(row.get("系数"), errors="coerce")
        if pd.isna(grade) or pd.isna(coeff):
            continue
        out.append({"grade": int(grade), "coeff": float(coeff)})
    out.sort(key=lambda x: x["grade"])
    return out


def render_settings(cfg):
    st.subheader("材料参数")
    st.caption(
        "修改后点「保存参数」生效：绿色版写入 exe 旁的 `config/`，"
        "安装版写入 `%LOCALAPPDATA%\\QuoteSystem\\config\\`。保存后会按新参数重算已识别图纸。"
    )
    mats = cfg.get("materials", {}).get("materials", {})
    mat_rows = [
        {
            "材质代码": key,
            "名称": val.get("label", ""),
            "密度g/cm³": val.get("density_g_cm3"),
            "单价元/kg": val.get("price_per_kg"),
        }
        for key, val in mats.items()
    ]
    mat_df = pd.DataFrame(mat_rows, columns=["材质代码", "名称", "密度g/cm³", "单价元/kg"])
    edited_mats = st.data_editor(
        mat_df,
        key="settings_materials",
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        column_config={
            "材质代码": st.column_config.TextColumn(help="如 RBSIC、SSIC；识别结果按此代码匹配"),
            "名称": st.column_config.TextColumn(help="仅用于显示"),
            "密度g/cm³": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.4f"),
            "单价元/kg": st.column_config.NumberColumn(min_value=0.0, step=0.5, format="%.2f"),
        },
    )

    st.subheader("精度系数")
    st.caption("按图纸最严公差推算 IT 等级后取系数；系数已含磨削/加工费。")
    coeff_rows = [
        {"精度等级": int(item.get("grade", 0)), "系数": item.get("coeff")}
        for item in cfg.get("pricing", {}).get("precision_coeff", [])
    ]
    coeff_df = pd.DataFrame(coeff_rows, columns=["精度等级", "系数"])
    edited_coeff = st.data_editor(
        coeff_df,
        key="settings_coeffs",
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        column_config={
            "精度等级": st.column_config.NumberColumn(min_value=0, max_value=30, step=1),
            "系数": st.column_config.NumberColumn(min_value=0.0, step=0.05, format="%.2f"),
        },
    )

    st.subheader("其他报价参数")
    st.caption("未识别材质将显示为「未识别」并按 0 元计价，需在报价单中人工选择材质后报价。")

    c1, c2 = st.columns(2)
    default_grade = c1.number_input(
        "默认精度等级", min_value=0, max_value=30,
        value=int(cfg.get("pricing", {}).get("default_grade", 11) or 11),
    )
    round_digits = c2.number_input(
        "金额保留小数位", min_value=0, max_value=6,
        value=int(cfg.get("pricing", {}).get("round_digits", 2) or 2),
    )
    c4, c5 = st.columns(2)
    fixed_fee = c4.number_input(
        "固定附加费（元/件）", min_value=0.0,
        value=float(cfg.get("pricing", {}).get("fixed_fee_per_piece", 0.0) or 0.0),
        step=1.0, format="%.2f",
    )
    min_price = c5.number_input(
        "最低单价（元/件）", min_value=0.0,
        value=float(cfg.get("pricing", {}).get("min_unit_price", 0.0) or 0.0),
        step=1.0, format="%.2f",
    )

    st.divider()
    b1, b2 = st.columns([2, 1])
    if b1.button("保存参数并重算", type="primary", use_container_width=True):
        new_mats = _collect_materials(edited_mats, mats)
        if not new_mats:
            st.error("至少保留一种有效材质（材质代码、密度、单价不能为空）")
        else:
            new_coeffs = _collect_coeffs(edited_coeff)
            if not new_coeffs:
                st.error("至少保留一条有效精度系数")
            else:
                materials_cfg = dict(cfg.get("materials") or {})
                materials_cfg["materials"] = new_mats
                pricing_cfg = dict(cfg.get("pricing") or {})
                pricing_cfg["precision_coeff"] = new_coeffs
                pricing_cfg.update({
                    "default_grade": int(default_grade),
                    "round_digits": int(round_digits),
                    "fixed_fee_per_piece": float(fixed_fee),
                    "min_unit_price": float(min_price),
                })
                save_config("materials.yaml", materials_cfg)
                save_config("pricing.yaml", pricing_cfg)
                get_cfg.clear()
                new_cfg = load_all()
                results = st.session_state.get("results", [])
                if results:
                    st.session_state.results = repricing_from_cache(results, new_cfg)
                st.session_state["_flash"] = "参数已保存，报价已按新参数重算"
                st.rerun()

    with b2:
        confirm_reset = st.checkbox("确认恢复默认", help="会覆盖当前材料与系数")
        if st.button("恢复默认参数", use_container_width=True, disabled=not confirm_reset):
            restored = reset_config()
            get_cfg.clear()
            new_cfg = load_all()
            results = st.session_state.get("results", [])
            if results:
                st.session_state.results = repricing_from_cache(results, new_cfg)
            st.session_state["_flash"] = (
                "已恢复默认参数" if restored
                else "开发模式：仓库 config/ 本身就是默认参数；如需还原请用 git checkout config/"
            )
            st.rerun()


def main():
    init_state()
    ensure_dirs()
    apply_pending_folder()
    cfg = get_cfg()

    st.title("📐 图纸识别 · 自动报价系统")
    st.caption("OCR + 规则解析，全程本地运行；参数可在「参数设置」页修改")
    flash = st.session_state.pop("_flash", None)
    if flash:
        st.success(flash)

    with st.sidebar:
        st.header("识别设置")
        col_input, col_btn = st.columns([4, 1], vertical_alignment="bottom")
        with col_input:
            folder = st.text_input("图纸目录", key="folder")
        with col_btn:
            if st.button("📁", help="选择图纸目录", use_container_width=True):
                chosen = pick_folder(st.session_state.get("folder"))
                if chosen:
                    st.session_state["_pending_folder"] = chosen
                    st.rerun()
                else:
                    st.info("未选择目录，可手动输入路径")
        use_cache = st.checkbox("使用识别缓存", value=True)
        if st.button("开始批量识别", type="primary", use_container_width=True):
            run_batch(folder, use_cache)

        st.divider()
        st.subheader("当前参数")
        mats = cfg["materials"].get("materials", {})
        for k, v in mats.items():
            st.caption(f"**{k}**　ρ={v.get('density_g_cm3')} g/cm³　{v.get('price_per_kg')} 元/kg")
        st.caption("精度系数：" + "、".join(f"IT{x['grade']}×{x['coeff']}" for x in cfg["pricing"].get("precision_coeff", [])))
        st.caption("💡 在「参数设置」页可直接修改")

        st.divider()
        st.caption(f"报价单保存位置：\n{OUTPUT_DIR}")
        if st.button("打开报价单文件夹", use_container_width=True):
            try:
                os.startfile(str(OUTPUT_DIR))  # type: ignore[attr-defined]
            except Exception as e:
                st.warning(f"无法打开文件夹：{e}")

    results = st.session_state.results
    tab_quote, tab_detail, tab_issue, tab_settings = st.tabs(
        ["报价单", "尺寸明细", "异常复核", "参数设置"]
    )

    with tab_quote:
        if not results:
            st.info("在左侧选择图纸目录，点击「开始批量识别」。首次识别每张图约需数十秒，之后走缓存。")
        else:
            render_quote(results, cfg)

    with tab_detail:
        if results:
            render_detail(results)
        else:
            st.info("识别完成后可在这里查看图纸预览与尺寸明细。")

    with tab_issue:
        if results:
            render_issue(results)
        else:
            st.info("识别完成后可在这里查看异常复核结果。")

    with tab_settings:
        render_settings(cfg)


def render_quote(results, cfg):
    df = build_table(results)
    st.subheader("报价单（可直接修改 材质 / 外径 / 内径 / 高 / 体积覆盖 / 报价系数）")
    st.caption("「估算」=是 表示图纸标题栏没有规格，外径/内径/高由尺寸自动推算，请核对后保存。未识别材质可在「材质」列下拉选择，单价会立即重算。")
    edited = st.data_editor(
        df,
        key="quote_editor",
        use_container_width=True,
        hide_index=True,
        column_config={
            "文件": st.column_config.TextColumn(width="medium", disabled=True),
            "材质": st.column_config.SelectboxColumn(
                options=[UNRECOGNIZED] + list(cfg["materials"].get("materials", {}).keys())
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
    pricing = cfg.get("pricing", {})
    fixed_fee = float(pricing.get("fixed_fee_per_piece", 0.0) or 0.0)
    min_price = float(pricing.get("min_unit_price", 0.0) or 0.0)
    recalc = edited.copy()
    for idx, row in recalc.iterrows():
        raw_mat = row.get("材质")
        if raw_mat is None or pd.isna(raw_mat) or str(raw_mat).strip() in ("", UNRECOGNIZED):
            key = ""
        else:
            key = str(raw_mat).strip()
        if key and key not in mats:
            key = ""
        m = mats.get(key, {}) if key else {}
        density = m.get("density_g_cm3") if key else None
        price_kg = m.get("price_per_kg") if key else None

        def _positive(v):
            if v is None or not pd.notna(v):
                return None
            try:
                v = float(v)
            except (TypeError, ValueError):
                return None
            return v if v > 0 else None

        od = _positive(row.get("外径mm"))
        id_ = _positive(row.get("内径mm"))
        h = _positive(row.get("高mm"))
        vol_override = _positive(row.get("体积覆盖"))
        vol = vol_override or ring_volume_cm3(od, id_, h)
        w = weight_g(vol, density) if vol and density else None
        cost = round(w / 1000 * price_kg, 2) if w and price_kg else None
        coeff = row["报价系数"] if pd.notna(row["报价系数"]) else 1.0
        if od and id_ and h:
            recalc.at[idx, "规格"] = f"{float(od):g}*{float(id_):g}*{float(h):g}"
        recalc.at[idx, "材质"] = key or UNRECOGNIZED
        recalc.at[idx, "体积cm³"] = round(vol, 2) if vol else None
        recalc.at[idx, "重量g"] = round(w, 1) if w else None
        recalc.at[idx, "材料单价元/kg"] = price_kg
        recalc.at[idx, "材料成本元"] = cost
        if not key:
            unit_price = 0.0
        else:
            unit_price = round(max(cost * coeff + fixed_fee, min_price), 2) if cost is not None else None
        recalc.at[idx, "单价元/件"] = unit_price
        base_warnings = strip_unrecognized_warning(
            [w for w in str(row.get("备注") or "").split("；") if w]
        )
        recalc.at[idx, "状态"] = status_for(
            key,
            unit_price,
            str(row.get("估算") or "") == "是",
            base_warnings,
        )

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
    unknown_n = int((recalc["材质"] == UNRECOGNIZED).sum())
    if unknown_n:
        st.warning(
            f"有 {unknown_n} 张图纸未识别材质，请在「材质」列选择材质；"
            "未选择时单价按 0 元计。"
        )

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


def render_detail(results):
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
        st.write(f"**材质** {r.material_key or UNRECOGNIZED}　**规格** {r.spec_raw or '-'}　**单位** {r.unit or '-'}")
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


def render_issue(results):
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
