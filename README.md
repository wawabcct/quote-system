# 图纸识别 · 自动报价系统

面向碳化硅密封环类零件（RBSiC / SSiC）的本地报价工具：
**图纸 OCR → 尺寸与精度提取 → 体积/重量/材料成本 → 精度系数 → Excel 报价单**。

全程离线运行，图纸不出本机。

---

## 0. 仓库与版本管理

- GitHub 仓库（**私有**）：<https://github.com/wawabcct/quote-system>
- 主分支：`main`；提交信息用中文简述本次改动。
- 纳入版本管理：源码、`config/`、`tests/`、启动脚本、`data/overrides.json`（人工修正记录，随仓库同步）。
- 忽略（不入库）：`.venv/`、`data/cache/`、`data/output/`、`data/logs/`、`build/`、`dist/`、`installer/output/`。
- 克隆恢复：

```powershell
git clone https://github.com/wawabcct/quote-system.git
cd quote-system
setup.bat          # 建虚拟环境并安装依赖
```

日常提交：

```powershell
git add -A
git commit -m "说明本次改动"
git push
```

> 说明：`data/overrides.json` 记录人工修正过的外径/内径/高/材质，已纳入版本管理，
> 换机克隆后仍然生效；`data/cache/` 与 `data/output/` 为可再生成的中间产物，不提交。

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
  ├─ 报价：P = MAX(体积 × 密度 ÷ 1000 × 单价 × 精度系数 + 固定附加费, 最低单价)
  └─ Excel：报价单（输入列 + 公式列） / 尺寸明细 / 异常复核 / 参数说明
```

### 报价公式

| 项目 | 公式 | 单位 |
|---|---|---|
| 体积 | `π/4 × (OD² − ID²) × H` | cm³ |
| 重量 | `V × 密度` | g |
| 材料成本 | `重量 ÷ 1000 × 单价` | 元 |
| 报价 | `MAX(材料成本 × 精度系数 + 固定附加费, 最低单价)` | 元/件 |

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

除了直接改 YAML，也可以在软件 **「参数设置」标签页** 里修改材料、密度、单价、精度系数、
固定附加费、最低单价，点「保存参数并重算」后立即生效，并写回当前运行目录的 `config/`。

---

## 4. 界面说明

- **识别设置**：可直接输入图纸目录，也可点输入框旁的 `📁` 按钮选择文件夹；勾选「使用识别缓存」后重复识别很快。
- **报价单**：可直接修改 `材质`、`外径`、`内径`、`高`、`体积覆盖`、`报价系数`，表格即时重算；
  未识别材质的行显示「未识别」、单价按 0 计，在「材质」列下拉选择后立即恢复计价；
  点「保存修改并导出 Excel」生成正式报价单。
- **尺寸明细**：左侧图纸预览，右侧逐项尺寸（原文/类型/公差/IT/置信度）。
- **异常复核**：列出未识别到规格、材质或状态异常的图纸。
- **参数设置**：编辑材料参数（密度/单价，可增删材质）、精度系数表、固定附加费、最低单价、
  默认等级等；保存后按新参数重算已识别图纸。

> 右上角的 `Deploy` 是 Streamlit 自带的云端部署按钮，与本地报价无关，已隐藏，避免误点上传代码。

图纸标题栏没有「规格」字段时（部分英文模板 `DRAWING No.` 图纸），系统会按图上的大尺寸
自动估算 外径 / 内径 / 高，并在「估算」列标「是」、状态置为「待确认」。
**这类图纸必须人工核对三个尺寸后导出。**

人工修改会按文件名写入 `data/overrides.json`，下次识别自动套用，不用重复录入。
该文件已纳入版本管理；如需重新自动识别，删除对应条目或整个文件即可。

置信度低于 0.80 的尺寸项在 Excel 中会标黄，建议人工核对。

**材质识别**：优先识别图纸标题栏文字（含 `materials.yaml` 的 `aliases`）；标题栏没有时，
依次按「文件名 → 所在文件夹」推断，并在备注中标注来源、提示「请核对」。
仍无法识别时显示「未识别」、单价按 0 计，需在报价单中人工选择材质后报价，不会再自动套用默认材质。

**Excel 报价单公式**：导出的「报价单」不是写死的数字，浅黄色底纹列是输入参数
（材质/外径/内径/高/体积覆盖/报价系数），其余列是公式；E 列为材质下拉，
密度/材料单价按材质从「参数说明」材料表查表带出：

| 列 | 公式 |
|---|---|
| 体积 K | `=IF(AND(G>0,I>0),IF(J<>"",J,ROUND(PI()/4*(G^2-N(H)^2)*I/1000,3)),"")` |
| 密度 L | `=IF(E="未识别","",IFERROR(VLOOKUP(E,材料表,3,FALSE),""))` |
| 重量 M | `=IF(OR(K="",L=""),"",ROUND(K*L,2))` |
| 材料单价 N | `=IF(E="未识别","",IFERROR(VLOOKUP(E,材料表,4,FALSE),""))` |
| 材料成本 O | `=IF(OR(M="",N=""),"",ROUND(M/1000*N,2))` |
| 单价 S | `=IF(OR(E="",E="未识别",O=""),0,ROUND(MAX(O*R+$B$3,$D$3),2))` |

顶部 `B3` 为固定附加费、`D3` 为最低单价；合计行用 `SUM`。改任意输入格或切换 E 列材质，
Excel/WPS 会自动重算；材质选「未识别」时单价为 0。

---

## 5. 目录结构

```
quote-system/
├─ app.py                 Streamlit 界面
├─ cli.py                 批量命令行
├─ launcher.py            桌面启动器（选端口 + 自动开浏览器，打包入口）
├─ build_win.ps1          PyInstaller 打包脚本
├─ installer/             Inno Setup 安装包脚本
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
│   ├─ pipeline.py        单图流水线 + 缓存（命中缓存也会按当前参数重算）
│   ├─ folder_picker.py   文件夹选择（tkinter，失败退回 PowerShell）
│   └─ exporter.py        Excel 输出（报价单为公式）
├─ .streamlit/config.toml 隐藏 Deploy / 菜单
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

覆盖：公差解析、工艺尺寸识别、噪声过滤、圆环体积、IT 定级、系数查表、Excel 公式导出。

---

## 8. 打包与分发（免安装版 / 安装包）

面向**没有 Python 的 Windows 电脑**，提供两种交付：

| 形式 | 入口 | 说明 |
|---|---|---|
| 绿色免安装版 | `dist\QuoteSystem\QuoteSystem.exe`（打包为 `dist\QuoteSystem_portable.zip`） | 解压即用，数据写在 exe 同目录 `data/` |
| 安装包 | `installer\output\报价系统安装包.exe` | 装到当前用户，桌面/开始菜单快捷方式，数据写在 `%LOCALAPPDATA%\QuoteSystem\data` |

**打包步骤**

```powershell
setup.bat                                   # 首次准备开发环境
.\.venv\Scripts\python.exe -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File .\build_win.ps1
```

- `build_win.ps1` 用 PyInstaller `--onedir` 收集 Streamlit、RapidOCR（含 ONNX 模型）、
  onnxruntime（含 DirectML）等依赖，产物在 `dist\QuoteSystem\`。
- 再安装 [Inno Setup](https://jrsoftware.org/isdl.php)，编译 `installer\quote.iss` 生成安装包。

**一键同步（推荐）**

每次版本更新，一条命令完成「构建 → 更新本地可运行目录 → 提交推送 GitHub → 打版本标签 → 上传 Release」：

```powershell
powershell -ExecutionPolicy Bypass -File .\sync_release.ps1 -Version v1.0.1
```

- 本地可运行目录：`D:\MLLM - FDE练手项目\报价系统\QuoteSystem.exe`（绿色版，双击即用；更新时保留用户 `config/` 与 `data/`）。
- 产物同时上传到 GitHub Releases：`QuoteSystem_portable.zip`（绿色版）+ `QuoteSystem_Setup.exe`（安装包）。
- 仅重发已有产物、不重新构建时加 `-SkipBuild`。

**运行数据位置**

- `config/`（密度、单价、精度系数）：绿色版在 exe 旁 `config/`；安装版在 `%LOCALAPPDATA%\QuoteSystem\config\`。
- `data/`（缓存、报价单、`overrides.json`）：同上对应目录，均在用户可写位置，无需管理员权限。
- 界面左侧「打开报价单文件夹」可直接定位导出的 Excel。
- OCR 推理：**DirectML 优先，失败自动降级 CPU**，无独显机器也能运行。

**注意**：打包产物（`build/`、`dist/`、`installer/output/`）和 `*.zip` 已在 `.gitignore` 中排除，不提交到仓库。
