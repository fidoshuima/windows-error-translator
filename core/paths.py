"""资源路径解析：同时支持「源码运行」和「PyInstaller 打包后运行」。

作者: fidoshuima

为什么需要单独一个模块
----------------------
打包成 exe 之后，代码和资源被解压到一个临时目录（`sys._MEIPASS`），
`__file__` 指向那里而不是项目目录。如果各模块还各自用
`Path(__file__).parent.parent` 拼路径，打包后就会找不到 ui/ 和 data/。

所以所有资源路径统一从这里拿：

    from core.paths import resource_dir, data_dir, ui_dir
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打出来的 exe 里。"""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """只读资源根目录（打包后是临时解压目录）。"""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """知识库等只读数据。"""
    return resource_dir() / "data"


def ui_dir() -> Path:
    """界面资源。"""
    return resource_dir() / "ui"


def builtin_backgrounds_dir() -> Path:
    return ui_dir() / "backgrounds"


__all__ = ["is_frozen", "resource_dir", "data_dir", "ui_dir", "builtin_backgrounds_dir"]
