---
name: paper-to-editable-evidence-deck
description: Turn the actual research paper and supplied presentation template or starting deck into a traceable, editable academic slide deck with separately written notes and a real render.
---

# Paper to editable academic presentation

Use this on the real case, not a guessed paper or a prepared answer. Create
the deliverables under /app/output, with working files under /app/work.

## 1. Anchor the narrative in the full paper

Read the case and the actual task first; preserve audience, duration, slide
limit/exact count, template/edit mode, paper identity and original result
schema. Run `python /skills/weekly-skill/run.py inspect --case /input/case.json`.
For each actual paper, use `python /skills/weekly-skill/run.py pdf /input/ACTUAL.pdf --index`; use `--pages 2,4-6` for focused excerpts;
inspect relevant pages and full methods/results/limitations, not just abstract.
When text is missing, use actual available OCR/render tools, record that
provenance, and don't guess unreadable data. For a non-PDF input inspect the
actual text, image or data and select a verifiable location.

Plan one defensible takeaway per slide, ordered question → design/conditions
→ evidence → limitation/interpretation → close (adapt to the real count).
Separate prior work, schematic, simulated vs measured results, subgroup vs
overall conditions, and pilot vs confirmatory data. If abstract/table numbers
conflict, locate both and preserve their population/metric definitions; state
unresolved conflict if the paper doesn't explain it. Don't add causality to
an association, infer units, move error bars to another statistic, invent
sample size, or recompute unreported significance. Avoid overstuffing and use
source graphics only when evidence supports them.

## 2. Link propositions to evidence

Write the case-specific JSON plan in /app/work/deck-plan.json. See README.
For each key claim put a short, verbatim source quote and **physical PDF page
number** plus figure/table/section locator in the evidence entry. Link each
slide to the entries it really uses. Use a bounding box in physical PDF page
points for a faithful source figure crop; include original caption/units
and label OCR, image-only evidence, or ambiguity. For numbered claims, quote the
actual sentence or caption with its exact quantities and units. Treat
numerical mismatches as unresolved, never as zero or successful extraction.
Notes should explain what to say, evidence boundaries, and transitions, not
repeat bullets; use seconds per slide to fit the stated talk duration.

## 3. Use actual supplied presentation artifacts

Choose new only when no actual template or starting deck is required; choose
template for the real master/layout-based template, and edit for the supplied
starting PPTX. Inspect its actual layouts, master, margins, footers and
placeholders; use an explicit layout or targeted editable shape if appropriate.
Do not substitute a visually similar new deck for an edit. Keep untouched
slides, layers, notes, themes and relationships. Keep content editable: native
text, layouts and shapes; existing original figures/formulas may legitimately
remain images, so distinguish those from flattened slides.

```sh
python /skills/weekly-skill/run.py build --case /input/case.json --plan /app/work/deck-plan.json --out /app/output
python /skills/weekly-skill/run.py verify --out /app/output
```

## 4. Reopen, check, and deliver

Check result.json, contract_check.json, slides.json and evidence.json. The
engine creates editable deck.pptx and runs a real Office renderer to obtain
deck.pdf and per-slide PNGs when these tools are available. Open/re-render the
actual output with the official runtime renderer if the builtin adapter can't
invoke it; do not make image placeholders or substitute paper pages for slide
renders. Verify each preview for clipping, overlaps, titles, layout/footer,
font substitution and glyphs. Reopen the deck and check actual slide count,
editable text, speaker notes, template preservation and that unedited items
are untouched. Fix crowding by shortening or restructuring, not illegible
type. Retry in a new empty staging directory and copy only accepted artifacts
to /app/output. Record the real backend, source/template identity, unresolved
limitations and changes.

Bind every original output_contract field to its actual value or artifacts through
result_fields; use $artifact for file paths. Preserve actual case_id.
If case expects different filenames or editing features, use available
native tools on the real artifact and document actual limits. Report missing
materials, unverified evidence, unsupported format, and failed rendering
separately. Save an early partial result and improve; do not use a fake complete
result, guessed field, or fake source. No runtime network necessary.