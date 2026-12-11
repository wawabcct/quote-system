# 智能图纸标注与机加工报价系统 (v2.0)

面向碳化硅陶瓷密封环等精密机加工零件（DX101A / RBSiC / SSiC 等）的全离线 Windows 桌面端系统，基于 **PySide6 + RapidOCR + PyMuPDF + openpyxl** 构建，涵盖图纸识别、气泡标注、工艺计算、加工图纸绘制、公式报价单生成与演示下单全流程。

---

## 一、7 步核心流程概览

1. **① 图纸上传**：支持单选、多选或拖放 JPG / PNG / PDF / TIF 图纸（取消强制文件夹上传）。
2. **② 图纸识别**：纯本地离线 OCR + 图形与附带技术要求解析，自动提取尺寸、公差、粗糙度、形位公差与基准；保留原图与客户信息，识别标签置于空白/外围区域确保零遮挡，支持画布缩放/拖动/加注释、人工审核签核及导出 2-Sheet 识别结果表。
3. **③ 气泡标注**：提供「原图 vs 气泡图」并排对比界面，按空白区避让算法布置气泡避免遮挡原图内容，支持同步缩放/拖动、拖拽调位、加注释与导出气泡图及全尺寸检验报告。
4. **④ 工艺计算**：内置 DX101A / RBSiC / SSiC 与 John Crane 规则引擎，支持材质、成品尺寸与工艺参数自定义、对照气泡图复核与人工审核。
5. **⑤ 加工图纸确认**：融合原图、识别特征与气泡内容，自动去重并重新绘制 A4 中文生产加工图纸，支持人工审核与导出 JPG/PDF。
6. **⑥ 智能报价**：支持自定义数量、材料、密度、材料单价、成型烧结、精密车铣、磨削精研、报价系数、交期与有效期，实时生成成本构成饼图；确认后导出 4-Sheet 全公式 Excel 报价表并保存到历史记录。
7. **⑦ 下单**：引用历史报价记录，在一页中总览对应全部图纸、参数与全流程审核追溯信息，人工确认后导出《演示生产订单》Excel 与 PDF。

> 可选增强：支持本机 Ollama 视觉大模型（如 `qwen2.5vl:7b`）与离线 RapidOCR 混合识别。

---

## 二、目录结构

```text
QuoteSystem/
├── main.py                      # 桌面端入口（支持 --self-test / --self-test-file）
├── build_exe.py                 # PyInstaller 安全暂存打包与便携版 ZIP 生成脚本
├── requirements.txt             # Python 依赖清单
├── 双击启动报价系统.bat          # 打包后一键启动脚本
├── config/
│   └── default_config.json      # 默认材质、工艺规则与报价参数配置
├── app/                         # 核心识别、工艺、绘图、报价引擎与 PySide6 UI
└── tests/
    └── verify_all.py            # 自动化回归验证脚本
```

---

## 三、开发、测试与打包

```powershell
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动桌面程序
python main.py

# 3. 运行自动化验证
python tests/verify_all.py

# 4. 打包为 Windows 绿色便携版（输出至 dist/，不纳入 Git）
python build_exe.py
```

---

## 四、仓库与版本管理说明

- GitHub 仓库（私有）：<https://github.com/wawabcct/quote-system>
- `main` 分支仅跟踪源码、默认配置、测试脚本与文档；大体积构建产物（`dist/`、`build/`、`*.zip`、`*.exe`、`*.spec`）及本地运行数据（`output/`、`config/user_config.json`、`config/quote_records.json`）已通过 `.gitignore` 排除。
- 早期版本 `v1.0.0`–`v1.1.4` 的完整 Git 历史与标签已保留在仓库中。
