"""SQLite 操作日志与批量/单次撤回。"""
import datetime
import json
import os
import shutil
import sqlite3
import uuid

_db_path = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    batch_id   TEXT PRIMARY KEY,
    mode       TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS operations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id       TEXT NOT NULL,
    original_path  TEXT NOT NULL,
    new_path       TEXT NOT NULL,
    created_folder TEXT,
    extra_files    TEXT,
    created_at     TEXT NOT NULL
);
"""


def configure(db_path: str):
    global _db_path
    _db_path = db_path
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    with _conn() as c:
        c.executescript(_SCHEMA)


def _conn():
    return sqlite3.connect(_db_path)


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def create_batch(mode: str) -> str:
    batch_id = uuid.uuid4().hex[:12]
    with _conn() as c:
        c.execute("INSERT INTO batches (batch_id, mode, created_at) VALUES (?,?,?)",
                  (batch_id, mode, _now()))
    return batch_id


def record_operation(batch_id, original_path, new_path,
                     created_folder=None, extra_files=None):
    with _conn() as c:
        c.execute(
            "INSERT INTO operations (batch_id, original_path, new_path,"
            " created_folder, extra_files, created_at) VALUES (?,?,?,?,?,?)",
            (batch_id, original_path, new_path, created_folder,
             json.dumps(extra_files or []), _now()))


def list_batches(limit=30):
    with _conn() as c:
        rows = c.execute(
            "SELECT b.batch_id, b.mode, b.created_at, COUNT(o.id) AS n"
            " FROM batches b JOIN operations o ON o.batch_id = b.batch_id"
            " GROUP BY b.batch_id ORDER BY b.rowid DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{"batch_id": r[0], "mode": r[1], "created_at": r[2], "count": r[3]}
            for r in rows]


def undo_batch(batch_id=None):
    """撤回一个批次：移回 PDF、清理自动生成的附件与空文件夹。"""
    with _conn() as c:
        if batch_id is None:
            row = c.execute(
                "SELECT batch_id FROM batches ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if not row:
                return {"ok": False, "message": "没有可撤回的历史记录"}
            batch_id = row[0]
        ops = c.execute(
            "SELECT id, original_path, new_path, created_folder, extra_files"
            " FROM operations WHERE batch_id=? ORDER BY id DESC", (batch_id,)
        ).fetchall()

    restored, removed_folders, skipped, done_ids = 0, 0, [], []
    for oid, orig, new, folder, extras_json in ops:
        try:
            if not os.path.exists(new):
                skipped.append({"path": new, "reason": "文件已被移动或删除"})
                done_ids.append(oid)
                continue
            if os.path.exists(orig):
                skipped.append({"path": orig, "reason": "原位置已被占用"})
                continue
            parent = os.path.dirname(orig)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.move(new, orig)
            for f in json.loads(extras_json or "[]"):
                try:
                    if os.path.exists(f):
                        os.remove(f)
                except OSError:
                    pass
            if folder and os.path.isdir(folder):
                try:
                    if not os.listdir(folder):
                        os.rmdir(folder)
                        removed_folders += 1
                except OSError:
                    pass
            restored += 1
            done_ids.append(oid)
        except OSError as e:
            skipped.append({"path": orig, "reason": str(e)})

    with _conn() as c:
        for oid in done_ids:
            c.execute("DELETE FROM operations WHERE id=?", (oid,))
        left = c.execute("SELECT COUNT(*) FROM operations WHERE batch_id=?",
                         (batch_id,)).fetchone()[0]
        if left == 0:
            c.execute("DELETE FROM batches WHERE batch_id=?", (batch_id,))

    return {"ok": True, "batch_id": batch_id, "restored": restored,
            "removed_folders": removed_folders, "skipped": skipped}
