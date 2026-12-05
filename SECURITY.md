# Security policy

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Report it privately instead:
[**Report a vulnerability**](https://github.com/Faryaan-Khan/nasi-lemak-index/security/advisories/new)
(GitHub's private vulnerability reporting). Only the maintainer can see it.

Helpful details: what you found, where (file, page of the app or workflow), how to reproduce it,
and what an attacker could do with it. I aim to reply within 7 days. This is a one-person
portfolio project, so there is no bug bounty, but valid reports are credited in the fix with
your permission.

## Supported versions

Only the latest code on `main` and the live app at
[nasi-lemak-index.streamlit.app](https://nasi-lemak-index.streamlit.app) are maintained.

## What's in scope

- The Streamlit web app (`app/`)
- The data pipeline (`src/`, `sql/`) and the GitHub Actions workflows (`.github/workflows/`)
- The published tables on the [`data-latest` release](https://github.com/Faryaan-Khan/nasi-lemak-index/releases/tag/data-latest)

Out of scope: the PriceCatcher source data itself (report data problems to
[data.gov.my](https://data.gov.my)), and the hosting platforms (Streamlit Community Cloud,
GitHub), which have their own security programmes.

## How the project is protected

The project holds no user accounts, personal data or secrets: it serves public government price
data. The main risks are someone tampering with the published numbers, or overloading the free
web app. These measures address them:

**Code and data on GitHub**
- `main` can't be force-pushed or deleted, so published history can't be rewritten.
- Secret scanning with push protection blocks commits that contain keys or tokens.
- Dependabot alerts and weekly update pull requests for Python libraries and GitHub Actions; the
  test suite runs on each one. Library versions are pinned exactly.
- CodeQL code scanning checks the Python code and the workflows.

**GitHub Actions**
- Workflows get no permissions by default. Only the nightly data job may write (to commit the
  summary tables and update the release); the test workflow is read-only and keeps no git
  credentials.
- Every third-party action is pinned to a full commit SHA, so a moved tag can't change the code
  that runs. Only GitHub-made actions are allowed in the repository.
- Workflows run only on a schedule, a manual button, pushes to `main` and pull requests. None
  uses `pull_request_target` or puts user-controlled text (issue titles, branch names) into a
  shell command.
- The nightly job refuses to publish if the data checks or any test fails.

**The web app**
- Visitors never type SQL. Every query is a fixed `.sql` file in `app/sql/`, and visitor choices
  are passed as parameters, never pasted into the query text, so SQL injection isn't possible.
- The data layer re-checks every basket request (allowed periods, item codes are whole numbers,
  sensible quantities, a cap on basket size) even though the widgets already limit them.
- The in-app DuckDB database is locked down after start-up: it can only read the folder with
  the summary tables (no other files, no internet), has a memory and thread cap, and its settings
  can't be changed afterwards.
- Results are cached with a cap on the number of entries, so repeat visits are cheap and the
  cache can't grow without limit. Visitors see only an error's type, never a stack trace.

## Denial of service: what's realistic

The app runs on Streamlit Community Cloud's free tier, which sits behind the platform's own
network protection and restarts apps that use too much memory. I can't add a firewall, rate
limiting or a CDN in front of it, and putting it behind Cloudflare would mean moving to paid
hosting. For a read-only portfolio app the honest answer is: keep each request cheap (small
pre-aggregated tables, cached answers, capped DuckDB resources) so the app stays responsive
under normal traffic, and rely on the platform for floods. The worst case of an attack is the
app being slow or asleep for a while; no data can be changed or leaked through it.
