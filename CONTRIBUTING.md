# Contributing

Thanks for helping make Parrot better. A few rules keep it easy for everyone.

## Before you start

- **Bugs and ideas** go in [Issues](https://github.com/rahmantechspace/parrot/issues). For a bug, say which OS
  and version, which AI provider, and what you said versus what Parrot typed.
- **Security problems** go through private reporting, see [SECURITY.md](SECURITY.md).
- **Bigger changes**: open an issue first so we agree on the approach before you write code.

## Working on the code

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m parrot                                         # run from source
pytest                                                   # the suite runs offline, no keys needed
ruff check                                               # must pass
mypy                                                     # must pass
```

- Every change comes with tests. The suite never talks to a real AI provider: use the fakes in `tests/fakes.py`.
- Keep the two platforms in step: anything in `backend/platform/windows/` has a counterpart in `backend/platform/macos/`,
  or a clear reason why not.
- Parrot's own text (prompts, UI copy) uses no em or en dashes. A test enforces it.
- Put things where they belong: an instruction to an AI model in `backend/prompts/`, anything written to disk
  through `backend/storage/`, the parrot's looks and behaviour in `frontend/parrot/`. The frontend asks the
  controller; it never calls a provider or the OS. `tests/test_architecture.py` checks all of this.
- No new dependencies without discussing them in the issue first.

## Pull requests

- One topic per pull request, with a short description of what changed and why.
- CI (Windows and macOS) must be green.
- By submitting a contribution you agree that it is licensed under the Apache License 2.0, like the rest of
  Parrot (see section 5 of the [LICENSE](LICENSE)).
