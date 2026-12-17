"""Exact, source-linked evidence lookup. A located quote is not an inference check."""

from contextlib import ExitStack
from hashlib import sha256
import json
import math
from pathlib import Path, PureWindowsPath
import re

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
_BREAK = re.compile(r"(?<=[^\W\d_])[-\u00ad][ \t]*(?:\r\n|\r|\n)[ \t]*(?=[^\W\d_])")
_LINES = re.compile(r"(?:lines:\s*|L)([1-9]\d*)(?:\s*-\s*L?([1-9]\d*))?\Z", re.I)
_FRAME = "unrotated visible-page top-left; points (1/72 in), x right, y down"


def _pdf():
    try:
        import pymupdf as mupdf
    except ImportError:
        try:
            import fitz as mupdf
        except ImportError as exc:
            raise RuntimeError("PyMuPDF is required for actual PDF inspection") from exc
    if not hasattr(mupdf, "Rect"):
        raise RuntimeError("installed fitz module is not PyMuPDF")
    return mupdf


def _open_pdf(data):
    doc = _pdf().open(stream=data, filetype="pdf")
    if doc.needs_pass:
        doc.close()
        raise ValueError("encrypted PDF: source text is not accessible")
    return doc


def _page_info(page):
    return {"page": page.number + 1, "rotation": page.rotation,
            "pdf_page_label": page.get_label() or None,
            "visible_bounds_pt": tuple(page.rect * page.derotation_matrix),
            "cropbox_pdf_pt": tuple(page.cropbox), "coordinate_frame": _FRAME}


def _read(path):
    if path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("source exceeds safe 128 MiB in-memory inspection limit")
    return path.read_bytes()


def inspect_pdf(path, selected=None, index_only=False):
    """Read real pages in physical order, without synthesizing OCR text."""
    file = Path(path)
    data = _read(file)
    with _open_pdf(data) as doc:
        pages = []
        if selected is not None and any(not 1 <= x <= len(doc) for x in selected):
            raise ValueError("requested physical page is outside the PDF")
        for i in (range(1,len(doc)+1) if selected is None else selected):
            page=doc[i-1]
            exact = page.get_text("text", sort=False)
            payload={"characters":len(exact),"opening":exact.strip().splitlines()[0][:120] if exact.strip() else ""}
            if not index_only:
                payload["text"]=exact
            pages.append(dict(_page_info(page), ocr_needed=not bool(exact.strip()), **payload))
        return {"source": file.name, "sha256": sha256(data).hexdigest(),
                "bytes": len(data), "page_count": len(doc),
                "metadata": dict(doc.metadata or {}), "pages": pages}


def _source(root, name):
    if not isinstance(name, str) or not name or "\\" in name or "\0" in name:
        raise ValueError("source must be a portable relative path (use '/')")
    rel = Path(name)
    if rel.is_absolute() or PureWindowsPath(name).drive or any(
        part in ("", ".", "..") or ":" in part for part in name.split("/")
    ):
        raise ValueError("unsafe source path")
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError("source escapes the input directory")
    if not path.is_file():
        raise ValueError("referenced input file is missing")
    return path


def _normalize(text, join):
    omit = set()
    if join:
        for match in _BREAK.finditer(text):
            omit.update(range(*match.span()))
    chars, indices = [], []
    blank = None
    for i, char in enumerate(text):
        if i in omit:
            continue
        if char.isspace():
            if chars and blank is None:
                blank = i
            continue
        if blank is not None:
            chars.append(" ")
            indices.append(blank)
            blank = None
        chars.append(char)
        indices.append(i)
    return "".join(chars), indices


def _quote(text, quote, join):
    norm, index = _normalize(text, join)
    needle, _ = _normalize(quote, False)
    if not needle:
        return {"status": "quote_required", "verified": False}
    matches = []
    start, count = 0, 0
    while (pos := norm.find(needle, start)) >= 0:
        start = pos + 1
        end = pos + len(needle)
        prev, following = norm[pos-1:pos] if pos else "", norm[end:end+1]
        left, right = needle[0], needle[-1]
        ascii_token = lambda c: bool(c) and c.isascii() and (c.isalnum() or c=="_")
        # No substring within a word or number; never drop a sign, percent,
        # decimal tail, or denominator from a numerical quotation.
        if ascii_token(prev) and ascii_token(left) or ascii_token(right) and ascii_token(following):
            continue
        if left.isdigit() and prev in {"+","-","−",".",",","e","E"}:
            continue
        if left=="." and needle[1:2].isdigit() and (prev.isdigit() or prev in {"+","-","−"}):
            continue
        if any(c.isdigit() for c in needle):
            if right.isdigit() and (following in {"%","‰"} or following in {".",","}
                                    and norm[end+1:end+2].isdigit()):
                continue
            trail=norm[end:].lstrip()
            if len(trail)>1 and trail[0] in {"/","·","⋅","×"} and trail[1:].lstrip()[:1].isalpha():
                continue
            if re.match(r"[A-Za-zµμÅ]+\^?[+−⁻-][0-9¹²³⁴⁵⁶⁷⁸⁹]",trail):
                continue
        count += 1
        if count <= 8:
            matches.append([index[pos], index[end - 1] + 1])
    result = {"verified": count == 1, "match_count": count,
              "normalization": "whitespace + explicit line-end dehyphenation"
              if join else "whitespace only"}
    if count == 1:
        lo, hi = matches[0]
        result.update(status="verified", source_quote=text[lo:hi], text_span=[lo, hi])
    elif count:
        result.update(status="ambiguous_quote", candidate_spans=matches)
    else:
        result["status"] = "quote_not_found"
    return result


def _bbox(page, entry):
    box = entry.get("bbox")
    if box is None:
        return None
    if entry.get("bbox_origin", "top-left") != "top-left" or entry.get("bbox_units", "pt") != "pt":
        raise ValueError("bbox uses unrotated top-left-origin PDF points only")
    if not isinstance(box, (list, tuple)) or len(box) != 4 or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box
    ):
        raise ValueError("bbox must be four finite numbers [x0,y0,x1,y1]")
    x0, y0, x1, y1 = box
    bounds = page.rect * page.derotation_matrix
    if not (bounds.x0 <= x0 < x1 <= bounds.x1 and bounds.y0 <= y0 < y1 <= bounds.y1):
        raise ValueError("bbox is empty or outside the unrotated visible page")
    if (x1-x0)*(y1-y0)*(200/72)**2 > 40_000_000:
        raise ValueError("PDF crop exceeds 40 million pixels at 200 dpi")
    return _pdf().Rect(box)


def _crop(page, rect, asset_dir, key):
    # Text extraction uses unrotated coordinates; get_pixmap clips the rotated
    # display coordinates. Rotate this clip, never the provenance bbox.
    clip = rect * page.rotation_matrix
    pix = page.get_pixmap(clip=clip, dpi=200, alpha=False)
    if not pix.width or not pix.height:
        raise ValueError("empty rendered crop")
    data = pix.tobytes("png")
    asset_dir.mkdir(parents=True, exist_ok=True)
    file = asset_dir / (key + ".png")
    if file.is_symlink() or not file.resolve().is_relative_to(asset_dir.resolve()):
        raise ValueError("unsafe crop output path")
    file.write_bytes(data)
    return {"file": file.name, "sha256": sha256(data).hexdigest(), "bytes": len(data),
            "width_px": pix.width, "height_px": pix.height, "dpi": 200,
            "bbox": tuple(rect), "render_clip_pt": tuple(clip),
            "coordinate_frame": _FRAME, "kind": "native_pdf_crop"}


def _text_region(text, suffix, locator):
    span = _LINES.fullmatch(locator) if locator else None
    if span:
        lines = text.splitlines(keepends=True)
        lo = int(span[1])
        hi = int(span[2] or span[1])
        if not 1 <= lo <= hi <= len(lines):
            raise ValueError("requested text line range is outside the input")
        return "".join(lines[lo-1:hi]), "document lines", sum(map(len, lines[:lo-1]))
    if suffix == ".json" and locator and locator.startswith("/"):
        value = json.loads(text)
        for part in locator[1:].split("/"):
            if re.search(r"~(?![01])", part):
                raise ValueError("invalid JSON Pointer escape")
            part = part.replace("~1", "/").replace("~0", "~")
            try:
                if isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", part):
                    value = value[int(part)]
                elif isinstance(value, dict):
                    value = value[part]
                else:
                    raise KeyError(part)
            except (KeyError, IndexError) as exc:
                raise ValueError("JSON Pointer does not resolve in original source") from exc
        return (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)), "decoded JSON Pointer", None
    return text, "document text", 0


def verify_evidence(input_root, evidence, asset_dir):
    """Verify declared PDF or UTF-8 quote/crop evidence, preserving scoped offsets.

    Input: list of {id, source, page?, quote?, locator?, bbox?, dehyphenate?}.
    An asset-only match proves the native crop's location, not quote support.
    """
    if not isinstance(evidence, list):
        raise ValueError("evidence must be a list")
    root, out = Path(input_root).resolve(), Path(asset_dir)
    entries, issues, opened = {}, [], {}
    with ExitStack() as stack:
        for item in evidence:
            key = item.get("id") if isinstance(item, dict) else None
            if (not isinstance(key, str) or not _ID.fullmatch(key)
                    or PureWindowsPath(key).is_reserved() or key.lower() in opened.get(None, set())):
                issues.append({"id": key if isinstance(key, str) else None,
                               "status": "invalid_or_duplicate_id"})
                continue
            opened.setdefault(None, set()).add(key.lower())
            name, quote, locator = item.get("source"), item.get("quote", ""), item.get("locator", "")
            rec = {"id": key, "source": name, "page": item.get("page"),
                   "quote": quote, "locator": locator, "verified": False,
                   "interpretation_verified": False}
            entries[key] = rec
            try:
                if not isinstance(quote, str) or not isinstance(locator, str):
                    raise ValueError("quote and locator must be strings")
                join = item.get("dehyphenate", False)
                if type(join) is not bool:
                    raise ValueError("dehyphenate must explicitly be true or false")
                path = _source(root, name)
                ext = path.suffix.lower()
                if ext not in {".pdf", ".md", ".txt", ".json", ".csv", ".tsv"}:
                    raise ValueError("unsupported evidence source; use PDF or UTF-8 text")
                if path not in opened:
                    data = _read(path)
                    native = (stack.enter_context(_open_pdf(data)) if ext == ".pdf"
                              else data.decode("utf-8-sig"))
                    opened[path] = (sha256(data).hexdigest(), native)
                rec["source_sha256"], native = opened[path]
                if ext == ".pdf":
                    n = item.get("page")
                    if type(n) is not int or not 1 <= n <= len(native):
                        raise ValueError("PDF page must be a physical one-based page number")
                    page = native[n-1]
                    rec["physical_location"] = _page_info(page)
                    rect = _bbox(page, item)
                    raw = page.get_text("text", clip=rect, sort=False)
                    if rect is not None:
                        rec["asset"] = _crop(page, rect, out, key)
                    rec["text_scope"] = "bbox" if rect is not None else "physical page"
                    if not quote.strip() and rect is not None:
                        rec["status"] = "asset_only"
                    elif not raw.strip():
                        is_empty = rect is None or not page.get_text("text", sort=False).strip()
                        rec["status"] = "ocr_needed" if is_empty else "no_text_in_bbox"
                    else:
                        rec.update(_quote(raw, quote, join))
                else:
                    if item.get("page") not in (None, 1) or isinstance(item.get("page"), bool) or item.get("bbox") is not None:
                        raise ValueError("UTF-8 evidence has no physical page or crop")
                    rec["page"] = None
                    raw, rec["text_scope"], offset = _text_region(native, ext, locator)
                    rec.update(_quote(raw, quote, join))
                    if offset is not None and "text_span" in rec:
                        rec["document_text_span"] = [offset + p for p in rec["text_span"]]
            except (ValueError, RuntimeError, OSError, TypeError, OverflowError) as exc:
                rec.update(status="invalid_evidence", verified=False,
                           detail=str(exc) if not isinstance(exc, OSError) else type(exc).__name__)
            if rec["status"] not in ("verified", "asset_only"):
                issues.append({"id": key, "status": rec["status"],
                               "detail": rec.get("detail", "")})
    return {"entries": entries, "issues": issues}

