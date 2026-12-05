"""理笺 LiJian —— 应用入口。

启动 PyWebView 原生窗口，通过 js_api 暴露 Python 方法，
并绑定原生 DOM drop 事件以获取 Windows 下拖拽文件的真实绝对路径。
"""
import json
import os
import sys

import webview

from core import config, extractor, file_ops, history

# 兼容新旧 pywebview 的文件对话框常量
try:
    _DLG_OPEN = webview.FileDialog.OPEN
    _DLG_FOLDER = webview.FileDialog.FOLDER
except AttributeError:
    _DLG_OPEN = webview.OPEN_DIALOG
    _DLG_FOLDER = webview.FOLDER_DIALOG


def _resource(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
history.configure(os.path.join(DATA_DIR, "history.db"))
config.configure(os.path.join(DATA_DIR, "config.json"))


def _event_get(obj, key, default=None):
    try:
        return obj[key]
    except Exception:
        return getattr(obj, key, default)


def _expand_paths(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                out.extend(os.path.join(root, f) for f in files
                           if f.lower().endswith(".pdf"))
        elif p.lower().endswith(".pdf"):
            out.append(p)
    return out


class Api:
    def __init__(self):
        self._window = None  # 下划线前缀：避免 pywebview 递归内省 js_api
        self._cfg = config.load()

    # ---------------------------------------------------------- 文件选择
    def pick_files(self):
        result = self._window.create_file_dialog(
            _DLG_OPEN, allow_multiple=True,
            file_types=("PDF 文件 (*.pdf)",))
        return list(result) if result else []

    def pick_folder(self):
        result = self._window.create_file_dialog(_DLG_FOLDER)
        return result[0] if result else ""

    # ---------------------------------------------------------- 文件信息与识别
    def file_info(self, path):
        try:
            return {"ok": True, "path": path, "name": os.path.basename(path),
                    "size": os.path.getsize(path),
                    "hash": file_ops.sha256_of(path)}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    def extract(self, path, force_llm=False):
        return extractor.extract(path, self._cfg.get("llm"), force_llm)

    # ---------------------------------------------------------- 执行与撤回
    def execute(self, items, mode, options, policy="ask"):
        return file_ops.execute_batch(items, mode, options or {}, policy)

    def get_history(self, limit=30):
        return history.list_batches(limit)

    def undo(self, batch_id=None):
        return history.undo_batch(batch_id or None)

    # ---------------------------------------------------------- 配置
    def get_config(self):
        return self._cfg

    def save_config(self, cfg):
        self._cfg = config.save(cfg)
        return True


def _bind_native_drop(window):
    """绑定原生 drop 事件，读取 pywebviewFullPath 绕过 WebView2 沙箱。"""
    def on_dragover(e):
        try:
            e.preventDefault()
        except Exception:
            pass

    def on_drop(e):
        try:
            e.preventDefault()
        except Exception:
            pass
        dt = _event_get(e, "dataTransfer") or {}
        files = _event_get(dt, "files") or []
        paths = []
        for f in files:
            p = _event_get(f, "pywebviewFullPath")
            if p:
                paths.append(p)
        pdfs = _expand_paths(paths)
        if pdfs:
            window.evaluate_js(
                "window.__onNativeDrop(%s)" % json.dumps(pdfs, ensure_ascii=False))

    for name in ("document", "body"):
        target = getattr(window.dom, name, None)
        if target is None:
            continue
        try:
            target.events.dragover += on_dragover
            target.events.drop += on_drop
            return True
        except Exception:
            continue
    return False


def main():
    api = Api()
    window = webview.create_window(
        "理笺 LiJian",
        _resource(os.path.join("ui", "index.html")),
        js_api=api,
        width=1080, height=760, min_size=(880, 620),
        background_color="#F6F4EE",
    )
    api._window = window
    window.events.loaded += lambda: _bind_native_drop(window)
    webview.start(debug=False)


if __name__ == "__main__":
    main()
