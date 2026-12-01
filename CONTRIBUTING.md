# Contributing to `toolpreflight`

Thank you for helping make AI agent and MCP tooling more reliable!

## Development Setup

```bash
git clone <your-fork-url>
cd toolpreflight
pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

## Adding a New Lint Rule

1. Add the rule logic in `src/toolpreflight/rules.py` using a unique `TPxxx` code.
2. Include a clear `message`, `json_path`, and actionable `hint`.
3. Add unit tests in `tests/test_rules.py` covering both passing and failing cases.

## Adding or Updating a Provider Compatibility Profile

1. Update `src/toolpreflight/compat.py` with the provider's documented schema rules and reference link/rationale.
2. Add normalization behavior (if applicable) in `normalize_schema()`.
3. Add tests in `tests/test_compat.py`.

## Code Style

- Keep core runtime dependencies at zero (use optional imports gracefully).
- Target Python 3.10+ with full type annotations.
- Run `ruff check .` and `python -m unittest discover -s tests -v` before opening a PR.
