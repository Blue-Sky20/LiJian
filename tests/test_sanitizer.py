import os

from core.sanitizer import fit_path_length, sanitize_title


def test_colon_becomes_dash():
    assert sanitize_title("Attention: Is All You Need") == "Attention - Is All You Need"
    assert sanitize_title("标题：副标题") == "标题 - 副标题"


def test_illegal_chars_removed():
    assert sanitize_title('a/b\\c*d?e"f<g>h|i') == "a b c d e f g h i"


def test_whitespace_collapsed():
    assert sanitize_title("  Deep\n\nResidual   Learning \t") == "Deep Residual Learning"


def test_trailing_dots_and_spaces_stripped():
    assert sanitize_title("Some Title...  ") == "Some Title"
    assert sanitize_title("...Lead") == "Lead"


def test_empty_falls_back():
    assert sanitize_title("") == ""
    assert sanitize_title("???") == "untitled"


def test_reserved_name_suffixed():
    assert sanitize_title("CON") == "CON_"
    assert sanitize_title("aux") == "aux_"
    assert sanitize_title("com1") == "com1_"


def test_truncation_at_word_boundary():
    long_title = "word " * 60  # 300 chars
    out = sanitize_title(long_title.strip(), max_length=150)
    assert len(out) <= 150
    assert not out.endswith("wor")  # 不在单词中间截断


def test_fit_path_length_folder_mode():
    base = "D:\\" + "x" * 100
    name = "y" * 150
    fitted = fit_path_length(base, name, make_folder=True)
    full = os.path.join(base, fitted, fitted + ".pdf")
    assert len(full) <= 240


def test_fit_path_length_rename_mode():
    base = "D:\\" + "x" * 200
    name = "y" * 150
    fitted = fit_path_length(base, name, make_folder=False)
    assert len(os.path.join(base, fitted + ".pdf")) <= 240
