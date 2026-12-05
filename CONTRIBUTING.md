# Contributing

Thanks for taking a look! This is a personal portfolio project, but issues and suggestions are
welcome, especially about the data: odd prices, items that look mislabelled, or a festive date
that seems wrong.

## Reporting a problem

- **Data or numbers look wrong:** open a [data issue](https://github.com/Faryaan-Khan/nasi-lemak-index/issues/new?template=data_issue.yml)
  with the item, place and date.
- **Something is broken** (the app, the pipeline, a test): open a
  [bug report](https://github.com/Faryaan-Khan/nasi-lemak-index/issues/new?template=bug_report.yml).
- **Security problem:** please report it privately, see [SECURITY.md](SECURITY.md).

## Making a change

1. Fork the repo and create a branch from `main`.
2. Set up (Windows PowerShell; on macOS/Linux use `.venv/bin/python`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Keep the house style:
   - Heavy SQL goes in readable `.sql` files (`sql/` for the pipeline, `app/sql/` for the app),
     not inside Python strings. Values reach the app's SQL only as parameters (`$name`).
   - Report **medians** with the observation count behind them, and never invent data, dates or
     numbers.
   - Keep code simple and explain the "why" in comments. If you change a phase, update
     `docs/notes.md`.
4. Run the tests: `.\.venv\Scripts\python.exe -m pytest`. Tests that need the full 130M-row build
   skip themselves if you haven't run `src/build.py`.
5. Open a pull request and fill in the template. The Tests workflow runs on it automatically.

Library versions are pinned in `requirements.txt`, `requirements-pipeline.txt` and
`app/requirements.txt`; keep shared versions identical across the three.

By contributing you agree that your code is released under the project's [MIT licence](LICENSE).
