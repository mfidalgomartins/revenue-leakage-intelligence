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
