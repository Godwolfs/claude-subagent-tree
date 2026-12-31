# Security Policy

## What this app can do

- It reads Claude Code sessions and MCP job records on your computer. These can contain anything you discussed with the agents.
- When you send a message, it starts the Codex CLI or `agy` with your login. Script wrappers (`.cmd`, `.bat`) are not started, because message text could be run as commands. See "Asking GPT and Gemini" in the README for what each permission level allows.
- Conversation text comes from models and is treated as untrusted: it is never rendered as HTML, network paths are not accessed, and the window cannot leave the app's own page.
- When you open a file, programs and Office files that can contain macros (including `.doc`, `.xls` and `.ppt`) are refused, and scripts open in an editor instead of running. **Other files open in their default app: an `.html` file opens in your browser, and scripts in it run there.** Use the built-in preview if you do not trust the file.

## Reporting a vulnerability

Please report security issues privately through
[GitHub private vulnerability reporting](https://github.com/Godwolfs/claude-subagent-tree/security/advisories/new),
not in a public issue. Include the version, your Windows version, the steps to reproduce and the impact you expect.

You should get a first response within 7 days. Fixes are released for the latest version only.
