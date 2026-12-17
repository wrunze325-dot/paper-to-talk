# Evidence-linked academic slides

A case-bound paper-to-PPT Skill. It reads actual source locations, checks
short quotations, builds or edits a native PowerPoint deck, renders it with
an actual Office backend, and seals a byte-level output manifest. Source
matching checks are necessary but not proof of correct scientific inference
or good story; inspect the paper and actual previews.

## Runtime

Python 3.10+, python-pptx 1.0.2, PyMuPDF, Pillow (via python-pptx); jsonschema
when an actual JSON Schema is provided. Detects LibreOffice from PATH or SOFFICE
and Windows PowerPoint through its automation interface. Platform-provided
PDF/OCR/Office tools may be used explicitly when the local wrapper cannot reach
them; no fake rendering fallback. Use installed tools, do not fetch paper
answers. If the renderer or compatible font is unavailable, report partial
delivery and verify what actually rendered.

`run.py inspect --case /input/case.json` lists actual materials and the supplied
contract. `run.py pdf /input/FILE.pdf` indexes the extracted real PDF with
one-based physical pages. Need source attribution even if printed pages differ.
PDF crop coordinates are points; see evidence.py for rotation/frame semantics.
No OCR text means unresolved, not empty proof.

Plan fields (case-specific): mode is new/template/edit; template or deck is an
actual input-relative path. Include audience and duration_seconds/slide_count
when available; actual case values take priority. slides have id, title,
bullets (short strings), notes, evidence IDs; optional seconds and layout
(0-based across actual masters, or exact layout name). Edits use 1-based
index, explicit title_shape/body_shape if needed, and preserve unselected
shapes and slides. Evidence fields: id, source, page, quote, locator; optional
bbox for a real PDF crop. File outputs can use result_fields, e.g.
`{"presentation":{"$artifact":"deck.pptx"},"evidence_map":{"$from":"slides"}}`.
Use actual contract keys/types rather than this example's names. Protected
case_id/status reflect execution. status_values maps to case-specific literals.

Build in a fresh output directory. Run `python run.py verify --out /app/output`
to catch changed/missing hashes. The machine checks do not validate unsupported
scientific inferences or certify legibility: inspect actual PDF/PNG at slide size.
This is a generator/operator aid, not an autonomous reader or a replacement for
the paper and requirements.

## Small synthetic example

The minimal command and text plan in example are fictional only, not formal
test cases. To run after installing the listed dependencies and a renderer:

```sh
python run.py build --case example/case.json --plan example/plan.json --out demo-output
python run.py verify --out demo-output
```

The output demonstrates a native one-slide deck, a separate speaker note, a
literal source-text anchor, and a manifest. Running without a real renderer is
reported as partial rather than passing with a fake PDF.
For long PDFs, use `pdf FILE --index` and then `pdf FILE --pages 2,4-6` rather than paste every page into a single model response. A preserved, unedited slide is listed in preserved_slides as inherited, not re-certified against the paper.
