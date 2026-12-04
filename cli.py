"""命令行批量识别与报价。

用法：
  python cli.py --folder "D:\\MLLM - FDE练手项目\\DX101A"
  python cli.py --folder ... --no-cache --out data/output/报价单.xlsx
  python cli.py --file "D:\\...\\H-4375-200 DX101A.JPG"
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from src.config import OUTPUT_DIR, load_all, ensure_dirs
from src.exporter import export_quote
from src.pipeline import process_drawing, process_folder


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", help="图纸目录")
    ap.add_argument("--file", help="单张图纸")
    ap.add_argument("--out", default=str(OUTPUT_DIR / "报价单.xlsx"))
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    ensure_dirs()
    cfg = load_all()

    if args.file:
        results = [process_drawing(args.file, cfg, use_cache=not args.no_cache)]
    elif args.folder:
        t0 = time.time()

        def progress(i, n, name):
            print(f"[{i}/{n}] {name}", flush=True)

        results = process_folder(args.folder, cfg, use_cache=not args.no_cache, on_progress=progress)
        print(f"识别耗时 {time.time() - t0:.1f}s")
    else:
        ap.error("需要 --folder 或 --file")

    print("-" * 110)
    print(f"{'图号':<18}{'型号':<20}{'材质':<8}{'规格':<24}{'体积cm³':>9}{'重量g':>9}{'公差':>7}{'系数':>6}{'单价':>9}  状态")
    print("-" * 110)
    for r in results:
        spec = f"{r.od:g}*{r.id:g}*{r.height:g}" if r.od and r.id and r.height else "-"
        if r.spec_estimated:
            spec += " (估算)"
        print(
            f"{(r.drawing_no or '-'):<18}{(r.model or '-'):<20}{(r.material_key or r.material or '-'):<8}{spec:<24}"
            f"{(r.effective_volume if r.effective_volume is not None else 0):>9.2f}"
            f"{(r.weight_g or 0):>9.1f}{(r.tightest_tol or 0):>7.3f}{(r.coeff or 0):>6.2f}"
            f"{(r.unit_price or 0):>9.2f}  {r.status}"
        )
        for w in r.warnings:
            print(f"    ! {w}")

    out = export_quote(results, args.out, cfg)
    print(f"\n报价单已生成：{out}")

    # 打印尺寸明细摘要（前 30 条）
    print("\n尺寸明细（每张图前 8 条）：")
    for r in results:
        print(f"\n## {Path(r.file).name}  共 {len(r.items)} 项")
        for it in r.items[:8]:
            tol = ""
            if it.tol_upper is not None or it.tol_lower is not None:
                tol = f" [{it.tol_upper}/{it.tol_lower}]"
            print(f"  {it.seq:>2}. {it.raw:<28} {it.feature_type:<8}{tol}  IT{it.it_grade or '-'}  {it.confidence:.2f}")


if __name__ == "__main__":
    main()
