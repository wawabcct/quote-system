"""Windows 原生文件夹选择。

优先用 tkinter（随 Python / 打包环境提供），弹窗失败时退回 PowerShell 的
FolderBrowserDialog，保证无 Python 的机器也能选目录。失败时返回 None，
界面仍可手动输入路径。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional


def _existing_dir(path: str | None) -> Optional[str]:
    if not path:
        return None
    try:
        p = Path(path).expanduser()
        if p.is_dir():
            return str(p)
    except OSError:
        pass
    return None


def _pick_with_tk(initial: str | None) -> Optional[str]:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.update_idletasks()
    root.update()
    try:
        kwargs = {"title": "选择图纸目录", "mustexist": True}
        start = _existing_dir(initial)
        if start:
            kwargs["initialdir"] = start
        chosen = filedialog.askdirectory(parent=root, **kwargs)
    finally:
        root.destroy()
    return chosen or None


_PS_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = "选择图纸目录"
$ini = $env:QUOTE_PICK_INITIAL
if ($ini -and (Test-Path -LiteralPath $ini)) { $dialog.SelectedPath = $ini }
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.ShowInTaskbar = $false
$owner.WindowState = 'Minimized'
try {
    $result = $dialog.ShowDialog($owner)
    if ($result -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        Write-Output $dialog.SelectedPath
    }
} finally {
    $owner.Dispose()
}
"""


def _pick_with_powershell(initial: str | None) -> Optional[str]:
    env = dict(os.environ)
    env["QUOTE_PICK_INITIAL"] = str(initial or "")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", _PS_SCRIPT],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            env=env,
            creationflags=flags,
            timeout=600,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    out = (proc.stdout or "").replace("\ufeff", "").strip()
    if not out:
        return None
    return out.splitlines()[-1].strip() or None


def pick_folder(initial: str | None = None) -> Optional[str]:
    """弹出目录选择框；用户取消或环境不支持时返回 None。"""
    try:
        return _pick_with_tk(initial)
    except Exception:
        return _pick_with_powershell(initial)
