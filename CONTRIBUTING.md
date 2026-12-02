# Contributing

Target: Windows 11, Python 3.11+, Node 22+. Run `scripts/setup.ps1`, then `.venv/Scripts/python -m pytest -q` and `npm run build`. Tests isolate their databases and must never load or download a model. Set `STUDIO_FONT_ROOT` to a directory containing `Noto Sans SC.ttf` when Windows Chinese fonts are unavailable.

Open an issue describing the concrete user problem before a large change. Keep workflow capabilities explicit, preserve existing assets, and include regression tests for data integrity and recovery. Never make network model downloads, auto-redraw or job resumption implicit. Do not commit data, model weights, secrets, generated private artwork or local validation logs. Use synthetic fixtures only in tests, clearly distinguished from real model-quality evidence.

There is no claim of universal workflow compatibility or model accuracy. New adapters need explicit capability declarations and separate load/visual evidence. UI and persistence changes can be tested entirely in information-only mode.
