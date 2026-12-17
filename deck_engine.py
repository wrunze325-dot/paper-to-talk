"""Generate real editable slides and conservatively edit existing decks."""
from copy import deepcopy
from io import BytesIO
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import unicodedata
from zipfile import ZipFile, ZIP_DEFLATED


def _open_presentation(path, Presentation):
    if path.suffix.lower() in (".pptx", ".pptm"):
        if path.suffix.lower() == ".pptm":
            raise ValueError("macro-enabled presentations are not supported")
        return Presentation(str(path))
    if path.suffix.lower() != ".potx":
        raise ValueError("base must be a real .pptx or .potx file")
    # python-pptx expects a presentation main part, not a template main part.
    # Only change the part type in memory; retain all source layouts/masters.
    buf = BytesIO()
    with ZipFile(path) as src, ZipFile(buf, "w", ZIP_DEFLATED) as dst:
        if sum(x.file_size for x in src.infolist()) > 150_000_000:
            raise ValueError("template package exceeds the 150 MB expanded limit")
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"presentationml.template.main+xml",
                    b"presentationml.presentation.main+xml",
                )
            dst.writestr(item.filename, data)
    buf.seek(0)
    return Presentation(buf)


def _placeholder_name(shape):
    if not shape.is_placeholder:
        return ""
    kind = shape.placeholder_format.type
    return getattr(kind, "name", str(kind).split()[0])


def _body_slots(shapes):
    return [s for s in shapes if s.has_text_frame and _placeholder_name(s)
            in {"BODY", "OBJECT", "VERTICAL_BODY", "VERTICAL_OBJECT", "SUBTITLE"}]


def _layout(prs, selector):
    layouts = [layout for master in prs.slide_masters for layout in master.slide_layouts]
    if selector is None:
        for layout in layouts:
            titles = [s for s in layout.placeholders if _placeholder_name(s)
                      in {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}]
            if titles and len(_body_slots(layout.placeholders)) == 1 and all(
                    _placeholder_name(s) != "SUBTITLE" for s in _body_slots(layout.placeholders)):
                return layout
        return next((x for x in layouts if _body_slots(x.placeholders)), layouts[0])
    if isinstance(selector, int) and not isinstance(selector, bool):
        if 0 <= selector < len(layouts):
            return layouts[selector]
        raise ValueError("layout index is out of range")
    matches = [x for x in layouts if x.name == selector]
    if len(matches) != 1:
        raise ValueError("layout name must match one actual layout; use its index if ambiguous")
    return matches[0]


def _selected_shape(slide, selector):
    matches = [s for s in slide.shapes if s.has_text_frame and (
        s.shape_id == selector if type(selector) is int else s.name == selector)]
    if len(matches) != 1:
        raise ValueError(f"text shape selector {selector!r} must match one editable shape")
    return matches[0]


def _lines(value, field):
    if isinstance(value, str):
        return value.splitlines() or [""]
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return [line for item in value for line in (item.splitlines() or [""])]
    raise ValueError(f"{field} must be text or a list of text lines")


def _set_lines(frame, lines, qn):
    old = list(frame.paragraphs)
    for i, text in enumerate(lines or [""]):
        if i < len(old):
            para, donor = old[i], old[i]
        else:
            para, donor = frame.add_paragraph(), old[-1]
            props = donor._p.find(qn("a:pPr"))
            if props is not None:
                para._p.insert(0, deepcopy(props))
        rp = donor.runs[0]._r.find(qn("a:rPr")) if donor.runs else None
        rp = deepcopy(rp) if rp is not None else None
        para.clear()  # Keeps paragraph style, indentation and level.
        if text:
            run = para.add_run()
            run.text = text
            if rp is not None:
                run._r.insert(0, rp)
    for para in old[max(1, len(lines)):]:
        para._p.getparent().remove(para._p)


def _new_box(slide, bounds, pts, qn, lines):
    from pptx.util import Pt
    shape = slide.shapes.add_textbox(*(int(x) for x in bounds))
    shape.text_frame.word_wrap = True
    _set_lines(shape.text_frame, lines, qn)
    for p in shape.text_frame.paragraphs:
        p.font.size = Pt(pts)
    return shape


def _overflow(shape, default_size, qn):
    # This is a conservative layout estimate, not a render claim.
    if shape is None or not shape.has_text_frame:
        return False
    frame = shape.text_frame
    try:
        width = (shape.width - (frame.margin_left or 0) -
                 (frame.margin_right or 0)) / 12700
        height = (shape.height - (frame.margin_top or 0) -
                  (frame.margin_bottom or 0)) / 12700
    except TypeError:
        return False  # Undefined inherited bounds cannot be estimated.
    total = 0
    for p in frame.paragraphs:
        if not p.text:
            continue
        # Reading the high-level font properties can insert formatting nodes.
        # Inspect the XML directly so an untouched edit slot stays untouched.
        ppr = p._p.find(qn("a:pPr"))
        default = ppr.find(qn("a:defRPr")) if ppr is not None else None
        rp = [r._r.find(qn("a:rPr")) for r in p.runs]
        sizes = [int(x.get("sz"))/100 for x in [default, *rp]
                 if x is not None and (x.get("sz") or "").isdigit()]
        size = max(sizes or [default_size])
        units = sum(1 if unicodedata.east_asian_width(c) in "WF" else .53
                    for c in p.text)
        if width <= 0 or (frame.word_wrap is False and units*size > width):
            return True
        total += max(1, -(-units*size//width)) * 1.18 * size
        for space in (p.space_before, p.space_after):
            if space is not None:
                total += space.pt
    return total > height


def _fit_picture(slide, path, bounds):
    from pptx.parts.image import Image
    pixel_w, pixel_h = Image.from_file(str(path)).size
    x, y, w, h = bounds
    scale = min(w / pixel_w, h / pixel_h)
    ww, hh = max(1, int(pixel_w*scale)), max(1, int(pixel_h*scale))
    slide.shapes.add_picture(str(path), int(x + (w-ww)/2), int(y + (h-hh)/2),
                             width=ww, height=hh)


def _figures(slide, figs, body, mode, W, H, qn, warnings):
    if not figs:
        return 0
    if not isinstance(figs, list) or any(not isinstance(x, dict) for x in figs):
        raise ValueError("figures must be a list of path/caption objects")
    # Never silently cover existing content while editing.
    vacant = [s for s in slide.placeholders if _placeholder_name(s) == "PICTURE"
              and s._element.tag.endswith("}sp")]
    if mode == "edit" and len(vacant) < len(figs):
        warnings.append("Edit has insufficient vacant picture placeholders; no figures added.")
        return 0
    if len(vacant) >= len(figs):
        areas = [(s.left, s.top, s.width, s.height) for s in vacant[:len(figs)]]
    elif (body is not None and body.width is not None and
          body.height is not None and body.width >= .55*W and len(figs) <= 3):
        x, y, w, h = body.left, body.top, body.width, body.height
        body.width = int(.51*w)
        area_h = h/len(figs)
        areas = [(x+.55*w, y+i*area_h, .45*w, .94*area_h)
                 for i in range(len(figs))]
        if mode == "template":
            warnings.append("Layout had no picture slot; narrowed its new text placeholder to reserve figure space.")
    else:
        warnings.append("No suitable non-overlapping layout space for requested figures.")
        return 0
    count = 0
    for fig, (x, y, w, h) in zip(figs, areas):
        caption = fig.get("caption", "")
        if not isinstance(caption, str):
            raise ValueError("figure caption must be text")
        cap_h = min(h*.25, .52*914400) if caption else 0
        try:
            path = Path(fig["path"]).resolve(strict=True)
            if not path.is_file():
                raise ValueError("not a file")
            _fit_picture(slide, path, (x, y, w, h-cap_h))
        except (KeyError, OSError, ValueError, TypeError) as e:
            warnings.append(f"Figure {count+1} could not be embedded ({type(e).__name__}).")
            continue
        count += 1
        if caption:
            shape = _new_box(slide, (x, y+h-cap_h, w, cap_h), 11, qn, [caption])
            if _overflow(shape, 11, qn):
                warnings.append(f"Figure {count} caption may overflow; inspect its rendered page.")
    return count


def build_deck(plan, base_path, out_path):
    """Return JSON-ready findings and write an actual stand-alone PPTX.

    Layout index is zero-based across actual masters. Edit slide index is
    one-based. Explicit title_shape/body_shape select by shape ID or name.
    Only specified edit fields are changed; the base file is never written.
    """
    try:
        from pptx import Presentation
        from pptx.oxml.ns import qn
        from pptx.util import Inches
    except ImportError as e:
        raise RuntimeError("python-pptx is required; install from the declared requirements") from e
    mode = plan.get("mode", "new")
    if mode not in ("new", "template", "edit"):
        raise ValueError("mode must be new, template, or edit")
    slides = plan.get("slides")
    if not isinstance(slides, list) or not slides or any(not isinstance(s, dict) for s in slides):
        raise ValueError("provide a nonempty list of slide objects")
    base = Path(base_path).resolve(strict=True) if base_path is not None else None
    out = Path(out_path).resolve()
    if out.suffix.lower() != ".pptx":
        raise ValueError("output must have a .pptx suffix")
    if (mode == "new") != (base is None):
        raise ValueError("template/edit require the actual base; new requires no base")
    if base is not None and out == base:
        raise ValueError("output must be separate from the supplied presentation")
    prs = Presentation() if base is None else _open_presentation(base, Presentation)
    if base is None:
        prs.slide_width, prs.slide_height = Inches(13.333333), Inches(7.5)
    W, H = prs.slide_width, prs.slide_height
    if not W or not H:
        raise ValueError("the deck has no valid canvas")
    if mode == "template" and not plan.get("retain_template_slides", False):
        for ref in list(prs.slides._sldIdLst):
            prs.part.drop_rel(ref.rId)
            prs.slides._sldIdLst.remove(ref)

    details, warnings, indices = [], [], set()
    for j, spec in enumerate(slides, 1):
        findings, blocked = [], False
        if mode == "edit":
            index = spec.get("index")
            if type(index) is not int or not 1 <= index <= len(prs.slides) or index in indices:
                raise ValueError("edit indices must be unique existing one-based slide numbers")
            indices.add(index)
            slide = prs.slides[index-1]
            if spec.get("layout") is not None:
                raise ValueError("edit cannot change the layout of an existing slide")
        else:
            slide = prs.slides.add_slide(_layout(prs, spec.get("layout")))
            index = len(prs.slides)

        title = (_selected_shape(slide,spec["title_shape"]) if "title_shape" in spec
                 else slide.shapes.title)
        candidates = [x for x in _body_slots(slide.shapes) if x is not title]
        body = (_selected_shape(slide,spec["body_shape"]) if "body_shape" in spec
                else (candidates[0] if len(candidates) == 1 or
                      (mode != "edit" and candidates) else None))
        if title is not None and body is not None and title.shape_id == body.shape_id:
            raise ValueError("title and body cannot select the same shape")

        if "title" in spec or mode != "edit":
            lines = _lines(spec.get("title", ""), "title")
            if title is None:
                if mode == "edit":
                    findings.append("No uniquely identified title slot; title left unchanged.")
                    blocked = True
                else:
                    title = _new_box(slide, (.06*W,.045*H,.88*W,.13*H), 29, qn, lines)
                    findings.append("Layout lacked a title placeholder; added editable title text.")
            else:
                _set_lines(title.text_frame, lines, qn)
                if mode == "new":
                    title.left, title.top = int(.06*W), int(.045*H)
                    title.width, title.height = int(.88*W), int(.14*H)
        if "bullets" in spec or mode != "edit":
            lines = _lines(spec.get("bullets", []), "bullets")
            if body is None:
                if mode == "edit":
                    findings.append("No unique body placeholder; set body_shape explicitly. Body left unchanged.")
                    blocked = True
                else:
                    body = _new_box(slide, (.085*W,.22*H,.83*W,.67*H), 22, qn, lines)
                    findings.append("Layout lacked a body placeholder; added editable body text.")
            else:
                _set_lines(body.text_frame, lines, qn)
                if mode == "new":
                    body.left, body.top = int(.085*W), int(.22*H)
                    body.width, body.height = int(.83*W), int(.67*H)

        count = _figures(slide, spec.get("figures", []), body, mode, W, H, qn, findings)
        if "figures" in spec and count < len(spec["figures"]):
            blocked = True
        for label, shape, pts in (("Title",title,32),("Body",body,22)):
            if _overflow(shape, pts, qn):
                findings.append(f"{label} may overflow; inspect the rendered slide.")
        cited = _lines(spec.get("citations", []), "citations")
        if "notes" in spec or cited:
            notes = slide.notes_slide.notes_text_frame
            if notes is None:
                findings.append("The source notes master has no editable notes body.")
                blocked = True
            else:
                references = ["Sources:", *cited] if cited else []
                if "notes" in spec:
                    _set_lines(notes, _lines(spec["notes"],"notes") + references, qn)
                elif notes.text:
                    for line in references:
                        notes.add_paragraph().text = line
                else:
                    _set_lines(notes, references, qn)
        entry = {"id":spec.get("id", str(j)), "index":index,
                 "layout":slide.slide_layout.name, "figures_embedded":count,
                 "evidence":spec.get("evidence", []),
                 "status":"partial" if blocked else "complete", "warnings":findings}
        details.append(entry)
        warnings.extend(f"Slide {index}: {w}" for w in findings)

    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=out.parent, suffix=".pptx", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        prs.save(str(temp_path))
        os.replace(temp_path, out)
    finally:
        temp_path.unlink(missing_ok=True)
    return {"mode":mode,"output":str(out),"slide_count":len(prs.slides),
            "canvas_inches":[round(W/914400,6), round(H/914400,6)],
            "status":"partial" if any(x["status"]=="partial" for x in details) else "complete",
            "slides":details,"warnings":warnings,
            "limits":["Overflow checks are estimates and do not substitute for rendering.",
                      "Edited text preserves paragraph and first-run style, not every inline emphasis."]}
