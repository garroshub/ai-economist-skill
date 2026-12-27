<p align="center">
  <img src="assets/readme/economics-ml-hero.svg" alt="Economics ML Skill: US and Canada macroeconomic forecasting, tail-risk bounds, and policy-shock transmission" width="100%" />
</p>

<p align="center">
An installable agent skill and automated data pipeline for US and Canada macroeconomic forecasting,<br />
tail-risk estimation, and monetary-policy transmission analysis. The installable skill and Python<br />
package live in <a href="economics-ml/"><code>economics-ml/</code></a>; the live dashboard and workflows live in
<a href="dashboard/"><code>dashboard/</code></a> and <a href=".github/workflows/"><code>.github/workflows/</code></a>.
</p>

<div align="center">
  <img src="assets/economics_ml_flow.svg" alt="Economics ML pipeline workflow" width="100%" />
</div>

<div align="center">

[![Live Dashboard](https://img.shields.io/badge/View-Live_Dashboard-emerald?style=for-the-badge)](https://garroshub.github.io/ai-economist-skill/)
[![Discussions](https://img.shields.io/badge/Join-Discussions-0b5fff?style=for-the-badge)](https://github.com/garroshub/ai-economist-skill/discussions)
[![License: MIT](https://img.shields.io/badge/License-MIT-white?style=for-the-badge)](LICENSE)

</div>

<p align="center">
  <a href="https://garroshub.github.io/ai-economist-skill/"><img src="assets/readme/dashboard.svg" alt="Live dashboard showing US and Canada macro forecasts, unemployment risk density, GDP downside bounds, and policy-rate trajectories" width="100%" /></a>
</p>

## Architecture

The system combines three analytical engines on a pooled US and Canada quarterly panel (`2002Q1` through the latest completed quarter):

| Engine | Method | Scope |
| --- | --- | --- |
| Statistical ML (no LLM) | Regularized ridge regression and linear-programming quantile regression (`numpy`, `scipy`) | 3-month inflation and unemployment forecasts, 90th-percentile layoff ceiling, 1-year GDP growth and 10th-percentile recession floor |
| Traditional Macro Model | Autoregressive and Taylor-style structural baselines with smooth-transition local projections | 1-year inflation and unemployment baselines, 3-month and 1-year policy-rate paths, and 2-year rate-hike impulse responses |
| Policy Text Parsing (NLP) | Lexicon-based scoring across 228 FOMC statements (`2000–2026`) | Quarterly demand-pull vs. supply-push inflation scores, policy hawkishness, and growth sentiment |

Out-of-sample routing gates compare statistical ML against the traditional baseline on expanding windows using Diebold-Mariano tests (ex-COVID and post-2016 lockbox). Each horizon uses the model that passes the accuracy gate.

## Single-Command Pipeline

All 26 public data feeds (19 FRED series, 4 Bank of Canada Valet series, Jarociński-Karadi high-frequency shocks, Bauer-Swanson orthogonalized shocks, and FOMC statements) are fetched without API keys.

```bash
cd economics-ml
pip install -r requirements.txt
PYTHONPATH=src python -m ai_economist.pipeline --out ../dashboard/data/dashboard_contract.json
```

Running this command:
1. Fetches live US and Canada macroeconomic, bond-yield, financial-stress, shock, and FOMC text feeds.
2. Constructs causal one-sided HP output gaps and expanding-window orthogonalized monetary shocks.
3. Computes live 3-month and 1-year point forecasts, 90th-percentile unemployment ceilings, and 10th-percentile GDP downside floors.
4. Executes expanding-window out-of-sample backtests and 2-year state-dependent local projections.
5. Writes the validated contract atomically to `dashboard/data/dashboard_contract.json`.

GitHub Actions automates this cycle:
- `.github/workflows/refresh_macro_dashboard.yml` runs unit tests and refreshes `dashboard/data/dashboard_contract.json` every Monday at 13:00 UTC (or on manual trigger).
- `.github/workflows/deploy.yml` runs unit tests and deploys `dashboard/` directly to GitHub Pages with no Node.js build step.

## Install As An Agent Skill

Copy `economics-ml/` into your local skills directory to install the skill and runtime.

macOS / Linux:

```bash
tmpdir="$(mktemp -d)"
git clone --depth 1 https://github.com/garroshub/ai-economist-skill.git "$tmpdir/ai-economist-skill"
rm -rf ~/.codex/skills/economics-ml
cp -R "$tmpdir/ai-economist-skill/economics-ml" ~/.codex/skills/economics-ml
rm -rf "$tmpdir"
cd ~/.codex/skills/economics-ml
pip install -r requirements.txt
```

Windows PowerShell:

```powershell
$skillDir = "$env:USERPROFILE\.codex\skills\economics-ml"
$tmpDir = Join-Path $env:TEMP "ai-economist-skill"
Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
git clone --depth 1 https://github.com/garroshub/ai-economist-skill.git $tmpDir
Remove-Item -LiteralPath $skillDir -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item -Recurse -LiteralPath "$tmpDir\economics-ml" -Destination $skillDir
Set-Location $skillDir
pip install -r requirements.txt
```

## Verification

Run the unit test suite (anti-leakage checks, Diebold-Mariano and pinball-loss tests, routing gates, narrative scoring, state-dependent local projections, and quantile monotonicity):

```bash
PYTHONPATH=economics-ml/src python - << 'PY'
import importlib.util, pathlib
for path in sorted(pathlib.Path("economics-ml/tests").glob("test_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in sorted(dir(mod)):
        if name.startswith("test_"):
            getattr(mod, name)()
            print(f"PASS {path.name}::{name}")
PY
```

## Repository Layout

```text
ai-economist-skill/
├── .github/workflows/
│   ├── deploy.yml
│   └── refresh_macro_dashboard.yml
├── README.md
├── assets/
├── dashboard/
│   ├── index.html
│   └── data/dashboard_contract.json
└── economics-ml/
    ├── pyproject.toml
    ├── requirements.txt
    ├── src/ai_economist/
    │   ├── config.py
    │   ├── pipeline.py
    │   ├── data/
    │   ├── evaluation/
    │   └── models/
    └── tests/
```

## Academic References & Acknowledgments

This project builds on methods and public datasets from the following empirical macroeconomics and machine-learning papers:

- **Adrian, T., Boyarchenko, N., & Giannone, D. (2019).** *Vulnerable Growth.* American Economic Review, 109(4), 1263–1289. (Quantile growth-at-risk framing for downside GDP floors and financial-conditions tail risk.)
- **Auerbach, A. J., & Gorodnichenko, Y. (2012).** *Measuring the Output Responses to Fiscal Policy.* American Economic Journal: Economic Policy, 4(2), 1–27. (Smooth-transition logistic regime weighting for state-dependent local projections.)
- **Bauer, M. D., & Swanson, E. T. (2023).** *A Reassessment of Monetary Policy Surprises and High-Frequency Identification.* NBER Macroeconomics Annual, 37, 87–155. (Orthogonalized monetary policy surprises purged of predetermined macro-financial news.)
- **Goulet Coulombe, P. (2024).** *The Macroeconomy as a Random Forest.* Journal of Applied Econometrics, 39(3), 401–421. (Nonlinear statistical machine-learning benchmarks for macroeconomic forecasting.)
- **Goulet Coulombe, P. (2025).** *A Neural Phillips Curve and a Deep Output Gap.* Journal of Business & Economic Statistics. (Causal output-gap and nonlinear Phillips-curve specification.)
- **Goulet Coulombe, P., & Klieber, K. (2025).** *State-Dependent Macroeconomic Transmission with Machine Learning.* (Regime-dependent policy transmission and evaluation design.)
- **Gupta, R. (2026).** *Cross-Country Pooled Panel Machine Learning for Macroeconomic Forecasting.* (Pooled multi-country panel estimation.)
- **Jarociński, M., & Karadi, P. (2020).** *Deconstructing Monetary Policy Surprises—The Role of Information Shocks.* American Economic Journal: Macroeconomics, 12(2), 1–43. (High-frequency monetary and central-bank information shock decomposition and live updated dataset.)
- **Kakhbod, A., Kermani, A., & Maciel, M. (2026).** *In the Fed's Mind.* NBER Working Paper No. 35016. (Central-bank communication scoring and policy-stance text indicators.)
- **Kwon, O., et al. (2025).** *Demand- and Supply-Driven Inflation Narratives in FOMC Communications.* BIS Working Paper No. 1294. (Demand-pull vs. supply-push inflation decomposition from FOMC statements.)

Public data feeds are provided by the Federal Reserve Bank of St. Louis (FRED), the Bank of Canada (Valet API), Marek Jarociński's updated shock repository, and the FOMC statement archive.

## Star History

<div align="center">

[![Star History Chart](https://api.star-history.com/svg?repos=garroshub/ai-economist-skill&type=Date)](https://www.star-history.com/#garroshub/ai-economist-skill&Date)

</div>
