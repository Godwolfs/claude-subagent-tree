# Contributing

Issues and pull requests are welcome.

## Setup

```bash
git clone https://github.com/Godwolfs/claude-subagent-tree
cd claude-subagent-tree
uv sync
uv run claude-subagent-tree
```

Use uv 0.12.4 or later on Windows; with older versions a console window opens with the app ([uv #19226](https://github.com/astral-sh/uv/issues/19226)).

## Before you open a pull request

```bash
uv run ruff check .
uv run pytest
```

- Tests use made-up records and a fake CLI (`tests/fake_cli.py`). Never commit real conversations or personal paths.
- Interface text goes in `src/claude_subagent_tree/ui/i18n.js`, in both Chinese and English.
- Add a line to `CHANGELOG.md` under "Unreleased".

## Building the packages

```bash
uv run python packaging/build.py
```

This writes the portable zip to `dist/`. The installer is built too when [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 or later is installed. The build then checks the packaged program.

- The version number is only set in `src/claude_subagent_tree/__init__.py`.
- `THIRD-PARTY-NOTICES.txt` is generated from the installed dependencies and `packaging/licenses/`. The build fails if any license text is missing.

By contributing, you agree that your contribution is licensed under the MIT License.
