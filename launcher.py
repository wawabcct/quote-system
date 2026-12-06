"""桌面启动器：选择端口、启动 Streamlit、自动打开浏览器。

开发运行：python launcher.py
打包运行：PyInstaller 以本文件为入口，双击 exe 即可。
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path


def _bundle_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def _free_port(start: int = 8501, tries: int = 80) -> int:
    for p in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def _open_when_ready(port: int, url: str) -> None:
    for _ in range(240):  # 最多等 120s
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.5)


def main() -> int:
    base = _bundle_dir()
    sys.path.insert(0, str(base))
    os.chdir(base)

    # 先准备可写目录与默认配置，避免首次启动报错
    from src.config import ensure_dirs, DATA_DIR, OUTPUT_DIR, LOG_DIR

    ensure_dirs()

    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    threading.Thread(target=_open_when_ready, args=(port, url), daemon=True).start()

    app_path = base / "app.py"
    if not app_path.exists():
        raise FileNotFoundError(f"未找到 app.py：{app_path}")

    sys.argv = [
        "streamlit", "run", str(app_path),
        "--global.developmentMode=false",
        "--server.headless=true",
        f"--server.port={port}",
        "--server.address=127.0.0.1",
        "--server.fileWatcherType=none",
        "--browser.gatherUsageStats=false",
        "--client.toolbarMode=minimal",
    ]

    from streamlit.web import cli as stcli

    return int(stcli.main() or 0)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        err = traceback.format_exc()
        try:
            from src.config import LOG_DIR  # type: ignore

            LOG_DIR.mkdir(parents=True, exist_ok=True)
            (LOG_DIR / "launcher_error.log").write_text(err, encoding="utf-8")
        except Exception:
            pass
        print(err, file=sys.stderr)
        input("\n启动失败，按回车退出…")
        raise SystemExit(1)
