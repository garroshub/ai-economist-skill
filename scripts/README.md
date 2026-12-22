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

## Canadian Taylor diagnostics

Base Taylor uses Canadian CPI, the published neutral-rate midpoint and the GDP trend gap. Enhanced Taylor fits the residual between Base and the Bank of Canada’s observed month-end overnight target. Its four inputs are the unemployment gap, inflation pressure, three-month FX/oil changes, and capacity pressure from the [BoC Business Outlook Survey](https://www.bankofcanada.ca/publications/bos/business-outlook-survey-data/). Capacity pressure is the share of firms with some or significant difficulty meeting an unexpected increase in demand, centred on the preceding 20 releases. The December 21, 2026 run used 45% from Q3, published October 19. The live fit uses completed months from March 2018.

[Statistics Canada's broad industrial utilization series](https://www150.statcan.gc.ca/n1/daily-quotidien/260313/dq260313e-eng.htm) ended in Q4 2025. Its [monthly manufacturing continuation](https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1610001201) covers one sector. The two utilization series had a 0.921 correlation in year-over-year changes over 32 overlapping quarters. The broader survey proxy correlated 0.572 with total industrial utilization on that measure. The calibration uses survey pressure as a separate feature.

Run the comparison without changing the snapshot:

```sh
python scripts/refresh_snapshot.py --validate-canada
```

These are errors against observed policy rates, in percentage points. The experiment uses revised data with publication lags. Each historical GDP trend is recomputed at its available endpoint. Development uses expanding 2022–23 fits. The 2024–25 holdout freezes estimates at December 2023 on a common sample. The post-retirement check fixes the fit at December 2025 and covers January–November 2026.

| Policy-rate diagnostic | Development MAE (24 months) | Holdout MAE / RMSE (24 months) | Post-retirement MAE / RMSE (11 months) |
| --- | ---: | ---: | ---: |
| Base Taylor | 7.43 | 0.66 / 0.79 | 0.98 / 1.12 |
| Enhanced, no capacity | 1.81 | 1.63 / 2.01 | 0.94 / 0.98 |
| Enhanced, BoC survey | 0.89 | 1.65 / 1.95 | 0.77 / 0.93 |
| Enhanced, manufacturing utilization | 1.80 | 1.73 / 2.03 | 1.44 / 1.53 |
| Enhanced, retired industrial utilization | 1.77 | 1.50 / 1.74 | — |

The BoC survey had the lowest development MAE among capacity measures. Base was closer in 2024–25. The survey fit led the 2026 check, which did not determine the proxy choice. These comparisons describe contemporaneous fit, not subsequent rate decisions. See the [dated scorecard](canada_taylor_validation_2026-12-21.json) for full precision and quarter-end results.
