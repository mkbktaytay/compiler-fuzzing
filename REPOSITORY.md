# Repository guide

This repository contains the experiment framework, generators, Docker definitions, pinned upstream manifests, verification scripts and analysis tools.

Use a source checkout: scripts resolve configuration, prompts, Docker files and downloaded tools relative to this repository. An editable install is supported; a wheel alone is not a standalone experiment distribution.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python3 -m pytest -q tests
```

Run instructions: README.md. API methods read exported LLM_BASE_URL and LLM_API_KEY. See .env.example. Native dependencies are prepared by scripts/setup.sh and scripts/setup_methods.py.

- generators/: methods and API transport.
- pipeline/: oracle, sandbox, measurement, reduction and recovery.
- config/, prompts/: configuration and pinned upstream manifests.
- docker/, native/: sandbox definitions and coverage helper source.
- scripts/: preparation, experiments, analysis and figures.
- tests/: unit and fixture verification.

Runtime data, downloaded third-party sources, credentials, logs and investigation artifacts are excluded. Historical figure scripts reference saved run IDs; experiment entry points accept configuration and arguments.

Upstream licenses remain with their authors; URLs, commits and selected license files are recorded in config/method-sources.json. No new license is assigned to original code by this packaging step.
