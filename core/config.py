"""本地 JSON 配置管理。"""
import copy
import json
import os

DEFAULTS = {
    "output_dir": "",            # 为空表示使用各 PDF 所在目录
    "mode": "folder",            # folder（建夹归档）/ rename（仅重命名）
    "template": "{title}",       # {title} / year_title -> [{year}] {title}
    "gen_notes": False,
    "llm": {"enabled": False, "base_url": "", "api_key": "", "model": ""},
}

_cfg_path = None


def configure(cfg_path: str):
    global _cfg_path
    _cfg_path = cfg_path
    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    if _cfg_path and os.path.exists(_cfg_path):
        try:
            with open(_cfg_path, "r", encoding="utf-8") as f:
                return _merge(DEFAULTS, json.load(f))
        except (OSError, json.JSONDecodeError):
            pass
    return copy.deepcopy(DEFAULTS)


def save(cfg: dict):
    merged = _merge(DEFAULTS, cfg)
    with open(_cfg_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged
