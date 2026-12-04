# 图纸识别 · 自动报价系统

面向碳化硅密封环类零件（RBSiC / SSiC）的本地报价工具：
**图纸 OCR → 尺寸与精度提取 → 体积/重量/材料成本 → 精度系数 → Excel 报价单**。

全程离线运行，图纸不出本机。

---

## 1. 快速开始

```bat
:: 首次安装（约 5-10 分钟）
setup.bat

:: 打开界面
启动.bat          → http://localhost:8501

:: 或命令行批量
命令行报价.bat "D:\MLLM - FDE练手项目\DX101A"
```

命令行也可以直接调用：

```powershell
.\.venv\Scripts\python.exe cli.py --folder "D:\MLLM - FDE练手项目\DX101A"
.\.venv\Scripts\python.exe cli.py --file "D:\...\H-4375-200 DX101A.JPG" --no-cache
```

输出：`data/output/报价单_*.xlsx`

---

## 2. 功能与流程

```
图纸 (JPG/PNG/PDF)
  │
  ├─ 切片 + 0°/90°/270° 多角度 OCR（RapidOCR / ONNX）
  ├─ 标题栏：图号、品号、型号、材质、规格(外径*内径*高)、单位
  ├─ 尺寸解析：φ/±/+a/b/0/-a、R、C、角度、螺纹、形位公差、基准
  ├─ 工艺尺寸过滤：(车 …)/(磨 …) 不计入成品尺寸与精度
  ├─ 红色气泡编号过滤（避免把序号当尺寸）
  ├─ 精度定级：按最严公差带 → ISO 286 近似 IT 等级
  ├─ 体积：V = π/4 × (外径² − 内径²) × 高
  ├─ 报价：P = 体积 × 密度 ÷ 1000 × 单价 × 精度系数
  └─ Excel：报价单 / 尺寸明细 / 异常复核 / 参数说明
```

### 报价公式

| 项目 | 公式 | 单位 |
|---|---|---|
| 体积 | `π/4 × (OD² − ID²) × H` | cm³ |
| 重量 | `V × 密度` | g |
| 材料成本 | `重量 ÷ 1000 × 单价` | 元 |
| 报价 | `材料成本 × 精度系数 + 固定附加费` | 元/件 |

- 单价单位：**元/kg**
- 精度系数：**已包含磨削/加工费**
- 精度等级：按最严尺寸公差带估算（IT5~IT13），查 `config/pricing.yaml`

---

## 3. 参数配置（正式使用前必须替换）

`config/materials.yaml`

```yaml
materials:
  RBSIC:
    density_g_cm3: 3.05      # 占位值
    price_per_kg: 30.0       # 占位值
```

`config/pricing.yaml`

```yaml
precision_coeff:
  - { grade: 7,  coeff: 1.50 }   # 占位值
  - { grade: 9,  coeff: 1.20 }
  - { grade: 11, coeff: 1.00 }
```

> ⚠️ 当前系数为占位值，算出的单价只反映"材料成本倍数"。
> 请把磨削、车铣、检测、管理费折算进系数，或设置 `fixed_fee_per_piece`。

`config/dx101a.yaml` 可调 OCR 切片、角度、工艺尺寸关键字等。

---

## 4. 界面说明

- **报价单**：可直接修改 `材质`、`外径`、`内径`、`高`、`体积覆盖`、`报价系数`，表格即时重算；
  点「保存修改并导出 Excel」生成正式报价单。
- **尺寸明细**：左侧图纸预览，右侧逐项尺寸（原文/类型/公差/IT/置信度）。
- **异常复核**：列出未识别到规格、材质或状态异常的图纸。

图纸标题栏没有「规格」字段时（部分英文模板 `DRAWING No.` 图纸），系统会按图上的大尺寸
自动估算 外径 / 内径 / 高，并在「估算」列标「是」、状态置为「待确认」。
**这类图纸必须人工核对三个尺寸后导出。**

人工修改会按文件名写入 `data/overrides.json`，下次识别自动套用，不用重复录入。
如需重新自动识别，删除该文件即可。

置信度低于 0.80 的尺寸项在 Excel 中会标黄，建议人工核对。

---

## 5. 目录结构

```
quote-system/
├─ app.py                 Streamlit 界面
├─ cli.py                 批量命令行
├─ setup.bat / 启动.bat / 命令行报价.bat
├─ config/
│   ├─ materials.yaml     密度、单价
│   ├─ pricing.yaml       精度系数
│   └─ dx101a.yaml        OCR 与字段规则
├─ src/
│   ├─ ingest.py          载入、切片
│   ├─ ocr.py             RapidOCR + 多角度 + 去重
│   ├─ bubbles.py         红色气泡编号过滤
│   ├─ titleblock.py      标题栏字段
│   ├─ parser.py          尺寸/公差/GD&T 解析
│   ├─ spec_estimate.py   无规格时按尺寸估算外径/内径/高
│   ├─ overrides.py       人工修正持久化（data/overrides.json）
│   ├─ precision.py       IT 等级
│   ├─ geometry.py        体积/重量
│   ├─ pricing.py         成本与系数
│   ├─ pipeline.py        单图流水线 + 缓存
│   └─ exporter.py        Excel 输出
├─ data/cache/            识别缓存（JSON）
├─ data/overrides.json    人工修正记录（自动生成）
├─ data/output/           报价单
└─ tests/                 回归测试
```

---

## 6. 已知限制

| 情况 | 处理方式 |
|---|---|
| 带台阶/内外环槽的零件 | 圆环公式会略偏大，在界面「体积覆盖」手工修正 |
| 手写/扫描质量差的图纸 | 置信度偏低，需人工复核 |
| 形位公差符号丢失 | 通过「数值 + 基准字母」邻近关系还原，符号记为 `?` |
| 标题栏缺失规格 | 状态变「待补参数」，需手工填外径/内径/高 |
| 图纸编号超长被切断 | 已用宽切片 + 标题栏最长编号兜底 |

**建议流程**：批量识别 → 看「异常复核」→ 抽查「尺寸明细」→ 修正体积/系数 → 导出。

---

## 7. 测试

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

覆盖：公差解析、工艺尺寸识别、噪声过滤、圆环体积、IT 定级、系数查表。
