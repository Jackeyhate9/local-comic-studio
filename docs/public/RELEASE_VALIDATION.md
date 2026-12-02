# 0.1.0 release validation

Validation is separated into software behavior and model quality.

- A clean checkout-index snapshot containing only publishable files passed **148 CPU/API tests** with no private calibration images or databases. Tests use isolated temporary data and synthetic fixtures, never model generation.
- Its production build passed using the existing dependency installation and Webpack (the local dependency junction is outside Turbopack's filesystem root). Public CI performs a normal clean dependency installation and `npm run build` on Windows.
- After final backup hardening and workflow-placeholder sanitation, 28 relevant backup/layout/review/style tests passed again.
- Workspace restore was tested with real SQLite snapshots and PNG asset files, checksum corruption, path traversal, and refusal to overwrite nonempty targets. Restored jobs remain paused and production disabled.
- The release source checker checks tracked files for runtime payloads, model weights, oversized files and credential-like material. No private images, database, model weights or system fonts are included.
- Root license and third-party notices are included. Historical personal workbench runs and local quality qualifications are not included or claimed by the public installation.

Host review used Open Code Review's Python rules for the new backup/restore, layout change, calibration fallback, font override, publication checker and corresponding tests. Windows SQLite handle leakage was found by tests and fixed with explicit connection closing. Restore case collisions, alternate streams/device filenames and duplicate/unsafe paths are rejected. Archive hashes verify integrity, not authenticity: only restore trusted workspace backups.

This is a public preview, not a claim of universal model compatibility, objective aesthetics, commercial model licensing or publication-ready artwork. See STATUS.md for explicit missing capabilities. No AI model was started for this release work.
