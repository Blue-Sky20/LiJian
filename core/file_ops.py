"""重命名、建夹移动（非复制）、笔记生成与冲突处理。"""
import datetime
import hashlib
import os
import shutil

from . import history
from .sanitizer import PATH_LIMIT, fit_path_length, sanitize_title

MODE_RENAME = "rename"
MODE_FOLDER = "folder"


def sha256_of(path: str, _chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_chunk), b""):
            h.update(chunk)
    return h.hexdigest()


def _notes_md(title, doi, arxiv, orig_name):
    today = datetime.date.today().isoformat()
    doi_line = f"[{doi}](https://doi.org/{doi})" if doi else "—"
    arxiv_line = (f"[{arxiv}](https://arxiv.org/abs/{arxiv})"
                  if arxiv else "—")
    return (
        f"# {title}\n\n"
        f"- 标题：{title}\n"
        f"- DOI：{doi_line}\n"
        f"- arXiv：{arxiv_line}\n"
        f"- 归档日期：{today}\n"
        f"- 原始文件：{orig_name}\n\n"
        f"## 阅读笔记\n\n"
    )


def plan_item(item: dict, mode: str, options: dict, suffix: str = "") -> dict:
    """计算目标路径。suffix 形如 ' (2)'，用于冲突消解。"""
    title = (item.get("edited") or item.get("title") or "untitled").strip()
    if options.get("template") == "year_title" and item.get("year"):
        title = f"[{item['year']}] {title}"
    name = sanitize_title(title) + suffix

    src = item["path"]
    if mode == MODE_RENAME:
        base = os.path.dirname(os.path.abspath(src))
        name = fit_path_length(base, name, make_folder=False)
        return {"name": name, "folder": None, "gen_notes": False,
                "dest": os.path.join(base, name + ".pdf")}

    base = options.get("output_dir") or os.path.dirname(os.path.abspath(src))
    name = fit_path_length(base, name, make_folder=True)
    folder = os.path.join(base, name)
    return {"name": name, "folder": folder,
            "gen_notes": bool(options.get("gen_notes")),
            "dest": os.path.join(folder, name + ".pdf")}


def _conflicts(plan: dict) -> bool:
    if os.path.exists(plan["dest"]):
        return True
    folder = plan.get("folder")
    if folder and os.path.isdir(folder) and os.listdir(folder):
        return True
    return False


def _resolve_unique(item, mode, options):
    plan = plan_item(item, mode, options)
    n = 2
    while _conflicts(plan):
        if n > 99:
            raise RuntimeError("无法消解命名冲突")
        plan = plan_item(item, mode, options, suffix=f" ({n})")
        n += 1
    return plan


def execute_batch(items, mode, options, policy="ask"):
    """批量执行。policy: ask（标记冲突）/ skip（跳过）/ suffix（追加编号）。

    返回 {"batch_id": str|None, "results": [{id, status, message, new_path}]}
    status: done / conflict / skipped / unchanged / error
    """
    results, ops = [], []
    for it in items:
        iid = it.get("id")
        src = it.get("path", "")
        try:
            if not os.path.isfile(src):
                raise FileNotFoundError("源文件不存在")

            plan = plan_item(it, mode, options)
            same = os.path.normcase(os.path.normpath(src)) == \
                os.path.normcase(os.path.normpath(plan["dest"]))
            if same:
                results.append({"id": iid, "status": "unchanged",
                                "message": "文件名无需变更", "new_path": plan["dest"]})
                continue

            if _conflicts(plan):
                if policy == "ask":
                    results.append({"id": iid, "status": "conflict",
                                    "message": "目标已存在"})
                    continue
                if policy == "skip":
                    results.append({"id": iid, "status": "skipped",
                                    "message": "已跳过（目标存在）"})
                    continue
                plan = _resolve_unique(it, mode, options)

            warning = None
            if len(plan["dest"]) > PATH_LIMIT:
                warning = "全路径超过 240 字符，已尽量截断，请注意访问风险"

            created_folder, extras = None, []
            folder = plan.get("folder")
            if folder and not os.path.isdir(folder):
                os.makedirs(folder)
                created_folder = folder
            if plan.get("gen_notes") and folder:
                notes = os.path.join(folder, "notes.md")
                with open(notes, "w", encoding="utf-8") as f:
                    f.write(_notes_md(plan["name"], it.get("doi"),
                                      it.get("arxiv"),
                                      os.path.basename(src)))
                extras.append(notes)

            shutil.move(src, plan["dest"])  # 移动，非复制
            ops.append({"original_path": src, "new_path": plan["dest"],
                        "created_folder": created_folder,
                        "extra_files": extras})
            msg = "已归档" if mode == MODE_FOLDER else "已重命名"
            if warning:
                msg += f"（{warning}）"
            results.append({"id": iid, "status": "done", "message": msg,
                            "new_path": plan["dest"]})
        except Exception as e:
            results.append({"id": iid, "status": "error", "message": str(e)})

    batch_id = None
    if ops:
        batch_id = history.create_batch(mode)
        for op in ops:
            history.record_operation(batch_id, **op)
    return {"batch_id": batch_id, "results": results}
