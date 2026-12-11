"""现代浅色工业风 Qt QSS 样式表。"""

APP_QSS = """
QMainWindow, QWidget {
    background-color: #F4F6F9;
    color: #1E293B;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "SimHei", sans-serif;
    font-size: 13px;
}

QToolBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #CBD5E1;
    spacing: 8px;
    padding: 6px 10px;
}

QTabWidget::pane {
    border: 1px solid #CBD5E1;
    background-color: #FFFFFF;
    border-radius: 6px;
}

QTabBar::tab {
    background-color: #E2E8F0;
    color: #334155;
    padding: 9px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}

QTabBar::tab:hover:!selected {
    background-color: #CBD5E1;
}

QPushButton {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border: none;
    border-radius: 5px;
    padding: 6px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #1E40AF;
}

QPushButton:pressed {
    background-color: #1E3A8A;
}

QPushButton:disabled {
    background-color: #94A3B8;
}

QPushButton[secondary="true"] {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
}

QPushButton[secondary="true"]:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}

QPushButton[danger="true"] {
    background-color: #DC2626;
    color: #FFFFFF;
}

QPushButton[danger="true"]:hover {
    background-color: #B91C1C;
}

QPushButton[success="true"] {
    background-color: #059669;
    color: #FFFFFF;
}

QPushButton[success="true"]:hover {
    background-color: #047857;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    padding: 4px 8px;
    selection-background-color: #DBEAFE;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {
    border-color: #2563EB;
}

QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    gridline-color: #E2E8F0;
    border: 1px solid #CBD5E1;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
}

QHeaderView::section {
    background-color: #1E293B;
    color: #FFFFFF;
    padding: 6px 8px;
    border: none;
    border-right: 1px solid #334155;
    font-weight: 600;
}

QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 14px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #1E3A8A;
}

QFrame[kpiCard="true"] {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-left: 4px solid #1D4ED8;
    border-radius: 6px;
    padding: 10px;
}

QStatusBar {
    background-color: #FFFFFF;
    border-top: 1px solid #CBD5E1;
    color: #334155;
}
"""
