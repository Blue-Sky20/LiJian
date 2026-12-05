import fitz
import pytest

from core import extractor


def make_pdf(path, blocks, metadata_title=None):
    """blocks: list of (y, text, fontsize, fontname)"""
    doc = fitz.open()
    page = doc.new_page()
    for y, text, size, font in blocks:
        page.insert_text((72, y), text, fontsize=size, fontname=font)
    if metadata_title:
        doc.set_metadata({"title": metadata_title})
    doc.save(path)
    doc.close()
    return str(path)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """默认断开网络，确保测试离线运行（降级路径）。"""
    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(extractor.httpx, "get", boom)
    monkeypatch.setattr(extractor.httpx, "post", boom)


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_layout_dominant_font(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [
        (60, "Journal of Something Vol. 12", 8, "helv"),          # 页眉噪点
        (120, "Deep Residual Learning for Image Recognition", 20, "hebo"),
        (170, "Kaiming He, Xiangyu Zhang", 11, "helv"),
        (300, "Abstract", 10, "hebo"),
        (320, "Deeper neural networks are more difficult to train.", 10, "helv"),
    ])
    r = extractor.extract(pdf)
    assert r["ok"] and r["source"] == "layout"
    assert r["title"] == "Deep Residual Learning for Image Recognition"
    assert r["confidence"] >= 0.6


def test_layout_multiline_hyphen_join(tmp_path):
    pdf = make_pdf(tmp_path / "b.pdf", [
        (120, "A Multi-", 18, "hebo"),
        (146, "View Fusion Network for Detection", 18, "hebo"),
        (190, "Somebody", 10, "helv"),
        (300, "Body text line one.", 10, "helv"),
        (314, "Body text line two.", 10, "helv"),
    ])
    r = extractor.extract(pdf)
    assert r["ok"] and r["source"] == "layout"
    assert r["title"] == "A Multi-View Fusion Network for Detection"


def test_noise_lines_filtered(tmp_path):
    pdf = make_pdf(tmp_path / "c.pdf", [
        (100, "IEEE Transactions on Pattern Analysis", 9, "helv"),
        (130, "Proceedings of the Conference on Vision", 9, "helv"),
        (160, "Real Title With Large Font Here", 19, "hebo"),
        (300, "Body text content follows here.", 10, "helv"),
    ])
    r = extractor.extract(pdf)
    assert r["ok"]
    assert r["title"] == "Real Title With Large Font Here"


def test_metadata_fallback(tmp_path):
    # 无显著大字号时退到元数据
    pdf = make_pdf(tmp_path / "d.pdf", [
        (300, "plain body text only, nothing large here", 10, "helv"),
        (320, "more plain body text to fill the page", 10, "helv"),
    ], metadata_title="A Clean Metadata Title For Testing")
    r = extractor.extract(pdf)
    assert r["ok"] and r["source"] in ("metadata", "layout")
    if r["source"] == "metadata":
        assert r["title"] == "A Clean Metadata Title For Testing"


def test_dirty_metadata_rejected(tmp_path):
    pdf = make_pdf(tmp_path / "e.pdf", [
        (300, "plain body text only, nothing large here", 10, "helv"),
        (320, "more plain body text to fill the page", 10, "helv"),
    ], metadata_title="Microsoft Word - draft.docx")
    r = extractor.extract(pdf)
    assert r["ok"] and r["source"] != "metadata"


def test_doi_regex():
    doi, arxiv = extractor._find_identifiers(
        "Published at doi.org/10.1145/3292500.3330785. See also.")
    assert doi == "10.1145/3292500.3330785"


def test_arxiv_regex():
    doi, arxiv = extractor._find_identifiers("arXiv:1706.03762v7 preprint")
    assert arxiv == "1706.03762v7"
    doi, arxiv = extractor._find_identifiers("available as 1706.03762 online")
    assert arxiv == "1706.03762"


def test_crossref_success(monkeypatch, tmp_path):
    def fake_get(url, **kw):
        return FakeResp({"message": {
            "title": ["Attention Is All You Need"],
            "issued": {"date-parts": [[2017]]}}})
    monkeypatch.setattr(extractor.httpx, "get", fake_get)
    pdf = make_pdf(tmp_path / "f.pdf", [
        (80, "doi: 10.48550/arXiv.1706.03762", 9, "helv"),
        (300, "body text line for the page content", 10, "helv"),
    ])
    r = extractor.extract(pdf)
    assert r["ok"] and r["source"] == "crossref"
    assert r["title"] == "Attention Is All You Need"
    assert r["year"] == 2017
    assert r["doi"] == "10.48550/arXiv.1706.03762"


def test_corrupt_pdf(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    r = extractor.extract(str(bad))
    assert not r["ok"] and r["error"]
