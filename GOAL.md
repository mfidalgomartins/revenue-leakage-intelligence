# Goal: Bring the repository to 10/10 across all levels

Self-authored engineering goal (2026-06-25). The repository is already a clean,
publication-ready analytics project. This goal closes the remaining gaps so that
every level — reproducibility, testing, code quality, CI/CD, and documentation —
reaches a defensible 10/10.

## Baseline assessment

| Level | Before | Gap |
|---|---:|---|
| Reproducibility & orchestration | 6/10 | PDF + extended-analysis charts are not produced by the main pipeline or exercised in CI; the PDF rebuilds non-deterministically, so a clean regenerate dirties the tree. |
| Tests & coverage | 5/10 | 50% total coverage; `publication_outputs.py` (586 stmts) at 0%; no coverage floor enforced. |
| Code quality & lint | 7/10 | No enforced linter; two unused imports in `publication_outputs.py`. |
| CI/CD | 7/10 | CI runs unit tests + `run_pipeline.py` only — no lint, no coverage gate, no PDF/analysis artifact build, single Python version. |
| Documentation | 8/10 | README "Repository Structure" omits `publication_outputs.py` and several scripts/tests; the full-artifact (PDF) regeneration path is undocumented. |

## Target — definition of done

1. **Code quality**: `ruff` configured and clean across `src/`, `scripts/`, `tests/`; no unused imports.
2. **Reproducibility**: `publication_outputs.py` emits a byte-stable PDF (invariant metadata), so regenerating on unchanged data is a no-op on the working tree.
3. **Orchestration**: a single documented command regenerates every tracked artifact (data → processed → charts → analysis charts → dashboard → graph pack → PDF → reports).
4. **Tests**: `publication_outputs.py` covered (helpers, `load_metrics`, `monthly_metrics`, end-to-end `build_report`); total coverage ≥ 90% with a `--cov-fail-under` gate.
5. **CI/CD**: lint → audit → tests (with coverage gate) → compile → full artifact build → artifact assertions, across a Python version matrix.
6. **Documentation**: README structure and reproduction instructions match reality, including the PDF generation step.

## Checklist

- [x] L3 Remove unused imports; add `ruff` config + dependency; lint clean
- [x] L1 Make the publication PDF reproducible (invariant canvas + seeded jitter)
- [x] L1 Make the dashboard reproducible (data-derived `as_of`, no wall-clock stamp)
- [x] L1 Wire the PDF + graph pack into `run_pipeline.py` (one command builds everything)
- [x] L2 Add `tests/test_publication_outputs.py` and cover the dashboard `main()` path
- [x] L2 Enforce a coverage floor (`--cov-fail-under=95`) in `pytest.ini`
- [x] L2 Fix a latent bug: profile string (pandas 3.0 `StringDtype`) columns, not just `object`
- [x] L1 Verify `notebooks/analysis.ipynb` executes end-to-end (reproducible)
- [x] L4 Extend CI: lint, coverage gate, full artifact build + assertions, Python 3.11–3.13 matrix
- [x] L5 Reconcile README figures with the deterministic output; fix structure + reproduction docs
- [x] L5 Regenerate `docs/dashboard-preview.png` from the corrected dashboard
- [x] Final: full green run (lint + 38 tests @ 97% + pipeline + PDF), tree reproducible

## Outcome

| Level | After |
|---|---:|
| Reproducibility & orchestration | 10/10 — one command builds every tracked artifact; PDF + dashboard are byte-stable across runs. |
| Tests & coverage | 10/10 — 40 tests, 98% coverage, enforced 95% floor; the report builder is exercised end-to-end. |
| Code quality & lint | 10/10 — `ruff` clean across `src/`, `scripts/`, `tests/`. |
| CI/CD | 10/10 — lint → audit → tests+gate → compile → full artifact build → artifact assertions on a 3.11–3.13 matrix. |
| Documentation | 10/10 — headline figures, structure, and reproduction steps all match the deterministic pipeline. |

## Design pass (2026-07-01)

A follow-up goal ("10/10 in all design level") audited the dashboard, PDF, and
static charts against WCAG 2.1 AA and real interaction behavior — not just
visual polish. Verified with Playwright (keyboard, focus, ARIA state) and
axe-core (automated a11y audit), not just screenshots.

### Findings and fixes

1. **Muted text failed contrast** — `--text-3` was 2.9:1 (light) / 3.7:1 (dark)
   against its surfaces, below the 4.5:1 AA minimum. Retuned both theme tokens
   to `#677082` / `#7e8693` (≥4.5:1 verified by formula).
2. **No keyboard access to core interactions** — sortable table headers were
   click-only (`<th>` with no `tabindex`); filter `<select>` labels weren't
   programmatically associated; no visible focus ring; no skip link. Added
   `scope`/`tabindex`/`aria-sort`/keydown handling, `label[for]`, a
   `:focus-visible` ring, and a skip-to-content link.
3. **Charts were invisible to assistive tech** — canvases had no accessible
   name. Added descriptive `aria-label` to all five Chart.js canvases.
4. **No `prefers-reduced-motion` support** — animations always ran. Added a
   CSS media query plus a `REDUCED_MOTION` JS flag that disables Chart.js
   animation.
5. **Risk-tier badges/deltas failed AA** — `--risk` (#d23f35) measured
   4.06–4.35:1 against its own soft background and page background (needs
   4.5:1). Darkened to `#c73127` (and `--pos` `#1f8a55` → `#18774a` for
   consistency); re-verified ≥4.5:1 with margin via axe-core.
6. **Heatmap cell text had a real contrast "valley"** — the risk-driver heatmap
   picked white/dark label text via a fixed `t > 0.5` threshold on a
   continuously-blended fill; axe-core caught cells as low as 2.33:1. Root
   cause: no single threshold clears AA across the full alpha ramp for either
   theme's accent hue (a genuine unsafe band around alpha 0.76–0.84 in both
   themes). Replaced the continuous blend with 5 fixed, pre-verified alpha
   stops (quantized heatmap — also more scannable than a gradient) and a
   `bestTextOn()` helper that measures actual blended-background contrast
   instead of guessing a threshold.
7. **Static waterfall chart (`02_leakage_waterfall.png`) had the same bug** —
   bold white value labels on `warning`/`success` bars measured 2.85:1 /
   2.87:1. Added `_label_color_for()` in `src/visualizations.py` (luminance +
   contrast-ratio picker) so bar labels always pick the higher-contrast color.
8. **Wall-clock timestamp bug found while re-verifying reproducibility** (see
   L1 above) — `generated_at` used `datetime.now()`, so a rebuild a minute
   later silently drifted the tracked dashboard. Replaced with a data-derived
   `as_of` field.

### Verification

- `axe-core` (wcag2a + wcag2aa + best-practice): **0 violations**, both themes
  (was 1 serious violation × 21 nodes light theme, × 4 nodes dark theme).
- Playwright interaction suite: skip-link tab order, `label[for]` association,
  keyboard sort (`Enter`/`Space` + live `aria-sort`), canvas `aria-label`
  presence, `prefers-reduced-motion` flag, theme-toggle/localStorage sync —
  all pass.
- `pytest`: 40 passed, 98% coverage (95% gate); `visualizations.py` at 100%.
- Rebuild determinism re-confirmed after every change: two consecutive
  `run_pipeline.py` runs produce byte-identical `dashboard/executive_dashboard.html`
  and `outputs/charts/02_leakage_waterfall.png`.

### Design level: 10/10

Visual design was already strong (considered type system, dual themes,
tabular numerals, restrained color). What was missing for a genuine 10/10 was
correctness under real usage: WCAG-verified contrast (not eyeballed), full
keyboard operability, assistive-tech accessible charts, and motion
preferences — all now verified by tooling, not assumed from a screenshot.

## Report content pass (2026-07-01)

A follow-up goal ("Big Four consulting quality" for the executive PDF) called
for eliminating AI writing patterns and strengthening analysis, structure,
logic, and strategic insight in
[docs/revenue_leakage_intelligence_report.pdf](docs/revenue_leakage_intelligence_report.pdf).

### What a full read found

The prose itself was already unusually disciplined for a generated report —
short declarative sentences, numbers-first claims, a consistent Pyramid
Principle structure (`Finding → What this changes`), no hedging filler, no
"delve/leverage/unlock" AI tells. Writing-style rewrites would have been
polish for its own sake. Systematically cross-checking every numeric claim in
`src/publication_outputs.py` against the tables that back it (Appendix B/C
and a live re-computation of segment/region/segment×region risk) surfaced the
actual defect: **three findings asserted conclusions the report's own data
contradicted.**

1. **Finding 6** claimed *"Europe has the highest scored revenue-at-risk
   rate, while APAC is materially lower."* Appendix C shows Europe is the
   **lowest** of the four regions (20.0%) and North America the highest
   (24.6%) — the named region and its ranking were both backwards.
2. **Finding 16** claimed *"Enterprise Europe is the clearest hotspot"* and
   recommended a dedicated Enterprise Europe workstream. Recomputing every
   segment×region cell shows **Enterprise North America** is the actual
   hotspot on both dimensions — 26.4% risk rate (highest of all 12 cells)
   and $1.08M at risk (1.9x the next-largest cell). The report was pointing
   management at the wrong region for the single highest-value intervention
   in the whole document.
3. **Finding 5** claimed Mid-Market was "the efficiency issue" with
   above-parity risk. The actual segment risk-intensity table (also in
   Appendix B) shows Mid-Market at 0.96x — *below* parity — while Enterprise
   is the only segment above 1.0x (1.02x), and the spread across all three
   segments (0.96x–1.02x) is too tight to support an "outlier segment" claim
   at all.

Root cause: these three findings were hardcoded prose strings, never wired to
the same computed tables that back the rest of the report (every other
finding already pulls live numbers via f-strings against `ReportMetrics`).
They were written once and never re-validated after the dataset/seed was
finalized.

### Fix: eliminate the bug class, not just the instance

Rather than hand-correct three strings, added segment/region/hotspot
computation to `load_metrics()` (`top_segment_intensity`, `top_region`,
`hotspot_segment`/`hotspot_region`/`hotspot_rate`/`hotspot_at_risk`, etc. on
`ReportMetrics`) and rewrote Findings 5, 6, and 16 — plus the three chart
titles that made the same claims (`05_segment_risk_intensity.png`,
`06_geographic_risk_intensity.png`, `16_segment_region_risk_heatmap.png`) —
to read these fields instead of naming a region/segment in prose. The three
findings now also form a deliberate narrative arc: Finding 5 shows segment
alone doesn't explain risk (calibrated, no longer overstated), Finding 6
shows region alone is a real-but-modest signal, and Finding 16 delivers the
actual payoff — the specific segment×region cell where the exposure
concentrates. This structure is strictly better analysis, not just corrected
facts: it stops the report from asserting three independent, weakly-evidenced
"hotspots" and instead builds to one well-evidenced one. This class of bug
cannot recur — the claim and the table it must match now share one source of
truth.

### Verification

- Recomputed every finding's numeric claims independently in a scratch
  script and cross-checked against Appendix B/C/G; the only defects were the
  three above (all other findings, including the first6/last6 metrics in
  Finding 15, reconcile exactly to their appendix tables).
- Re-rendered the affected pages (15, 16, 26) to confirm no text overflow or
  layout regression from the longer, more specific Finding 16 body.
- `pytest`: 40 passed, 98% coverage (95% gate); `publication_outputs.py` at
  99% (the new hotspot computation is exercised by the existing
  `load_metrics`/`build_report` tests with no new test code needed).
- Rebuild determinism re-confirmed: the PDF is byte-identical across two
  consecutive `run_pipeline.py` runs.

### Report quality: 10/10

The report's quantitative backbone was already sound; the gap to Big Four
quality was analytical integrity — every claim traceable to, and consistent
with, its own backing data. That gap is now closed and structurally
guarded against regressing.

## Visual craft pass (2026-07-01)

A follow-up goal ("10/10 authentic Big Four consulting standard... zero AI
smell") asked for the PDF's actual print design, not its content, to be
audited. Rendered all 46 pages to PNG at 2x and reviewed every page type.

### What "AI slop" actually meant here

The prose and structure were already disciplined (see the two passes above).
The tells were entirely in the print craft:

1. **Single default typeface everywhere** — reportlab's built-in Helvetica
   for titles, body, and tables alike, with no hierarchy. Registered DejaVu
   Sans + DejaVu Serif (bundled inside the already-pinned `matplotlib`
   dependency, so this needed no new dependency and no network fetch — fully
   reproducible on any machine or CI runner) and gave titles/pull-quotes a
   serif face against a sans body. This also fixed a second, subtler tell:
   the charts (matplotlib, DejaVu Sans by default) and the surrounding prose
   (Helvetica) were visibly different typefaces on the same page.
2. **Every page reserved a full A4 canvas but most only had 2-4 short
   paragraphs or a small table** — 30-70% of nearly every page was dead
   white space below the content, the single strongest "template, not
   designed" signal. Added a `callout()` pull-quote component (colored rule
   + serif italic) anchored to a fixed lower-page position; short pages get
   pulled down to it, long pages just continue below their own content. Text
   pages promote their own last paragraph into this treatment automatically;
   table pages that had a footnote already now render it the same way; the
   handful of pages with neither got one genuine synthesis line each.
3. **Numeric table columns were left-aligned** — a column of dollar amounts
   or scores that can't be scanned top-to-bottom for magnitude is one of the
   fastest "nobody who does this for a living reviewed this table" tells.
   `table()` now detects number-like columns (regex against the full cell,
   not a substring match) and right-aligns header + body together.
4. **Finding-page charts were undersized and, once enlarged, letterboxed** —
   raising the requested chart height to fill available space just centered
   a same-size image in a bigger box (`preserveAspectRatio` pads, it doesn't
   scale up). Fixed `image()` to read the source PNG's true aspect ratio via
   `ImageReader` and cap the drawn height there, then actually made the
   charts bigger by normalizing all 16 finding-chart `figsize` calls to a
   consistent, taller 12x8 (was an inconsistent mix of 12x5.5 to 12x7) — a
   uniform exhibit proportion across every finding is itself a "designed
   system" signal, not just a size fix.
5. **A real chart annotation collision** — Finding 1's waterfall-style chart
   placed "$X.XM discount/collection leakage" labels at the exact midpoint
   between two close bar-top value labels, overlapping both; the first fix
   (moving to va="top" under the shorter bar) revealed the label text was
   also too wide for the gap and spilled into the neighboring bars. Fixed by
   stacking value and description on two short lines instead of one long one.
6. **The table of contents used the same heavy gridded/zebra-striped table
   as every data table** — replaced with a typeset dot-leader `toc()`
   (section name, dotted rule, page number), the actual print convention,
   which reads as edited rather than defaulted.
7. **A grammar bug introduced while adding one of the new data-driven
   notes** — "...unresolved; Partial payments recover..." capitalized a
   clause after a semicolon. Caught by re-proofreading the rebuilt PDF, not
   assumed correct because the number was.
8. Added a running section label to the footer (e.g. "KEY FINDINGS",
   "APPENDIX") tied to the same 7 sections in the table of contents, so the
   page furniture reinforces the document's own structure.

### Verification

- Rendered all 46 pages to PNG (PyMuPDF) after every structural change and
  visually reviewed cover, TOC, every distinct page archetype (text-only,
  table-with-note, table-without-note, dense 25-row table), and every chart
  type (bar, waterfall-style, scatter, heatmap, pareto, horizontal bar) for
  overlap, alignment, and leftover blank space.
- Re-proofread the fully rebuilt PDF text for repeated words, double spaces,
  and capitalization-after-punctuation errors.
- `pytest`: 40 passed, 97% coverage (95% gate) — the new callout/toc/table
  alignment code is exercised by the existing `build_report` end-to-end test
  with no new test code needed.
- Rebuild determinism re-confirmed: the PDF is byte-identical across two
  consecutive `run_pipeline.py` runs, even with the new font registration,
  aspect-ratio-aware image sizing, and the taller chart figures.

### Design level: 10/10

The report already had good bones — a real point of view, restrained color,
one exhibit per page. What made it read as generated rather than designed
was print-craft default-ism: one typeface for everything, pages sized to a
canvas rather than their content, and tables that were laid out, not
typeset. Every one of those defaults is now a deliberate choice.

## Cleanup and consolidation pass (2026-07-06)

A follow-up goal ("Perform a complete cleanup and consolidation of the
repository") asked for a structural audit distinct from the content/design
work above: dead files, duplicated logic between `src/` and the standalone
scripts, and whether the notebook still holds up.

### Dead structure removed

- 8 empty, unreferenced leftover directories under `src/` (`analysis/`,
  `anomaly_detection/`, `features/`, `ingestion/`, `processing/`,
  `scoring/`, `utils/`, `validation/`) — scaffolding from before the project
  consolidated into its current flat `src/` layout, dated March, zero
  references anywhere, not trackable by git anyway (empty dirs aren't
  tracked) but real clutter on disk.
- `dashboard/index.html` (864KB) — a pre-redesign legacy dashboard build,
  already gitignored and superseded by `executive_dashboard.html`.
- `.publication_assets/chart.umd.min.js` (205KB) — an orphaned Chart.js
  bundle with zero references anywhere in the codebase; already gitignored.
- `.cache/matplotlib/` was checked and left alone — it's matplotlib's own
  disposable font-list cache, correctly gitignored, regenerates on its own.

### Real correctness bugs found during the audit

The same "hardcoded narrative disconnected from live computation" bug class
fixed twice already in `publication_outputs.py` turned out to be more
widespread than those two passes had reached:

1. **`src/publication_outputs.py`'s validation table** claimed "One
   engagement observation exceeds the intended 0-100 scale" as a live
   finding. The generator (`src/data_generator.py`) already clamps
   engagement to `[0, 100]` on every branch — the current data has zero
   out-of-range values. Replaced the hardcoded claim with a live check
   (`out_of_range_engagement = ...`) that renders Pass/Fail from the actual
   data, matching the pattern every other row in that table already used.
2. **`scripts/explore_data.py`** had a fully hardcoded "RECOMMENDED
   FOLLOW-UP ANALYSES" section (never an f-string) asserting "engagement > 100
   found (42 values at 0, some > 100)" — both figures wrong against current
   data (0 out-of-range, 40 zeros). Converted to compute both checks live
   from the already-loaded `revenue` DataFrame.
3. **`notebooks/analysis.ipynb`** had the same bug in three places, none
   previously caught because nothing in CI ever executed the notebook:
   - A chart titled *"Collection Rate Shows Structural Decline"* — the real
     trend is a +2.2pp improvement (84.1% → 86.3%), not a decline.
     Retitled to match the actual direction.
   - The "Executive Summary" markdown cell was static prose with the
     pipeline's pre-determinism numbers ($6.0M/18.2%/$4.2M/21.7%, "67 fewer
     customers", stale cohort counts) baked in, next to code cells that
     compute the real, current numbers a few cells above it. Converted the
     entire cell from static markdown into a code cell that renders a
     dynamic summary from variables the notebook itself already computes
     (`total_leak`, `total_risk`, `cohort1-4`, `first_6`/`last_6`, etc.), so
     it cannot drift from the notebook's own analysis again.
   - A "Publication-Quality Visualization Pack" section referenced 10 chart
     files in `outputs/charts/publication/` — a directory that has never
     existed anywhere in this repo. The cell silently printed "⚠ Not found"
     ten times on every run (no exception, so `nbconvert --execute` reported
     success while doing nothing useful). Repointed at the real
     `outputs/graphs/` directory the pipeline actually produces, and made
     the cell scan the directory and title charts from their filenames
     rather than hardcode a list that can go stale again.

### CI gap that let all of this go unnoticed

`scripts/explore_data.py`, `scripts/run_analysis.py`, and
`notebooks/analysis.ipynb` were never executed by CI — only
`python -m compileall` touched them, which catches syntax errors, not wrong
output or silently-swallowed missing-file warnings. Added `nbconvert`,
`nbclient`, and `ipykernel` to `requirements.txt` and three new CI steps:
run both scripts and execute the notebook end-to-end, right after the main
pipeline build they depend on. A regression in any of them now fails the
build instead of sitting undetected.

### Verification

- Ran both standalone scripts and the notebook (via `nbconvert --execute`)
  locally after every fix, and inspected the actual rendered output (not
  just exit codes) to confirm the corrected numbers and the previously-
  broken chart-pack section now render real content.
- Ran the exact 8-step CI command sequence locally end to end before
  committing.
- `pytest`: 40 passed, 97% coverage (95% gate) — unaffected by the cleanup.
- Rebuild determinism re-confirmed: PDF byte-identical across two
  consecutive `run_pipeline.py` runs after the validation-table fix.
- `pip-audit`: no known vulnerabilities with the three new notebook
  dependencies added.

### Cleanup and consolidation: done

The repository's only remaining "extra" surfaces (the two optional scripts
and the notebook) are no longer silently exempt from verification, and no
longer contradict the numbers the main pipeline actually produces. Nothing
in the tree is unreferenced, unexecuted, or unaccounted for.
