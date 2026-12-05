"""跨平台文件名清洗与路径安全截断。"""
import os
import re
import unicodedata

MAX_TITLE_LEN = 150
# Windows MAX_PATH 为 260，预留裕量后按 240 预警/截断
PATH_LIMIT = 240

RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_ILLEGAL_RE = re.compile(r'[\\/:*?"<>|]')
_WS_RE = re.compile(r"\s+")
_MULTI_COLON_RE = re.compile(r"[:：]{2,}")
_TRAILING_RE = re.compile(r"[ .\-–—]+$")
_LEADING_RE = re.compile(r"^[ .]+")


def sanitize_title(title: str, max_length: int = MAX_TITLE_LEN) -> str:
    """将论文标题清洗为 Windows/macOS/Linux 均安全的文件（夹）名。"""
    if not title:
        return ""
    t = unicodedata.normalize("NFC", str(title))
    # 冒号优雅替换为 " - "（兼顾主副标题格式）
    t = _MULTI_COLON_RE.sub(":", t)
    t = t.replace("：", " - ").replace(":", " - ")
    # 其余非法字符替换为空格
    t = _ILLEGAL_RE.sub(" ", t)
    # 折叠连续空白与换行
    t = _WS_RE.sub(" ", t).strip()
    # 单词边界优雅截断
    if len(t) > max_length:
        cut = t[:max_length]
        sp = cut.rfind(" ")
        if sp > max_length * 0.6:
            cut = cut[:sp]
        t = cut
    # 去除首尾空格与英文句号等（防止 Windows 末尾带点无法访问）
    t = _TRAILING_RE.sub("", _LEADING_RE.sub("", t))
    if not t:
        t = "untitled"
    # Windows 保留字
    if t.split(".")[0].upper() in RESERVED_NAMES:
        t += "_"
    return t


def fit_path_length(base_dir: str, name: str, make_folder: bool = True,
                    limit: int = PATH_LIMIT) -> str:
    """根据目标目录深度截断名称，确保全路径长度安全。"""
    base_len = len(os.path.abspath(base_dir))
    # 建夹归档形态：base/name/name.pdf；仅重命名形态：base/name.pdf
    if make_folder:
        budget = (limit - base_len - 2 * len(os.sep) - len(".pdf")) // 2
    else:
        budget = limit - base_len - len(os.sep) - len(".pdf")
    budget = max(budget, 20)
    if len(name) > budget:
        name = sanitize_title(name, max_length=budget)
    return name
