# Changelog

All notable changes to DerivLab are documented here.

## [1.2.1] - 2026-12-28

### Changed

- Version bumped to **1.2.1**; Docker, Compose, and GHCR defaults now target
  1.2.1. The package `__version__` now matches `APP_VERSION`.

### Documentation

- Replaced the demo film with an **80-second narrated 1080p screencast**
  (English voiceover, chapter labels, real UI captures), refreshed the poster and
  GIF, and added a full transcript/production-notes page.
- Added a dedicated **LLM Quality & Reliability** guide covering the acceptance
  pipeline, validators/clamps, deterministic fallbacks, provenance, tests,
  human review, and residual factual risk.
- Added a time-based **Start here** router to the README and Wiki.
- Added visual system diagrams for the AI Arena sequence, data lifecycle, and
  deployment topology, plus an annotated Arena reading guide.
- Added a compatibility matrix, immutable version snapshots, documentation
  owners/CODEOWNERS, a feedback issue form, and last-verified metadata.
- Extended the Docs check to validate anchors, image alt text, Python snippets,
  version snapshots, and governance files.
- Added the live “Try the offline demo” link to the top of the README, above
  the demo film, and refreshed the Streamlit technology badge.
- Migrated `main` protection to the **Protect Main** repository ruleset with
  required status checks, required pull requests, no bypass actors, and
  deletion/force-push protection.
- Updated the GitHub About description to call out the AI Arena and autonomous
  agents.

### Fixed

- First-place tie explanations now compare the distinct rank-one and rank-two
  desks, not the winner with itself; lower-place ties and missing scores do not
  produce tie claims. Explicit snapshots reject the same stable key at two
  different ranks while still accepting a winner snapshot that mirrors its
  rank-one rival.
- AI Arena reports and the local NewsWire now use one ranked-verdict resolver:
  the rank-one desk is authoritative, the user's rank is checked/recovered,
  conflicting or incomplete rankings render **Ranking unavailable**, and a
  higher return can no longer be reported as a win. The LLM provider is skipped
  for unresolved rankings; wrong narrative text still cannot change scoring,
  ranks, winner, user position, or trades.
- Streamlit Cloud dependency installation on Python 3.13 by moving NumPy to
  2.2.6 and SciPy to 1.15.3 (wheels for Python 3.10–3.13).
- Restored Python 3.10 runtime compatibility by using `datetime.timezone.utc`
  instead of the Python 3.11-only `datetime.UTC` alias.
- Removed the temporary Python 3.11 preflight guard now that 3.10–3.13 are
  supported; Docker and CI continue to use Python 3.11 as the recommended
  production baseline.

## [1.2.0] - 2026-10-22

### Security

- **Streamlit 1.54.0** fixes the cache-hash collision advisory and the Windows
  SSRF/NTLM credential exposure advisory.
- **PyArrow 23.0.1** fixes the Apache Arrow IPC use-after-free advisory.
- **pytest 9.0.3** fixes the temporary-directory handling advisory.
- Dependabot alerts for the affected manifests are resolved.

### Changed

- Minimum supported Python is now **3.11** (required by the patched Streamlit
  and PyArrow releases). Python 3.10 support is retired.
- Docker image, CI, Dev Container, Makefile, and documentation now target
  Python 3.11.
- Version bumped to 1.2.0; Compose image and GHCR publish defaults updated.

## [1.1.0] - 2026-10-22

### Added

- **AI Arena.** A new screen where three autonomous rival desks trade the same
  historical scenario as the user. The desks choose their own strategies and
  parameters from a pre-simulation market context.
- **AlphaVanguard AI performance review.** A strict three-section Markdown report
  comparing the user portfolio, the AlphaVanguard rival portfolio, the whole
  leaderboard, and the critical trigger timeline.
- **Cyberpunk NewsWire.** A four-item market wire generated from the cycle's
  metrics, model names, and critical events.
- **Optional LLM orchestration.** OpenAI-compatible and Anthropic endpoints,
  role-specific decision/critic/news models, JSON validation, and automatic
  fallback to deterministic local models. Active model names are shown in the
  sidebar, arena cards, leaderboard, report header, and model-stack panel.
- **Async agent bridge.** Backtrader breach and assignment events are emitted to
  an `AIAgentBridge`; an optional asyncio loop dispatches them with
  `run_coroutine_threadsafe`, matching the SRS integration template.
- Model recommendation catalog for frontier, fast/cheap, and offline deployments.
- Regression tests for personas, policies, LLM HTTP clients, JSON parsing,
  report/news fallbacks, arena scoring, bridge events, and the AI Arena UI.
- **One-command delivery.** Multi-arch GHCR image, `docker run` Quick Start, and
  a Streamlit Community Cloud one-click deploy badge.
- **Coverage signal.** CI coverage gate (80%), generated badge (85%), and report
  artifacts.
- **Documentation infrastructure.** Docs workflow with local link/ADR/version
  checks, lychee external-link checking, ADR log, versioning policy, and a
  1280×640 social preview asset.

### Changed

- Backtest NAV now carries the spot price, and trade records carry option
  metadata (kind, strike, expiry) for trigger analysis.
- Version bumped to 1.1.0; Docker image tag and Compose service updated.

## [1.0.1] - 2026-10-22

### Fixed

- **Hold the Position frontend stability.** Eliminated the intermittent browser
  `NotFoundError: Failed to execute 'removeChild' on 'Node'` error by:
  - using stable Plotly component keys instead of recreating the chart every tick,
  - keeping the game fragment mounted with a constant one-second timer,
  - removing full-app `st.rerun()` calls from automatic alert and finish transitions,
  - keeping a constant number of Plotly traces while the tape advances.
- **Browser auto-translation guard.** The terminal now sets Google/Edge
  `notranslate` markers and `translate="no"` on the document so machine
  translation cannot mutate the React DOM during live updates.

### Changed

- Game decisions and playback controls update on the next one-second fragment
  tick instead of tearing down and rebuilding the page.
- README troubleshooting now documents the frontend/translation failure mode.

## [1.0.0] - 2026-10-22

### Added

- Initial DerivLab release: five strategies, 14 instruments, synthetic
  Black-Scholes option chains, Backtrader event loop, Streamlit terminal,
  Hold-the-Position game, Data Vault, Docker stack, Dev Containers, CI, tests,
  bundled five-year seed, and documentation.
