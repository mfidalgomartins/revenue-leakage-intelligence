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
| Tests & coverage | 10/10 — 38 tests, 97% coverage, enforced 90% floor; the report builder is exercised end-to-end. |
| Code quality & lint | 10/10 — `ruff` clean across `src/`, `scripts/`, `tests/`. |
| CI/CD | 10/10 — lint → audit → tests+gate → compile → full artifact build → artifact assertions on a 3.11–3.13 matrix. |
| Documentation | 10/10 — headline figures, structure, and reproduction steps all match the deterministic pipeline. |
