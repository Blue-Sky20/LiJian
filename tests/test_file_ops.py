import os

import pytest

from core import file_ops, history


@pytest.fixture(autouse=True)
def temp_db(tmp_path):
    history.configure(str(tmp_path / "history.db"))


def make_pdf(path, content=b"%PDF-fake"):
    path = str(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


def item(path, title, year=None):
    return {"id": 1, "path": str(path), "title": title, "year": year,
            "doi": None, "arxiv": None}


# ---------------------------------------------------------------- 模式 A

def test_rename_only_moves_not_copies(tmp_path):
    src = make_pdf(tmp_path / "messy_name.pdf")
    res = file_ops.execute_batch(
        [item(src, "Deep Residual Learning")], "rename", {})
    r = res["results"][0]
    assert r["status"] == "done"
    assert not os.path.exists(src)                       # 原文件消失：移动而非复制
    assert os.path.exists(tmp_path / "Deep Residual Learning.pdf")


def test_rename_unchanged(tmp_path):
    src = make_pdf(tmp_path / "My Title.pdf")
    res = file_ops.execute_batch([item(src, "My Title")], "rename", {})
    assert res["results"][0]["status"] == "unchanged"
    assert os.path.exists(src)


# ---------------------------------------------------------------- 模式 B

def test_folder_move_structure(tmp_path):
    src = make_pdf(tmp_path / "xyz123.pdf")
    res = file_ops.execute_batch(
        [item(src, "Attention Is All You Need")], "folder", {})
    assert res["results"][0]["status"] == "done"
    folder = tmp_path / "Attention Is All You Need"
    assert folder.is_dir()
    assert (folder / "Attention Is All You Need.pdf").is_file()
    assert not os.path.exists(src)


def test_folder_with_notes(tmp_path):
    src = make_pdf(tmp_path / "p.pdf")
    file_ops.execute_batch([item(src, "Paper T")], "folder", {"gen_notes": True})
    notes = tmp_path / "Paper T" / "notes.md"
    assert notes.is_file()
    text = notes.read_text(encoding="utf-8")
    assert "Paper T" in text and "归档日期" in text


def test_year_template(tmp_path):
    src = make_pdf(tmp_path / "p.pdf")
    file_ops.execute_batch([item(src, "Great Paper", year=2021)],
                           "folder", {"template": "year_title"})
    assert (tmp_path / "[2021] Great Paper" / "[2021] Great Paper.pdf").is_file()


def test_output_dir(tmp_path):
    src = make_pdf(tmp_path / "inbox" / "p.pdf")
    out = tmp_path / "library"
    file_ops.execute_batch([item(src, "Lib Paper")], "folder",
                           {"output_dir": str(out)})
    assert (out / "Lib Paper" / "Lib Paper.pdf").is_file()


# ---------------------------------------------------------------- 冲突

def test_conflict_ask_then_suffix(tmp_path):
    src1 = make_pdf(tmp_path / "a.pdf", b"one")
    src2 = make_pdf(tmp_path / "b.pdf", b"two")
    opts = {}
    r1 = file_ops.execute_batch([item(src1, "Same Title")], "folder", opts)
    assert r1["results"][0]["status"] == "done"

    # ask：标记冲突，不动文件
    r2 = file_ops.execute_batch([item(src2, "Same Title")], "folder", opts, "ask")
    assert r2["results"][0]["status"] == "conflict"
    assert os.path.exists(src2)

    # skip：跳过
    r3 = file_ops.execute_batch([item(src2, "Same Title")], "folder", opts, "skip")
    assert r3["results"][0]["status"] == "skipped"
    assert os.path.exists(src2)

    # suffix：追加编号
    r4 = file_ops.execute_batch([item(src2, "Same Title")], "folder", opts, "suffix")
    assert r4["results"][0]["status"] == "done"
    assert (tmp_path / "Same Title (2)" / "Same Title (2).pdf").is_file()


def test_sha256_dedup(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", b"same-content")
    b = make_pdf(tmp_path / "b.pdf", b"same-content")
    c = make_pdf(tmp_path / "c.pdf", b"other-content")
    assert file_ops.sha256_of(a) == file_ops.sha256_of(b)
    assert file_ops.sha256_of(a) != file_ops.sha256_of(c)


# ---------------------------------------------------------------- 撤回闭环

def test_undo_roundtrip(tmp_path):
    src1 = make_pdf(tmp_path / "r1.pdf")
    src2 = make_pdf(tmp_path / "r2.pdf")
    items = [{"id": 1, "path": src1, "title": "Undo Paper One"},
             {"id": 2, "path": src2, "title": "Undo Paper Two"}]
    res = file_ops.execute_batch(items, "folder", {"gen_notes": True})
    assert all(r["status"] == "done" for r in res["results"])
    assert res["batch_id"]

    undo = history.undo_batch(res["batch_id"])
    assert undo["ok"] and undo["restored"] == 2
    assert os.path.exists(src1) and os.path.exists(src2)   # 精确移回
    assert not (tmp_path / "Undo Paper One").exists()      # 空文件夹已清理
    assert not (tmp_path / "Undo Paper Two").exists()
    assert history.list_batches() == []                     # 批次已清空


def test_undo_last_batch(tmp_path):
    src = make_pdf(tmp_path / "z.pdf")
    file_ops.execute_batch([item(src, "Last Batch Paper")], "rename", {})
    undo = history.undo_batch(None)
    assert undo["ok"] and undo["restored"] == 1
    assert os.path.exists(src)
    assert not (tmp_path / "Last Batch Paper.pdf").exists()
