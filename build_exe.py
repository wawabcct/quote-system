"""将报价系统打包为可发送给其他 Windows PC 直接双击运行的便携版目录与 ZIP 包。"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_NAME = "智能机加工报价系统"
DIST_DIR = ROOT / "dist" / DIST_NAME
ZIP_PATH = ROOT / "dist" / f"{DIST_NAME}_Windows便携版.zip"

README_TEXT = """========================================================================
智能图纸标注与机加工报价系统 (Windows 绿色便携版)
========================================================================

一、直接运行（无需安装 Python 或浏览器）
1. 将整个压缩包解压到任意英文或中文路径文件夹（建议不要直接放在只读的 C:\\Program Files 下）。
2. 双击运行「智能机加工报价系统.exe」即可使用。

二、7 步全流程使用向导（含全环节人工审核与画布交互）
① 图纸上传：支持单选、多选或拖放 JPG / PNG / PDF / TIF 图纸（已取消强制文件夹上传）。
② 图纸识别：纯本地离线 OCR + 图形解析提取尺寸、公差、粗糙度、形位公差、基准与附带技术要求，
   自动/一键删除客户信息（脱敏白框）；可在画布缩放/拖动/加注释，并填写审核人/日期/备注后导出结构化识别结果表。
③ 气泡标注：提供「原图纸 vs 气泡图」并排对比审核界面，支持同步缩放/拖动、拖拽气泡、加注释与导出气泡图/检验报告。
④ 工艺计算：按 DX101A / RBSiC / SSiC 车铣规则试算工艺尺寸，支持查看气泡图与自定义材质/尺寸/标准库并签核。
⑤ 加工图纸确认：将确认后的气泡与工艺数据/红框印章/附带要求标注到原图生成加工图纸，支持画布编辑与导出 JPG/PDF。
⑥ 智能报价：支持自定义数量、材料、密度、单价、成型烧结、精密车铣、磨削精研、报价系数、交期与有效期，
   实时绘制成本构成饼图；审核确认后可导出 4-Sheet 全公式 Excel 报价表并保存到历史报价记录。
⑦ 下单：引用任意历史报价记录，在一页中总览全部图纸、数据与全流程审核追溯，导出《演示生产订单》Excel 与 PDF。

三、可选本机 Ollama 视觉大模型增强
- 默认「离线 RapidOCR + 规则引擎」无需任何额外安装。
- 若本机已安装 Ollama 并拉取了视觉模型（如 qwen2.5vl:7b），可在工具栏或设置页切换为
  「OCR + 本机 Ollama 混合」模式，并在参数页测试连接与刷新模型列表。
"""


def build() -> None:
    import rapidocr_onnxruntime

    rapid_dir = Path(rapidocr_onnxruntime.__file__).resolve().parent
    rapid_models = rapid_dir / "models"
    rapid_cfg = rapid_dir / "config.yaml"

    # 在独立暂存目录编译与自检，全程不预先删除或清空现有的 dist\智能机加工报价系统
    staging_root = ROOT / "_dist_staging"
    work_root = ROOT / "_pyi_work"
    shutil.rmtree(staging_root, ignore_errors=True)
    shutil.rmtree(work_root, ignore_errors=True)
    staged_dir = staging_root / DIST_NAME

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--distpath",
        str(staging_root),
        "--workpath",
        str(work_root),
        "--name",
        DIST_NAME,
        "--collect-all",
        "rapidocr_onnxruntime",
        "--collect-data",
        "pymupdf",
        "--hidden-import",
        "onnxruntime",
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--add-data",
        f"{rapid_cfg};rapidocr_onnxruntime",
    ]
    if rapid_models.exists():
        cmd.extend(["--add-data", f"{rapid_models};rapidocr_onnxruntime/models"])

    cmd.append(str(ROOT / "main.py"))

    print("Running PyInstaller into staging:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    # 拷贝/生成默认配置与使用说明到暂存便携目录
    cfg_dir = staged_dir / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    if (ROOT / "config" / "default_config.json").exists():
        shutil.copy2(ROOT / "config" / "default_config.json", cfg_dir / "default_config.json")
    (staged_dir / "使用说明.txt").write_text(README_TEXT, encoding="utf-8")

    # 运行暂存 exe 的 --self-test 与真实图纸 --self-test-file 验证（先通过再切换进 dist）
    staged_exe = staged_dir / f"{DIST_NAME}.exe"
    assert staged_exe.exists(), f"未找到暂存打包产物: {staged_exe}"
    print("Running staged EXE self-test:", staged_exe)
    subprocess.run([str(staged_exe), "--self-test"], cwd=str(staged_dir), check=True)

    sample_0900 = Path(r"D:\MLLM - Test\Materials\DX101A车铣计算\DX101A车铣计算图纸\0900-635-088\0900-635-088 260906.tif")
    if sample_0900.exists():
        print("Running staged EXE real drawing self-test:", sample_0900)
        subprocess.run([str(staged_exe), "--self-test-file", str(sample_0900)], cwd=str(staged_dir), check=True)

    # 保留既有用户 config（如 user_config.json / quote_records.json），并执行带回滚保护的目录切换
    (ROOT / "dist").mkdir(parents=True, exist_ok=True)
    backup_dir = ROOT / "dist" / "_prev_backup"
    shutil.rmtree(backup_dir, ignore_errors=True)
    old_user_cfg_dir = DIST_DIR / "config"
    if old_user_cfg_dir.exists():
        for fname in ("user_config.json", "quote_records.json"):
            src_f = old_user_cfg_dir / fname
            if src_f.exists():
                shutil.copy2(src_f, cfg_dir / fname)

    if DIST_DIR.exists():
        try:
            DIST_DIR.rename(backup_dir)
        except OSError as exc:
            raise RuntimeError(
                f"无法替换 {DIST_DIR}（可能正在运行 {DIST_NAME}.exe），已保留原目录。请关闭程序后重试。\n{exc}"
            ) from exc

    try:
        shutil.move(str(staged_dir), str(DIST_DIR))
    except Exception:
        if backup_dir.exists() and not DIST_DIR.exists():
            backup_dir.rename(DIST_DIR)
        raise
    else:
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)

    exe_path = DIST_DIR / f"{DIST_NAME}.exe"

    # 压缩为 Windows 便携版 ZIP
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in DIST_DIR.rglob("*"):
            if file_path.is_file():
                arcname = Path(DIST_NAME) / file_path.relative_to(DIST_DIR)
                zf.write(file_path, arcname)

    # 清理临时编译/暂存目录
    for tmp_d in (staging_root, work_root, ROOT / "build"):
        if tmp_d.exists():
            shutil.rmtree(tmp_d, ignore_errors=True)

    # 在 QuoteSystem 根目录生成干净 CRLF 的 GBK 一键启动 bat，缺失时给友好提示
    bat_path = ROOT / "双击启动报价系统.bat"
    bat_lines = [
        "@echo off",
        'if not exist "%~dp0dist\\智能机加工报价系统\\智能机加工报价系统.exe" (',
        '  echo [错误] 未找到 "%~dp0dist\\智能机加工报价系统\\智能机加工报价系统.exe"',
        "  pause",
        "  exit /b 1",
        ")",
        'start "" "%~dp0dist\\智能机加工报价系统\\智能机加工报价系统.exe"',
    ]
    bat_path.write_bytes(("\r\n".join(bat_lines) + "\r\n").encode("gbk"))

    print(f"BUILD SUCCESS:\n  EXE: {exe_path}\n  BAT: {bat_path}\n  ZIP: {ZIP_PATH} ({ZIP_PATH.stat().st_size / (1024*1024):.1f} MB)")


if __name__ == "__main__":
    build()
