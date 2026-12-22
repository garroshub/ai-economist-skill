# Refreshing the forecast dashboard

From the repository root, install `economics-ml/requirements.txt` and run:

```sh
python scripts/refresh_dashboard.py
```

This updates `dashboard/public/snapshot.json` locally. To publish from a development checkout, use:

```sh
python scripts/refresh_dashboard.py --publish
```

The publish path fetches the canonical `main`, runs the model in a temporary detached worktree, commits **only** the snapshot if it changed, and pushes without force. It checks the actual Pages JSON and exits nonzero if publication is not verified. It does not stage the caller's files, apply a stash, rebase, or reset the working branch. It needs GitHub push permission and a configured Git commit identity or a signed-in GitHub CLI (uses your public noreply address without changing Git settings). The site’s existing deploy workflow runs tests and builds the site. Do not retry a push blindly if Pages is still building.

The runner uses Toronto’s current date, tries a configured FRED key (environment or ignored `economics-ml/.env`), and falls back to FRED’s public observations tables. No key is required for the public path. See the JSON for series-specific coverage, source links, and release dates where available. Historical data can be revised. This is not an ALFRED historical-vintage backtest. Prior backtest scores keep their original window.

US growth uses the installed model's five FRED indicators and GDP series. Canada uses the original OECD industrial-production series (2015=100) when its FRED mirror is stale. The runner checks the dimensions, continuity, overlapping levels and monthly changes. The dashboard shows each predictor’s reference month. Public estimates use the structural and ridge components only: unverified news and monthly flash figures are not quarterly measurements. Missing or stale core inputs suppress the affected country rather than silently imputing years of missing observations. GDP is quarterly, not annualized. Policy observations are the effective federal funds rate and the Bank of Canada overnight target. A Taylor estimate is a diagnostic, not a forecast of the next decision. Unavailable diagnostics are omitted, not filled with stock runtime constants. The Bank of Canada headline inflation continuation is checked against the original OECD series to 0.05 percentage points, its published rounding precision. The Canadian Taylor base uses the Bank’s [April 2026 neutral-rate assessment](https://www.bankofcanada.ca/publications/mpr/mpr-2026-04-29/appendix/), with its 2.25–3.25% nominal range. It is disabled from the [next scheduled spring MPR](https://www.bankofcanada.ca/2026/07/bank-canada-publishes-2027-schedule-policy-interest-rate-announcements-other-major-publications/) on April 28, 2027 until the assessment is reviewed. GDP and observed rates continue independently. October estimates remain available in Git history.

Run `python -m unittest discover -s tests` and `npm ci && npm run build` in `dashboard/` before publishing changes to the renderer. The skill alone does not include the project-side exporter or dashboard.
