"""四级论文标题提取流水线。

优先级：标识符精准溯源 (Crossref/arXiv) > 版面视觉启发式 > PDF 元数据 > 可选 LLM。
"""
import json
import os
import re
import xml.etree.ElementTree as ET

try:
    import pymupdf as fitz  # PyMuPDF >= 1.24.4 新包名
except ImportError:  # pragma: no cover
    import fitz  # PyMuPDF
import httpx

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
ARXIV_PREFIX_RE = re.compile(
    r"arXiv:\s*([a-z\-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?", re.I)
ARXIV_BARE_RE = re.compile(r"(?<![\d/.])(\d{4}\.\d{4,5})(v\d+)?(?!\d)")

NOISE_RE = re.compile(
    r"(IEEE|Proceedings of|Preprint|Copyright|©|Accepted|Vol\.|No\.|"
    r"Journal of|Available online|ISSN|arXiv|https?://|www\.|@|"
    r"All rights reserved|Manuscript received|Submitted|Draft|"
    r"Conference on|Symposium|Workshop on|Published in|under review|"
    r"Transactions? on|Association for|doi\b)", re.I)

META_BAD_RE = re.compile(
    r"(\.docx?$|\.tex$|\.pdf$|\.pptx?$|Microsoft Word|Untitled|LaTeX|"
    r"Slide|^\d+$)", re.I)

SECTION_WORDS = {"abstract", "introduction", "references", "keywords",
                 "acknowledgments", "acknowledgements", "appendix"}

_TIMEOUT = 3.0
_UA = {"User-Agent": "LiJian/0.1 (academic pdf organizer)"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip(" .;:,-–—")


# ---------------------------------------------------------------- 标识符溯源

def _find_identifiers(text: str):
    doi = None
    m = DOI_RE.search(text)
    if m:
        doi = m.group(1).rstrip(".);],>")
    arxiv = None
    m = ARXIV_PREFIX_RE.search(text) or ARXIV_BARE_RE.search(text)
    if m:
        arxiv = m.group(1) + (m.group(2) or "")
    return doi, arxiv


def _from_crossref(doi: str):
    try:
        r = httpx.get(f"https://api.crossref.org/works/{doi}",
                      headers=_UA, timeout=_TIMEOUT)
        msg = r.json()["message"]
        titles = msg.get("title") or []
        if not titles:
            return None
        year = None
        for key in ("published-print", "published", "issued"):
            dp = (msg.get(key) or {}).get("date-parts")
            if dp and dp[0] and dp[0][0]:
                year = int(dp[0][0])
                break
        return {"title": _clean(titles[0]), "year": year, "source": "crossref"}
    except Exception:
        return None


def _from_arxiv(arxiv_id: str):
    try:
        r = httpx.get("http://export.arxiv.org/api/query",
                      params={"id_list": arxiv_id}, headers=_UA, timeout=_TIMEOUT)
        root = ET.fromstring(r.text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entry = root.find("a:entry", ns)
        if entry is None:
            return None
        title = entry.findtext("a:title", default="", namespaces=ns)
        if not title.strip():
            return None
        year = None
        published = entry.findtext("a:published", default="", namespaces=ns)
        if len(published) >= 4 and published[:4].isdigit():
            year = int(published[:4])
        return {"title": _clean(title), "year": year, "source": "arxiv"}
    except Exception:
        return None


# ---------------------------------------------------------------- 版面启发式

def _page_lines(page):
    d = page.get_text("dict")
    height = page.rect.height
    lines = []
    for block in d.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            # 剔除竖排/旋转文本（arXiv 左侧水印等）
            dx, dy = line.get("dir", (1.0, 0.0))
            if abs(dx - 1.0) > 0.01 or abs(dy) > 0.01:
                continue
            spans = [s for s in line.get("spans", []) if s["text"].strip()]
            if not spans:
                continue
            text = "".join(s["text"] for s in line["spans"]).strip()
            if not text:
                continue
            x0, y0, x1, y1 = line["bbox"]
            lines.append({
                "text": text,
                "size": max(s["size"] for s in spans),
                "bold": any(s["flags"] & 16 for s in spans),
                "x0": x0, "y0": y0, "y1": y1,
            })
    return lines, height


def _filter_noise(lines, height):
    kept = []
    for ln in lines:
        t = ln["text"]
        # 页眉（顶部 6% 内的小字号）与页脚（底部 10%）
        if ln["y1"] < height * 0.06 and ln["size"] < 10:
            continue
        if ln["y0"] > height * 0.90:
            continue
        if NOISE_RE.search(t):
            continue
        if len(t) < 4 and not any(c.isalpha() for c in t):
            continue
        if len(t) > 4 and sum(c.isdigit() for c in t) > len(t) * 0.5:
            continue
        kept.append(ln)
    return kept


def _join_lines(lines):
    out = lines[0]["text"].strip()
    for ln in lines[1:]:
        t = ln["text"].strip()
        if out.endswith("-"):  # 英文断词连字符：multi-\nview -> multi-view
            out += t
        else:
            out += " " + t
    return out


def _cluster_title(lines, height):
    """定位正文上半区最大主字号，聚簇垂直紧凑的连续行。"""
    cand = [ln for ln in lines if ln["y0"] < height * 0.55]
    if not cand:
        return None, 0.0, 0.0
    max_size = max(ln["size"] for ln in cand)
    big = sorted((ln for ln in cand if ln["size"] >= max_size - 1.5),
                 key=lambda l: (l["y0"], l["x0"]))
    title_lines = [big[0]]
    for prev, cur in zip(big, big[1:]):
        if cur["y0"] - prev["y1"] < max_size * 1.2:
            title_lines.append(cur)
        else:
            break
    title = _clean(_join_lines(title_lines))
    if not title or title.lower() in SECTION_WORDS:
        return None, 0.0, 0.0
    return title[:300], max_size, title_lines[0]["y0"]


def _confidence(lines, title, size, y0, height):
    body = sorted(ln["size"] for ln in lines if 8 <= ln["size"] <= 14)
    median = body[len(body) // 2] if body else 10.0
    score = 0.4
    if size >= median + 2:
        score += 0.3
    if len(title.split()) >= 3 or len(title) >= 15:
        score += 0.2
    if y0 < height * 0.35:
        score += 0.1
    return min(score, 1.0)


def _layout_title(doc):
    """首页无有效聚簇（纯封面/版权页）时顺延至第 2 页。"""
    for pno in range(min(2, len(doc))):
        lines, height = _page_lines(doc[pno])
        lines = _filter_noise(lines, height)
        title, size, y0 = _cluster_title(lines, height)
        if title:
            return title, _confidence(lines, title, size, y0, height)
    return None, 0.0


# ---------------------------------------------------------------- 元数据

def _meta_title(metadata):
    t = _clean((metadata or {}).get("title") or "")
    if len(t) < 8 or META_BAD_RE.search(t):
        return None
    return t


# ---------------------------------------------------------------- LLM 兜底

def _llm_title(first_text: str, llm_cfg: dict):
    try:
        url = llm_cfg["base_url"].rstrip("/") + "/chat/completions"
        payload = {
            "model": llm_cfg["model"],
            "temperature": 0,
            "messages": [
                {"role": "system", "content":
                 "You extract academic paper titles. "
                 "Reply with JSON only: {\"title\": \"...\"}"},
                {"role": "user", "content": first_text[:1500]},
            ],
        }
        headers = {"Authorization": f"Bearer {llm_cfg.get('api_key', '')}"}
        r = httpx.post(url, json=payload, headers=headers, timeout=20.0)
        content = r.json()["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)
        if not m:
            return None
        title = _clean(json.loads(m.group(0)).get("title", ""))
        return title or None
    except Exception:
        return None


# ---------------------------------------------------------------- 主流程

def extract(pdf_path: str, llm_cfg: dict = None, force_llm: bool = False) -> dict:
    """返回 {ok, title, source, confidence, year, doi, arxiv, error}。"""
    result = {"ok": False, "title": None, "source": None, "confidence": 0.0,
              "year": None, "doi": None, "arxiv": None, "error": None}
    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        result["error"] = f"无法打开 PDF：{e}"
        return result

    def _hit(title, source, confidence, year=None):
        result.update(ok=True, title=title, source=source,
                      confidence=confidence, year=year)
        return result

    try:
        if doc.needs_pass or len(doc) == 0:
            result["error"] = "PDF 已加密或为空"
            return result

        first_text = ""
        for p in range(min(2, len(doc))):
            first_text += doc[p].get_text("text") + "\n"

        doi, arxiv = _find_identifiers(first_text)
        result["doi"], result["arxiv"] = doi, arxiv

        llm_on = bool(llm_cfg and llm_cfg.get("enabled")
                      and llm_cfg.get("base_url") and llm_cfg.get("model"))

        # 第一级：标识符精准溯源
        hit = _from_crossref(doi) if doi else None
        if not hit and arxiv:
            hit = _from_arxiv(arxiv)
        if hit:
            return _hit(hit["title"], hit["source"], 0.98, hit.get("year"))

        # 手动重析：优先尝试 LLM
        if force_llm and llm_on:
            t = _llm_title(first_text, llm_cfg)
            if t:
                return _hit(t, "llm", 0.85)

        # 第二级：版面视觉启发式
        layout_title, conf = _layout_title(doc)
        if layout_title and conf >= 0.6:
            return _hit(layout_title, "layout", conf)

        # 第三级：PDF 元数据
        meta = _meta_title(doc.metadata)
        if meta:
            return _hit(meta, "metadata", 0.5)

        # 第四级：可选 LLM 兜底
        if llm_on:
            t = _llm_title(first_text, llm_cfg)
            if t:
                return _hit(t, "llm", 0.85)

        if layout_title:
            return _hit(layout_title, "layout", conf)

        # 兜底：原文件名
        stem = os.path.splitext(os.path.basename(pdf_path))[0]
        return _hit(_clean(stem) or "untitled", "filename", 0.1)
    except Exception as e:
        result["error"] = f"识别失败：{e}"
        return result
    finally:
        doc.close()
