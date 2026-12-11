"""页签3：全参数与系数自定义中心（选择图纸前后均可随时调整并即时重算）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.defaults import create_default_config, save_app_config
from app.models import (
    AppConfig,
    MaterialSpec,
    RbsicAllowanceRow,
    SsicOdIdAllowanceRow,
    SsicSlotAllowanceRow,
    TierRule,
)
from app.ocr_recognizer import list_ollama_models


class ParamsTab(QWidget):
    """全参数自定义与标准库维护中心。"""

    config_applied = Signal()

    def __init__(self, get_config: Callable[[], AppConfig], set_config: Callable[[AppConfig], None], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._set_config = set_config
        self._init_ui()
        self.load_from_config()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        tip = QLabel("说明：以下全部材料库、余量表、收缩比、工艺单价、精度/标准/批量系数与识别配置，均可在选图前后随时修改并立即生效。")
        tip.setStyleSheet("background:#EFF6FF; color:#1E3A8A; padding:8px 10px; border-radius:4px; font-weight:600;")
        root.addWidget(tip)

        self.sub_tabs = QTabWidget()
        root.addWidget(self.sub_tabs, 1)

        self._build_materials_tab()
        self._build_pricing_tab()
        self._build_tiers_tab()
        self._build_allowances_tab()
        self._build_units_and_ocr_tab()

        # 底部操作栏
        bar = QHBoxLayout()
        btn_apply = QPushButton("应用修改并重算全部图纸")
        btn_apply.setProperty("success", True)
        btn_apply.clicked.connect(self._on_apply_clicked)

        btn_save_def = QPushButton("保存为本机永久配置")
        btn_save_def.clicked.connect(self._on_save_default_clicked)

        btn_exp = QPushButton("导出配置方案(.json)")
        btn_exp.setProperty("secondary", True)
        btn_exp.clicked.connect(self._on_export_json)

        btn_imp = QPushButton("导入配置方案(.json)")
        btn_imp.setProperty("secondary", True)
        btn_imp.clicked.connect(self._on_import_json)

        btn_reset = QPushButton("恢复出厂企业标准")
        btn_reset.setProperty("danger", True)
        btn_reset.clicked.connect(self._on_reset_defaults)

        bar.addWidget(btn_apply)
        bar.addWidget(btn_save_def)
        bar.addStretch(1)
        bar.addWidget(btn_exp)
        bar.addWidget(btn_imp)
        bar.addWidget(btn_reset)
        root.addLayout(bar)

    def _build_materials_tab(self) -> None:
        w = QWidget()
        l = QVBoxLayout(w)
        btn_r = QHBoxLayout()
        b_add = QPushButton("+ 新增材料")
        b_add.setProperty("secondary", True)
        b_add.clicked.connect(self._add_material_row)
        b_del = QPushButton("- 删除选中材料")
        b_del.setProperty("danger", True)
        b_del.clicked.connect(self._del_material_row)
        btn_r.addWidget(b_add)
        btn_r.addWidget(b_del)
        btn_r.addStretch(1)
        l.addLayout(btn_r)

        cols = [
            "材料名称", "类别", "成品密度", "压制密度", "单价(元/kg)", "难度系数",
            "损耗率", "外径收缩", "内径收缩", "高度收缩", "等静压外径", "等静压内径",
            "等静压高", "槽宽收缩", "额外余量", "强制等静压(1/0)",
        ]
        self.mat_table = QTableWidget(0, len(cols))
        self.mat_table.setHorizontalHeaderLabels(cols)
        l.addWidget(self.mat_table, 1)
        self.sub_tabs.addTab(w, "1. 材料库与收缩比")

    def _build_pricing_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QHBoxLayout(inner)

        # 左：商务与成型烧结
        g1 = QGroupBox("商务费率与成型/烧结参数")
        f1 = QFormLayout(g1)
        self.sp_tax = self._dspin(0, 1, 3, 0.01)
        self.sp_profit = self._dspin(0, 2, 3, 0.01)
        self.sp_mgmt = self._dspin(0, 1, 3, 0.01)
        self.sp_mat_util = self._dspin(1.0, 3.0, 2, 0.02)
        self.sp_min_price = self._dspin(0, 10000, 2, 5.0)
        self.ed_currency = QLineEdit()

        self.sp_form_base = self._dspin(0, 5000, 2, 1.0)
        self.sp_form_kg = self._dspin(0, 5000, 2, 2.0)
        self.sp_iso_c = self._dspin(0.5, 5.0, 2, 0.05)
        self.sp_hd_c = self._dspin(0.5, 5.0, 2, 0.05)
        self.sp_sinter_kg = self._dspin(0, 5000, 2, 5.0)

        f1.addRow("增值税率 (如0.13):", self.sp_tax)
        f1.addRow("期望利润率 (如0.15):", self.sp_profit)
        f1.addRow("管理运营费率 (如0.08):", self.sp_mgmt)
        f1.addRow("材料下料/损耗加成系数:", self.sp_mat_util)
        f1.addRow("最低单价保护(元):", self.sp_min_price)
        f1.addRow("报价币种:", self.ed_currency)
        f1.addRow("成型基础费(元/件):", self.sp_form_base)
        f1.addRow("成型按重费(元/kg):", self.sp_form_kg)
        f1.addRow("等静压成型倍率系数:", self.sp_iso_c)
        f1.addRow("高密度(1.97-1.99)系数:", self.sp_hd_c)
        f1.addRow("烧结费(元/kg):", self.sp_sinter_kg)
        lay.addWidget(g1)

        # 右：车铣、磨削、抛光与交付标准费用
        g2 = QGroupBox("车铣、磨削、抛光与标准附加费")
        f2 = QFormLayout(g2)
        self.sp_turn_base = self._dspin(0, 5000, 2, 1.0)
        self.sp_turn_cm3 = self._dspin(0, 500, 3, 0.02)
        self.sp_step_fee = self._dspin(0, 1000, 2, 1.0)
        self.sp_groove_fee = self._dspin(0, 1000, 2, 1.0)
        self.sp_hole_fee = self._dspin(0, 1000, 2, 0.5)
        self.sp_slot_fee = self._dspin(0, 1000, 2, 0.5)
        self.sp_fslot_fee = self._dspin(0, 1000, 2, 1.0)
        self.sp_grind_base = self._dspin(0, 5000, 2, 1.0)
        self.sp_grind_cm2 = self._dspin(0, 500, 3, 0.02)
        self.sp_fg_coeff = self._dspin(0.5, 5.0, 2, 0.05)
        self.sp_dg_fee = self._dspin(0, 1000, 2, 1.0)
        self.sp_pol1_fee = self._dspin(0, 2000, 2, 2.0)
        self.sp_pol2_fee = self._dspin(0, 2000, 2, 2.0)
        self.sp_mark_fee = self._dspin(0, 500, 2, 0.5)
        self.sp_pack_fee = self._dspin(0, 500, 2, 0.5)
        self.sp_insp_fee = self._dspin(0, 500, 2, 0.5)

        f2.addRow("生坯车铣基础费(元/件):", self.sp_turn_base)
        f2.addRow("生坯车铣体积费(元/cm³):", self.sp_turn_cm3)
        f2.addRow("单处台阶附加费(元):", self.sp_step_fee)
        f2.addRow("单处环槽附加费(元):", self.sp_groove_fee)
        f2.addRow("单孔钻铣费(元):", self.sp_hole_fee)
        f2.addRow("单槽铣削费(元):", self.sp_slot_fee)
        f2.addRow("磨床细铣小槽(<3mm)费:", self.sp_fslot_fee)
        f2.addRow("磨削基础费(元/件):", self.sp_grind_base)
        f2.addRow("磨削按面积费(元/cm²):", self.sp_grind_cm2)
        f2.addRow("全磨工艺系数:", self.sp_fg_coeff)
        f2.addRow("双面磨附加费(元/件):", self.sp_dg_fee)
        f2.addRow("单面抛光(2条光带)费:", self.sp_pol1_fee)
        f2.addRow("双面抛光(IS-107)费:", self.sp_pol2_fee)
        f2.addRow("打字/批号标记费(元):", self.sp_mark_fee)
        f2.addRow("吸塑/特殊包装费(元):", self.sp_pack_fee)
        f2.addRow("全尺寸检验费(元):", self.sp_insp_fee)
        lay.addWidget(g2)

        scroll.setWidget(inner)
        self.sub_tabs.addTab(scroll, "2. 费率与工艺单价")

    def _build_tiers_tab(self) -> None:
        w = QWidget()
        l = QVBoxLayout(w)
        top = QHBoxLayout()
        bot = QHBoxLayout()

        self.dim_tier_tbl = self._make_tier_table("尺寸公差阶梯系数 (按最严公差 <= 阈值)")
        self.geom_tier_tbl = self._make_tier_table("形位公差阶梯系数 (按跳动/同轴 <= 阈值)")
        self.ra_tier_tbl = self._make_tier_table("表面粗糙度 Ra 阶梯系数 (按 Ra <= 阈值)")
        self.qty_tier_tbl = self._make_tier_table("批量阶梯折扣系数 (按订购数量 >= 阈值)")

        top.addWidget(self.dim_tier_tbl[0])
        top.addWidget(self.geom_tier_tbl[0])
        bot.addWidget(self.ra_tier_tbl[0])
        bot.addWidget(self.qty_tier_tbl[0])
        l.addLayout(top)
        l.addLayout(bot)
        self.sub_tabs.addTab(w, "3. 精度/粗糙度/批量系数")

    def _make_tier_table(self, title: str):
        grp = QGroupBox(title)
        gl = QVBoxLayout(grp)
        tbl = QTableWidget(0, 4)
        tbl.setHorizontalHeaderLabels(["档位说明", "阈值", "倍率系数", "附加费(元)"])
        gl.addWidget(tbl)
        return (grp, tbl)

    def _build_allowances_tab(self) -> None:
        w = QWidget()
        l = QHBoxLayout(w)

        g1 = QGroupBox("RBSiC / DX101A 留磨余量 (Q/DX04-39)")
        l1 = QVBoxLayout(g1)
        self.rb_tbl = QTableWidget(0, 5)
        self.rb_tbl.setHorizontalHeaderLabels(["径下限>", "径上限<=", "内外径余量", "高<=30余量", "高>30余量"])
        l1.addWidget(self.rb_tbl)

        g2 = QGroupBox("SSiC 内外径余量 (Q/DX04-40)")
        l2 = QVBoxLayout(g2)
        self.ss_od_tbl = QTableWidget(0, 3)
        self.ss_od_tbl.setHorizontalHeaderLabels(["径下限>", "径上限<=", "内外径余量"])
        l2.addWidget(self.ss_od_tbl)

        g3 = QGroupBox("SSiC 槽/孔余量 (Q/DX04-43)")
        l3 = QVBoxLayout(g3)
        self.ss_slot_tbl = QTableWidget(0, 5)
        self.ss_slot_tbl.setHorizontalHeaderLabels(["径下限>", "径上限<=", "槽宽余量", "槽距单边", "槽深余量"])
        l3.addWidget(self.ss_slot_tbl)

        l.addWidget(g1, 2)
        l.addWidget(g2, 1)
        l.addWidget(g3, 2)
        self.sub_tabs.addTab(w, "4. 磨加工余量标准表")

    def _build_units_and_ocr_tab(self) -> None:
        w = QWidget()
        l = QHBoxLayout(w)

        # 左：全磨单位 + 报价抬头
        g1 = QGroupBox("全磨单位清单 & 报价单抬头信息")
        f1 = QFormLayout(g1)
        self.ed_supplier = QLineEdit()
        self.ed_quote_prefix = QLineEdit()
        self.ed_def_customer = QLineEdit()
        self.ed_def_author = QLineEdit()
        self.ed_full_units = QPlainTextEdit()
        self.ed_full_units.setPlaceholderText("多个单位用英文逗号分隔，如: A01, B02, K14...")
        f1.addRow("供方单位名称:", self.ed_supplier)
        f1.addRow("报价单号前缀:", self.ed_quote_prefix)
        f1.addRow("默认客户名称:", self.ed_def_customer)
        f1.addRow("默认制单人:", self.ed_def_author)
        f1.addRow("全磨单位清单:", self.ed_full_units)
        l.addWidget(g1, 1)

        # 右：纯本地离线识别与本机 Ollama 配置
        g2 = QGroupBox("纯本地离线图纸识别 & 本机 Ollama 视觉模型配置（不连接外网）")
        f2 = QFormLayout(g2)
        self.cb_rec_mode = QComboBox()
        self.cb_rec_mode.addItem("仅离线 RapidOCR + 规则引擎（零外部依赖，推荐）", "offline_ocr")
        self.cb_rec_mode.addItem("OCR定位 + 本机 Ollama 视觉混合增强", "hybrid")
        self.cb_rec_mode.addItem("仅本机 Ollama 视觉模型", "ollama_vision")
        self.cb_rec_mode.addItem("纯手工录入/校对模式", "manual")

        self.sp_pdf_dpi = QSpinBox(); self.sp_pdf_dpi.setRange(120, 400)
        self.sp_ocr_max = QSpinBox(); self.sp_ocr_max.setRange(1200, 4000)
        self.chk_skip_ref = QCheckBox("扫描时自动跳过标准余量/收缩比参考图")

        self.ed_ollama_url = QLineEdit()
        self.cb_ollama_model = QComboBox()
        self.cb_ollama_model.setEditable(True)
        self.sp_ollama_timeout = QSpinBox(); self.sp_ollama_timeout.setRange(15, 600)

        ol_btn_row = QHBoxLayout()
        btn_test_ol = QPushButton("测试本机 Ollama 连接并刷新模型")
        btn_test_ol.setProperty("secondary", True)
        btn_test_ol.clicked.connect(self._test_ollama)
        ol_btn_row.addWidget(btn_test_ol)

        self.ed_ollama_prompt = QPlainTextEdit()
        self.ed_ollama_prompt.setMaximumHeight(110)

        f2.addRow("识别模式:", self.cb_rec_mode)
        f2.addRow("PDF 渲染 DPI:", self.sp_pdf_dpi)
        f2.addRow("OCR 缩放长边上限:", self.sp_ocr_max)
        f2.addRow("", self.chk_skip_ref)
        f2.addRow("Ollama 地址(本地):", self.ed_ollama_url)
        f2.addRow("Ollama 视觉模型:", self.cb_ollama_model)
        f2.addRow("Ollama 超时(秒):", self.sp_ollama_timeout)
        f2.addRow("", ol_btn_row)
        f2.addRow("视觉提示词:", self.ed_ollama_prompt)
        l.addWidget(g2, 1)

        # 第三栏：生产图纸与克兰工艺标注规则
        g3 = QGroupBox("生产图与克兰(John Crane)工艺规范")
        f3 = QFormLayout(g3)
        self.chk_crane_en = QCheckBox("开启克兰缩公差与抛光磨削余量")
        self.sp_crane_ratio = self._dspin(0.1, 1.0, 2, 0.05)
        self.sp_crane_fit_id = self._dspin(0.005, 0.2, 3, 0.005)
        self.sp_crane_grind = self._dspin(0.0, 0.2, 3, 0.01)
        self.sp_crane_chamfer = self._dspin(0.0, 1.0, 2, 0.05)
        self.ed_is107_mating = QLineEdit()
        self.ed_is107_seal = QLineEdit()
        self.chk_auto_redact = QCheckBox("识图默认遮盖客户Logo/版权栏")

        f3.addRow("", self.chk_crane_en)
        f3.addRow("常规对称公差缩比:", self.sp_crane_ratio)
        f3.addRow("配合内径缩严公差(±):", self.sp_crane_fit_id)
        f3.addRow("抛光面磨削余量(+):", self.sp_crane_grind)
        f3.addRow("克兰倒角减小值(C):", self.sp_crane_chamfer)
        f3.addRow("IS-107 配合环标准:", self.ed_is107_mating)
        f3.addRow("IS-107 动静环标准:", self.ed_is107_seal)
        f3.addRow("", self.chk_auto_redact)
        l.addWidget(g3, 1)

        self.sub_tabs.addTab(w, "5. 全磨单位/生产图规范与识别")

    def _dspin(self, mn: float, mx: float, dec: int, step: float) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(mn, mx)
        sp.setDecimals(dec)
        sp.setSingleStep(step)
        return sp

    def load_from_config(self) -> None:
        cfg = self._get_config()
        # 1. 材料
        self.mat_table.setRowCount(len(cfg.materials))
        for r, m in enumerate(cfg.materials):
            vals = [
                m.name, m.category, m.finished_density, m.pressed_density, m.price_per_kg,
                m.difficulty_factor, m.loss_rate, m.shrink_od, m.shrink_id, m.shrink_h,
                m.iso_shrink_od, m.iso_shrink_id, m.iso_shrink_h, m.slot_width_shrink,
                m.extra_od_id_allowance, 1 if m.force_isostatic else 0,
            ]
            for c, v in enumerate(vals):
                self.mat_table.setItem(r, c, QTableWidgetItem(str(v)))
        self.mat_table.resizeColumnsToContents()

        # 2. 费率
        p = cfg.pricing
        self.sp_tax.setValue(p.tax_rate)
        self.sp_profit.setValue(p.profit_rate)
        self.sp_mgmt.setValue(p.mgmt_rate)
        self.sp_mat_util.setValue(p.material_util_factor)
        self.sp_min_price.setValue(p.min_unit_price)
        self.ed_currency.setText(p.currency)
        self.sp_form_base.setValue(p.forming_base_fee)
        self.sp_form_kg.setValue(p.forming_per_kg_fee)
        self.sp_iso_c.setValue(p.isostatic_coeff)
        self.sp_hd_c.setValue(p.high_density_coeff)
        self.sp_sinter_kg.setValue(p.sintering_per_kg_fee)
        self.sp_turn_base.setValue(p.turning_base_fee)
        self.sp_turn_cm3.setValue(p.turning_per_cm3_fee)
        self.sp_step_fee.setValue(p.step_fee)
        self.sp_groove_fee.setValue(p.ring_groove_fee)
        self.sp_hole_fee.setValue(p.hole_fee)
        self.sp_slot_fee.setValue(p.slot_fee)
        self.sp_fslot_fee.setValue(p.fine_mill_slot_fee)
        self.sp_grind_base.setValue(p.grinding_base_fee)
        self.sp_grind_cm2.setValue(p.grinding_per_cm2_fee)
        self.sp_fg_coeff.setValue(p.full_grind_coeff)
        self.sp_dg_fee.setValue(p.double_face_grind_fee)
        self.sp_pol1_fee.setValue(p.polish_single_fee)
        self.sp_pol2_fee.setValue(p.polish_double_fee)
        self.sp_mark_fee.setValue(p.laser_mark_fee)
        self.sp_pack_fee.setValue(p.blister_pack_fee)
        self.sp_insp_fee.setValue(p.full_inspect_fee)

        # 3. 阶梯系数
        self._fill_tier_table(self.dim_tier_tbl[1], p.dim_tol_tiers)
        self._fill_tier_table(self.geom_tier_tbl[1], p.geom_tol_tiers)
        self._fill_tier_table(self.ra_tier_tbl[1], p.ra_tiers)
        self._fill_tier_table(self.qty_tier_tbl[1], p.qty_tiers)

        # 4. 余量表
        self.rb_tbl.setRowCount(len(cfg.rbsic_allowances))
        for r, row in enumerate(cfg.rbsic_allowances):
            for c, v in enumerate([row.d_min, row.d_max, row.od_id_allowance, row.h_le30_allowance, row.h_gt30_allowance]):
                self.rb_tbl.setItem(r, c, QTableWidgetItem(str(v)))
        self.rb_tbl.resizeColumnsToContents()

        self.ss_od_tbl.setRowCount(len(cfg.ssic_od_id_allowances))
        for r, row in enumerate(cfg.ssic_od_id_allowances):
            for c, v in enumerate([row.d_min, row.d_max, row.od_id_allowance]):
                self.ss_od_tbl.setItem(r, c, QTableWidgetItem(str(v)))
        self.ss_od_tbl.resizeColumnsToContents()

        self.ss_slot_tbl.setRowCount(len(cfg.ssic_slot_allowances))
        for r, row in enumerate(cfg.ssic_slot_allowances):
            for c, v in enumerate([row.d_min, row.d_max, row.slot_width, row.slot_dist_single, row.slot_depth]):
                self.ss_slot_tbl.setItem(r, c, QTableWidgetItem(str(v)))
        self.ss_slot_tbl.resizeColumnsToContents()

        # 5. 单位与识别
        self.ed_supplier.setText(cfg.supplier_name)
        self.ed_quote_prefix.setText(cfg.quote_prefix)
        self.ed_def_customer.setText(cfg.default_customer_name)
        self.ed_def_author.setText(cfg.default_author)
        self.ed_full_units.setPlainText(", ".join(cfg.full_grind_units))

        idx = self.cb_rec_mode.findData(cfg.recognition.mode)
        if idx >= 0:
            self.cb_rec_mode.setCurrentIndex(idx)
        self.sp_pdf_dpi.setValue(cfg.recognition.pdf_dpi)
        self.sp_ocr_max.setValue(cfg.recognition.ocr_max_side)
        self.chk_skip_ref.setChecked(cfg.recognition.skip_reference_images)
        self.ed_ollama_url.setText(cfg.recognition.ollama_url)
        self.cb_ollama_model.setCurrentText(cfg.recognition.ollama_model)
        self.sp_ollama_timeout.setValue(cfg.recognition.ollama_timeout)
        self.ed_ollama_prompt.setPlainText(cfg.recognition.ollama_prompt)

        pr = cfg.process_rules
        self.chk_crane_en.setChecked(pr.enable_crane_shrink_tol)
        self.sp_crane_ratio.setValue(pr.crane_sym_tol_ratio)
        self.sp_crane_fit_id.setValue(pr.crane_fit_id_tol)
        self.sp_crane_grind.setValue(pr.crane_polish_grind_extra)
        self.sp_crane_chamfer.setValue(pr.crane_chamfer_reduce)
        self.ed_is107_mating.setText(pr.is107_mating_ring_spec)
        self.ed_is107_seal.setText(pr.is107_seal_ring_spec)
        self.chk_auto_redact.setChecked(pr.auto_redact_crane_logo)

    def _fill_tier_table(self, tbl: QTableWidget, tiers: List[TierRule]) -> None:
        tbl.setRowCount(len(tiers))
        for r, t in enumerate(tiers):
            tbl.setItem(r, 0, QTableWidgetItem(t.label))
            tbl.setItem(r, 1, QTableWidgetItem(str(t.threshold)))
            tbl.setItem(r, 2, QTableWidgetItem(str(t.factor)))
            tbl.setItem(r, 3, QTableWidgetItem(str(t.extra_fee)))
        tbl.resizeColumnsToContents()

    def _read_tier_table(self, tbl: QTableWidget) -> List[TierRule]:
        res: List[TierRule] = []
        for r in range(tbl.rowCount()):
            lbl = tbl.item(r, 0).text().strip()
            th = float(tbl.item(r, 1).text())
            fac = float(tbl.item(r, 2).text())
            fee = float(tbl.item(r, 3).text())
            res.append(TierRule(label=lbl, threshold=th, factor=fac, extra_fee=fee))
        return res

    def write_to_config(self) -> AppConfig:
        cfg = self._get_config()
        mats: List[MaterialSpec] = []
        for r in range(self.mat_table.rowCount()):
            name = (self.mat_table.item(r, 0).text() or "").strip()
            if not name:
                continue
            mats.append(
                MaterialSpec(
                    name=name,
                    category=self.mat_table.item(r, 1).text().strip() or "陶瓷",
                    finished_density=float(self.mat_table.item(r, 2).text()),
                    pressed_density=float(self.mat_table.item(r, 3).text()),
                    price_per_kg=float(self.mat_table.item(r, 4).text()),
                    difficulty_factor=float(self.mat_table.item(r, 5).text()),
                    loss_rate=float(self.mat_table.item(r, 6).text()),
                    shrink_od=float(self.mat_table.item(r, 7).text()),
                    shrink_id=float(self.mat_table.item(r, 8).text()),
                    shrink_h=float(self.mat_table.item(r, 9).text()),
                    iso_shrink_od=float(self.mat_table.item(r, 10).text()),
                    iso_shrink_id=float(self.mat_table.item(r, 11).text()),
                    iso_shrink_h=float(self.mat_table.item(r, 12).text()),
                    slot_width_shrink=float(self.mat_table.item(r, 13).text()),
                    extra_od_id_allowance=float(self.mat_table.item(r, 14).text()),
                    force_isostatic=(self.mat_table.item(r, 15).text().strip() in ("1", "是", "True", "true")),
                )
            )
        if mats:
            cfg.materials = mats

        p = cfg.pricing
        p.tax_rate = self.sp_tax.value()
        p.profit_rate = self.sp_profit.value()
        p.mgmt_rate = self.sp_mgmt.value()
        p.material_util_factor = self.sp_mat_util.value()
        p.min_unit_price = self.sp_min_price.value()
        p.currency = self.ed_currency.text().strip() or "CNY"
        p.forming_base_fee = self.sp_form_base.value()
        p.forming_per_kg_fee = self.sp_form_kg.value()
        p.isostatic_coeff = self.sp_iso_c.value()
        p.high_density_coeff = self.sp_hd_c.value()
        p.sintering_per_kg_fee = self.sp_sinter_kg.value()
        p.turning_base_fee = self.sp_turn_base.value()
        p.turning_per_cm3_fee = self.sp_turn_cm3.value()
        p.step_fee = self.sp_step_fee.value()
        p.ring_groove_fee = self.sp_groove_fee.value()
        p.hole_fee = self.sp_hole_fee.value()
        p.slot_fee = self.sp_slot_fee.value()
        p.fine_mill_slot_fee = self.sp_fslot_fee.value()
        p.grinding_base_fee = self.sp_grind_base.value()
        p.grinding_per_cm2_fee = self.sp_grind_cm2.value()
        p.full_grind_coeff = self.sp_fg_coeff.value()
        p.double_face_grind_fee = self.sp_dg_fee.value()
        p.polish_single_fee = self.sp_pol1_fee.value()
        p.polish_double_fee = self.sp_pol2_fee.value()
        p.laser_mark_fee = self.sp_mark_fee.value()
        p.blister_pack_fee = self.sp_pack_fee.value()
        p.full_inspect_fee = self.sp_insp_fee.value()

        p.dim_tol_tiers = self._read_tier_table(self.dim_tier_tbl[1])
        p.geom_tol_tiers = self._read_tier_table(self.geom_tier_tbl[1])
        p.ra_tiers = self._read_tier_table(self.ra_tier_tbl[1])
        p.qty_tiers = self._read_tier_table(self.qty_tier_tbl[1])

        rb_rows: List[RbsicAllowanceRow] = []
        for r in range(self.rb_tbl.rowCount()):
            rb_rows.append(RbsicAllowanceRow(
                d_min=float(self.rb_tbl.item(r, 0).text()),
                d_max=float(self.rb_tbl.item(r, 1).text()),
                od_id_allowance=float(self.rb_tbl.item(r, 2).text()),
                h_le30_allowance=float(self.rb_tbl.item(r, 3).text()),
                h_gt30_allowance=float(self.rb_tbl.item(r, 4).text()),
            ))
        if rb_rows:
            cfg.rbsic_allowances = rb_rows

        ss_rows: List[SsicOdIdAllowanceRow] = []
        for r in range(self.ss_od_tbl.rowCount()):
            ss_rows.append(SsicOdIdAllowanceRow(
                d_min=float(self.ss_od_tbl.item(r, 0).text()),
                d_max=float(self.ss_od_tbl.item(r, 1).text()),
                od_id_allowance=float(self.ss_od_tbl.item(r, 2).text()),
            ))
        if ss_rows:
            cfg.ssic_od_id_allowances = ss_rows

        slot_rows: List[SsicSlotAllowanceRow] = []
        for r in range(self.ss_slot_tbl.rowCount()):
            slot_rows.append(SsicSlotAllowanceRow(
                d_min=float(self.ss_slot_tbl.item(r, 0).text()),
                d_max=float(self.ss_slot_tbl.item(r, 1).text()),
                slot_width=float(self.ss_slot_tbl.item(r, 2).text()),
                slot_dist_single=float(self.ss_slot_tbl.item(r, 3).text()),
                slot_depth=float(self.ss_slot_tbl.item(r, 4).text()),
            ))
        if slot_rows:
            cfg.ssic_slot_allowances = slot_rows

        cfg.supplier_name = self.ed_supplier.text().strip() or cfg.supplier_name
        cfg.quote_prefix = self.ed_quote_prefix.text().strip() or "DX-QT-"
        cfg.default_customer_name = self.ed_def_customer.text().strip() or "客户待填"
        cfg.default_author = self.ed_def_author.text().strip() or "工艺报价员"
        units = [u.strip() for u in self.ed_full_units.toPlainText().replace("，", ",").split(",") if u.strip()]
        cfg.full_grind_units = units

        cfg.recognition.mode = self.cb_rec_mode.currentData() or "offline_ocr"
        cfg.recognition.pdf_dpi = self.sp_pdf_dpi.value()
        cfg.recognition.ocr_max_side = self.sp_ocr_max.value()
        cfg.recognition.skip_reference_images = self.chk_skip_ref.isChecked()
        cfg.recognition.ollama_url = self.ed_ollama_url.text().strip() or "http://127.0.0.1:11434"
        cfg.recognition.ollama_model = self.cb_ollama_model.currentText().strip() or "qwen2.5vl:7b"
        cfg.recognition.ollama_timeout = self.sp_ollama_timeout.value()
        cfg.recognition.ollama_prompt = self.ed_ollama_prompt.toPlainText().strip()

        pr = cfg.process_rules
        pr.enable_crane_shrink_tol = self.chk_crane_en.isChecked()
        pr.crane_sym_tol_ratio = self.sp_crane_ratio.value()
        pr.crane_fit_id_tol = self.sp_crane_fit_id.value()
        pr.crane_polish_grind_extra = self.sp_crane_grind.value()
        pr.crane_chamfer_reduce = self.sp_crane_chamfer.value()
        pr.is107_mating_ring_spec = self.ed_is107_mating.text().strip() or "0.076 / 3条光带"
        pr.is107_seal_ring_spec = self.ed_is107_seal.text().strip() or "0.076 / 2条光带"
        pr.auto_redact_crane_logo = self.chk_auto_redact.isChecked()
        return cfg

    def _add_material_row(self) -> None:
        r = self.mat_table.rowCount()
        self.mat_table.insertRow(r)
        defaults = ["新自定义材料", "陶瓷", "3.10", "1.95", "300", "1.1", "0.08", "1.20", "1.195", "1.22", "1.188", "1.181", "1.20", "1.20", "0.0", "0"]
        for c, v in enumerate(defaults):
            self.mat_table.setItem(r, c, QTableWidgetItem(v))

    def _del_material_row(self) -> None:
        r = self.mat_table.currentRow()
        if r >= 0 and self.mat_table.rowCount() > 1:
            self.mat_table.removeRow(r)

    def _test_ollama(self) -> None:
        url = self.ed_ollama_url.text().strip() or "http://127.0.0.1:11434"
        try:
            models = list_ollama_models(url)
            cur = self.cb_ollama_model.currentText()
            self.cb_ollama_model.clear()
            self.cb_ollama_model.addItems(models)
            if cur in models:
                self.cb_ollama_model.setCurrentText(cur)
            QMessageBox.information(self, "连接成功", f"已连接本地 Ollama 服务！\n检测到 {len(models)} 个本地模型。")
        except Exception as exc:
            QMessageBox.warning(
                self,
                "未检测到本地 Ollama",
                f"无法连接 {url}：\n{exc}\n\n提示：系统默认「离线 RapidOCR + 规则引擎」无需安装 Ollama 即可独立运行。",
            )

    def _on_apply_clicked(self) -> None:
        try:
            self.write_to_config()
            self.config_applied.emit()
            QMessageBox.information(self, "已生效", "新参数与系数已应用，全部图纸工艺尺寸与报价已重新计算！")
        except ValueError as exc:
            QMessageBox.warning(self, "格式错误", f"部分表格数值格式不正确，请检查：\n{exc}")

    def _on_save_default_clicked(self) -> None:
        try:
            cfg = self.write_to_config()
            path = save_app_config(cfg)
            self.config_applied.emit()
            QMessageBox.information(self, "已保存", f"当前参数已持久化保存至：\n{path}")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", f"保存失败：\n{exc}")

    def _on_export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出配置方案", "报价参数方案.json", "JSON (*.json)")
        if not path:
            return
        cfg = self.write_to_config()
        Path(path).write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(self, "导出成功", f"配置方案已导出至：\n{path}")

    def _on_import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入配置方案", "", "JSON (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            cfg = AppConfig.from_dict(data)
            self._set_config(cfg)
            self.load_from_config()
            self.config_applied.emit()
            QMessageBox.information(self, "导入成功", "配置方案已导入并应用！")
        except Exception as exc:
            QMessageBox.critical(self, "导入失败", f"配置文件读取失败：\n{exc}")

    def _on_reset_defaults(self) -> None:
        ret = QMessageBox.question(self, "确认重置", "确定恢复为出厂企业标准（DX101A/RBSiC/SSiC 余量、收缩比与默认费率）？")
        if ret != QMessageBox.StandardButton.Yes:
            return
        cfg = create_default_config()
        self._set_config(cfg)
        save_app_config(cfg)
        self.load_from_config()
        self.config_applied.emit()
