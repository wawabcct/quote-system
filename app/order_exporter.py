"""历史报价记录持久化与第⑦步《演示生产订单》Excel / PDF 导出。"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.drawing_exporter import export_process_drawing
from app.models import AppConfig, DemoOrder, QuoteRecord
from app.paths import get_quote_records_path


def load_quote_records() -> List[QuoteRecord]:
    """读取全部持久化报价记录（按创建时间倒序）。"""
    path = get_quote_records_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [QuoteRecord.from_dict(x) for x in data]
    except Exception:
        return []


def save_quote_record(record: QuoteRecord) -> Path:
    """新增或覆盖保存报价记录到 config/quote_records.json。"""
    records = load_quote_records()
    updated = [r for r in records if r.record_id != record.record_id]
    updated.insert(0, record)
    path = get_quote_records_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(r) for r in updated], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def delete_quote_record(record_id: str) -> None:
    """删除指定报价记录。"""
    records = [r for r in load_quote_records() if r.record_id != record_id]
    path = get_quote_records_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(r) for r in records], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def export_demo_order_excel(order: DemoOrder, out_path: str | Path) -> Path:
    """导出可交付的《演示生产订单》Excel 工作簿（含明细、工艺摘要与全流程人工审核追溯）。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "演示生产订单"

    thin = Side(style="thin", color="CBD5E1")
    med = Side(style="medium", color="1E3A8A")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    tot_border = Border(left=thin, right=thin, top=med, bottom=med)
    title_font = Font(name="微软雅黑", size=15, bold=True, color="0F172A")
    sec_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    hdr_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    sub_font = Font(name="微软雅黑", size=10, bold=True, color="1E293B")
    body_font = Font(name="微软雅黑", size=10, color="0F172A")
    tot_font = Font(name="微软雅黑", size=10, bold=True, color="991B1B")

    sec_fill = PatternFill("solid", fgColor="334155")
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    tot_fill = PatternFill("solid", fgColor="FEF2F2")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    ws.merge_cells("A1:K1")
    ws["A1"] = "智能机加工生产订单（演示交付单）"
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 34

    rec = order.record
    items = [it for it in (rec.items if rec else []) if it.selected]
    meta = [
        ("订单编号", order.order_no, "引用报价单号", order.quote_no, "下单日期", order.created_at),
        ("客户名称", order.customer_name, "联系人/电话", f"{order.contact_name} {order.contact_phone}".strip(), "要求交货期", order.delivery_date),
        ("付款方式", order.payment_terms, "下单审核人", order.review.reviewer or "未填", "下单备注", order.order_remark),
    ]
    for r_off, (k1, v1, k2, v2, k3, v3) in enumerate(meta, start=2):
        ws.cell(r_off, 1, k1).font = sub_font
        ws.merge_cells(start_row=r_off, start_column=2, end_row=r_off, end_column=3)
        ws.cell(r_off, 2, v1).font = body_font
        ws.cell(r_off, 4, k2).font = sub_font
        ws.merge_cells(start_row=r_off, start_column=5, end_row=r_off, end_column=6)
        ws.cell(r_off, 5, v2).font = body_font
        ws.cell(r_off, 7, k3).font = sub_font
        ws.merge_cells(start_row=r_off, start_column=8, end_row=r_off, end_column=11)
        ws.cell(r_off, 8, v3).font = body_font
        ws.row_dimensions[r_off].height = 22
        for c in range(1, 12):
            ws.cell(r_off, c).border = border
            ws.cell(r_off, c).alignment = center

    ws.merge_cells("A6:K6")
    ws["A6"] = "一、订单产品清单与工艺要求"
    ws["A6"].font = sec_font
    ws["A6"].fill = sec_fill
    ws["A6"].alignment = left
    ws.row_dimensions[6].height = 22

    headers = ["序号", "图号", "零件名称", "材质", "成型工艺", "成品规格(OD*ID*H)", "数量(件)", "含税单价(元)", "含税金额(元)", "交期(天)", "关键工艺摘要"]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(7, c, h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = center
    ws.row_dimensions[7].height = 25

    start_r = 8
    for idx, it in enumerate(items, start=1):
        r = start_r + idx - 1
        vals = [
            idx, it.drawing_no, it.part_name, it.material, it.effective_press_mode,
            f"{it.od:g}*{it.id_val:g}*{it.height:g}", int(it.quantity),
            float(it.quote.unit_price_incl_tax), f"=ROUND(G{r}*H{r},2)",
            int(it.delivery_days), it.process_summary,
        ]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(r, c, v)
            cell.font = body_font
            cell.border = border
            cell.alignment = right if c in (7, 8, 9, 10) else (left if c == 11 else center)
            if c in (8, 9):
                cell.number_format = "#,##0.00"
        ws.row_dimensions[r].height = 24

    end_r = max(start_r, start_r + len(items) - 1)
    tot_r = end_r + 1
    ws.merge_cells(f"A{tot_r}:F{tot_r}")
    ws.cell(tot_r, 1, "订单合计").font = tot_font
    ws.cell(tot_r, 7, f"=SUM(G{start_r}:G{end_r})").font = tot_font
    ws.cell(tot_r, 9, f"=SUM(I{start_r}:I{end_r})").font = tot_font
    ws.cell(tot_r, 9).number_format = "#,##0.00"
    for c in range(1, 12):
        cell = ws.cell(tot_r, c)
        cell.fill = tot_fill
        cell.border = tot_border
        if c in (7, 9):
            cell.alignment = right
        else:
            cell.alignment = center
    ws.row_dimensions[tot_r].height = 24

    # 二、全流程人工审核追溯表
    rev_title_r = tot_r + 2
    ws.merge_cells(start_row=rev_title_r, start_column=1, end_row=rev_title_r, end_column=11)
    ws.cell(rev_title_r, 1, "二、全流程人工审核签核追溯记录（第②~⑦步）").font = sec_font
    ws.cell(rev_title_r, 1).fill = sec_fill
    ws.cell(rev_title_r, 1).alignment = left

    rev_hdr_r = rev_title_r + 1
    rev_hdrs = ["图号/范围", "审核环节", "审核状态", "审核人", "审核日期", "审核备注"]
    for c_i, h_t in enumerate(rev_hdrs, start=1):
        cell = ws.cell(rev_hdr_r, c_i, h_t)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = center
    ws.merge_cells(start_row=rev_hdr_r, start_column=6, end_row=rev_hdr_r, end_column=11)

    stage_names = [
        ("recognize", "② 图纸识别审核"),
        ("bubble", "③ 气泡标注审核"),
        ("process", "④ 工艺计算审核"),
        ("drawing", "⑤ 加工图纸确认审核"),
    ]
    rr = rev_hdr_r + 1
    for it in items:
        for skey, sname in stage_names:
            rv = it.reviews.get(skey)
            ws.cell(rr, 1, it.drawing_no).font = body_font
            ws.cell(rr, 2, sname).font = body_font
            ws.cell(rr, 3, rv.status if rv else "待审核").font = body_font
            ws.cell(rr, 4, rv.reviewer if rv else "").font = body_font
            ws.cell(rr, 5, rv.date if rv else "").font = body_font
            ws.merge_cells(start_row=rr, start_column=6, end_row=rr, end_column=11)
            ws.cell(rr, 6, rv.remark if rv else "").font = body_font
            for c_i in range(1, 12):
                ws.cell(rr, c_i).border = border
                ws.cell(rr, c_i).alignment = left if c_i >= 6 else center
            rr += 1

    global_stages = []
    if rec:
        global_stages.append(("整单报价", "⑥ 智能报价审核", rec.review))
    global_stages.append(("整单下单", "⑦ 演示订单确认", order.review))
    for scope, sname, rv in global_stages:
        ws.cell(rr, 1, scope).font = body_font
        ws.cell(rr, 2, sname).font = body_font
        ws.cell(rr, 3, rv.status).font = body_font
        ws.cell(rr, 4, rv.reviewer).font = body_font
        ws.cell(rr, 5, rv.date).font = body_font
        ws.merge_cells(start_row=rr, start_column=6, end_row=rr, end_column=11)
        ws.cell(rr, 6, rv.remark).font = body_font
        for c_i in range(1, 12):
            ws.cell(rr, c_i).border = border
            ws.cell(rr, c_i).alignment = left if c_i >= 6 else center
        rr += 1

    widths = [8, 20, 16, 20, 14, 18, 12, 14, 14, 10, 38]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w

    wb.save(str(out))
    return out


def export_demo_order_pdf(order: DemoOrder, config: AppConfig, out_path: str | Path) -> Path:
    """导出图文并茂的《演示生产订单》PDF 文档（含加工图纸缩略图与全流程审核记录）。"""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image as RLImage, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    font_name = "Helvetica"
    win_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fp in (win_dir / "Fonts" / "simhei.ttf", win_dir / "Fonts" / "simsun.ttc", win_dir / "Fonts" / "msyh.ttc"):
        if fp.exists():
            try:
                pdfmetrics.registerFont(TTFont("CNFont", str(fp)))
                font_name = "CNFont"
                break
            except Exception:
                pass

    doc = SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    st_title = ParagraphStyle("Title", fontName=font_name, fontSize=16, leading=22, alignment=1)
    st_h2 = ParagraphStyle("H2", fontName=font_name, fontSize=11, leading=16, spaceBefore=8, spaceAfter=4)
    st_body = ParagraphStyle("Body", fontName=font_name, fontSize=9, leading=13)

    story = []
    story.append(Paragraph(f"{config.supplier_name} · 演示生产订单", st_title))
    story.append(Spacer(1, 6 * mm))

    rec = order.record
    items = [it for it in (rec.items if rec else []) if it.selected]

    meta_data = [
        ["订单编号", order.order_no, "引用报价单号", order.quote_no],
        ["客户名称", order.customer_name, "下单日期", order.created_at],
        ["联系人", f"{order.contact_name} {order.contact_phone}".strip() or "-", "要求交货期", order.delivery_date or "-"],
        ["付款条款", order.payment_terms, "下单审核人", f"{order.review.reviewer or '-'} ({order.review.status})"],
    ]
    t_meta = Table(meta_data, colWidths=[26 * mm, 64 * mm, 28 * mm, 64 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_meta)
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("一、产品报价与工艺清单", st_h2))
    prod_rows = [["序号", "图号", "材质", "工艺", "规格(mm)", "数量", "含税单价", "含税小计"]]
    tot_qty = 0
    tot_amt = 0.0
    for idx, it in enumerate(items, start=1):
        tot_qty += int(it.quantity)
        tot_amt += float(it.quote.subtotal_incl_tax)
        prod_rows.append([
            str(idx),
            it.drawing_no,
            it.material,
            it.effective_press_mode,
            f"{it.od:g}*{it.id_val:g}*{it.height:g}",
            str(it.quantity),
            f"¥{it.quote.unit_price_incl_tax:,.2f}",
            f"¥{it.quote.subtotal_incl_tax:,.2f}",
        ])
    prod_rows.append(["合计", "", "", "", "", str(tot_qty), "", f"¥{tot_amt:,.2f}"])

    t_prod = Table(prod_rows, colWidths=[12 * mm, 32 * mm, 32 * mm, 20 * mm, 28 * mm, 16 * mm, 20 * mm, 22 * mm])
    t_prod.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF2F2")),
        ("ALIGN", (5, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_prod)
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("二、全流程人工审核签核记录", st_h2))
    rev_rows = [["范围/图号", "审核环节", "状态", "审核人", "日期", "备注"]]
    for it in items:
        for skey, sname in [("recognize", "②识别"), ("bubble", "③气泡"), ("process", "④工艺"), ("drawing", "⑤加工图")]:
            rv = it.reviews.get(skey)
            rev_rows.append([
                it.drawing_no, sname,
                rv.status if rv else "待审核",
                rv.reviewer if rv else "-",
                rv.date if rv else "-",
                (rv.remark if rv else "")[:28],
            ])
    if rec:
        rev_rows.append(["整单", "⑥报价", rec.review.status, rec.review.reviewer or "-", rec.review.date or "-", rec.review.remark[:28]])
    rev_rows.append(["整单", "⑦下单", order.review.status, order.review.reviewer or "-", order.review.date or "-", order.review.remark[:28]])

    t_rev = Table(rev_rows, colWidths=[30 * mm, 22 * mm, 18 * mm, 22 * mm, 24 * mm, 66 * mm])
    t_rev.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_rev)

    # 附加生产加工图纸缩略图页
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        for idx, it in enumerate(items, start=1):
            if not it.file_path or not Path(it.file_path).exists():
                continue
            try:
                img_path = export_process_drawing(it, config, tdir / f"proc_{idx}.jpg", fmt="jpg")
                story.append(PageBreak())
                story.append(Paragraph(f"附图 {idx}：{it.drawing_no}（{it.material} | {it.effective_press_mode}）", st_h2))
                story.append(Paragraph(f"工艺摘要：{it.process_summary}", st_body))
                story.append(Spacer(1, 3 * mm))
                story.append(RLImage(str(img_path), width=178 * mm, height=130 * mm, kind="proportional"))
            except Exception:
                pass
        doc.build(story)

    return out
