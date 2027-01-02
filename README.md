# Claude Subagent Tree

[English](README.md) | [简体中文](README.zh-CN.md)

**A lightweight Windows desktop app for reading Claude Code conversations, the full record of its subagents at every level and their token usage, plus its discussions with GPT (Codex) and Gemini (Antigravity) through MCP.**

These exchanges are spread over many log files. This app puts each session back together, shows who started whom, and lists the files that were produced.

![Rounds view](docs/images/rounds.png)

> Version 0.1.0 was called Agent Talk Viewer and version 0.1.1 Agent Tree Viewer. Install the new version over it; your settings and reading positions are kept.

> This is an unofficial community project. It is not affiliated with or endorsed by Anthropic, OpenAI or Google.

## Features

- **One discussion per Claude session.** Claude's requests, the replies from GPT and Gemini, and Claude's own conclusions in time order.
- **Agent tree.** A tree with one column per level, starting with the main session. Agents are listed top to bottom in the order they were started, with arrows from each agent to the ones it started; each shows its start time and its place in the overall order. When a level has no agents in view, its column says so and jumps to the nearest ones above or below. Filter it by name, by status, or by whether an agent started others, expand or collapse it level by level, and sort it by start time, calls, duration or name. Click any of them to read its prompt, messages, saved thinking, every command with its output, and what it handed back. Jump to where it was started, or to the agents it started.
- **Model, effort and hooks.** The model and reasoning effort of a subagent stay visible at the top right of its conversation, and are shown above every reply from GPT and Gemini. Commands, thinking and hooks are collapsed until you open them; a hook shows its event, duration, command, output and the text it added to the conversation. Calls still in progress are marked.
- **Token usage.** The page in the sidebar covers every project, with a choice of time range and project, showing input and output together or either one alone; the tab at the top of a session covers that session, with the main session and each subagent listed separately. It shows daily usage, usage by model, each combination of model and effort, the share of the main session and of subagents, the cache hit rate, and a few findings worked out from the numbers. Switch to GPT or Gemini at the top to see how often each of their models was called, how many calls completed, how long they took and the tokens they used.
- **Rules & memory.** The tab at the top of a session lists the files of its project, and the page in the sidebar those of every project: `CLAUDE.md`, `.claude/rules`, `AGENTS.md`, `GEMINI.md` and memory files, including global ones and those in parent folders and subfolders. Click a name to preview it, or the File Explorer button to find it there.
- **Task breakdown.** For any agent, show only the task it received, how it split the work into batches, which subagents ran in parallel, the prompts they got and what they returned.
- **Exchanges with subagents.** The tasks the main session gave out, follow-up messages, what each subagent handed back and the files it produced appear in the conversation in time order. You can also show only these exchanges.
- **Live view.** A subagent appears in the bar at the top about 1 to 3 seconds after Claude starts it. Click it to open its conversation at the latest message and keep following.
- **Pick up where you left off.** Every conversation remembers your position, and so does each filter within it, across sessions and restarts, and a subagent conversation can always return to the page it was opened from.
- **Rounds side by side.** Each round is shown in columns, titled from Claude's task list when there is one.
- **Export.** The Export button is in the top right corner of every discussion. Save the three-way discussion, the conversation with GPT or with Gemini, all messages of a Claude session, or everything the main session or any subagent did (reasoning, every command and its complete output) as Markdown. Save the agent tree as a single web page with every agent expanded, which you can search, collapse and print in a browser and where each agent's task can be read, or as a Markdown list. Exported files contain the original conversation and local paths, so review them before sharing.
- **Filters.** Show only discussions with GPT, with Gemini, or with both, and within one discussion show only the exchange with one of them. The filter stays at the top while you scroll.
- **Other sessions.** Claude sessions that never used subagents, GPT or Gemini are left out of the list; pick "Other sessions" to see them. Searching under "All" still covers them.
- **Sorting and grouping.** Sort the sidebar by last activity, creation time, name, number of subagents or record size, and group it by folder or by date. Groups can be collapsed.
- **Images.** Image files mentioned in a conversation (PNG, JPEG, GIF, WebP, BMP, ICO, SVG) are shown below the text, as are images you pasted into a message. Click to enlarge, and click again for the original size.
- **Files.** Every reply lists the files it created, edited or mentioned. Preview them in the side panel, open them in the default app, or show them in File Explorer.
- **Search** across what you and Claude said, requests to and replies from GPT and Gemini, file paths, and the tasks and results of subagents, with the matching words highlighted (Ctrl+Shift+F).
- **Previous and next prompt.** The bar above a conversation shows which prompt you are at; use its buttons or Alt+Up and Alt+Down to move between prompts. The strip on the right marks prompts, messages, subagents and other parts of the whole conversation in color; click or drag to go there. Hover over a prompt to see how it and its reply begin.
- **Find on page and question list.** Ctrl+F searches the conversation you are reading and steps through the matches. "My questions" lists everything you asked and jumps to it.
- **Ask directly.** Send a message to GPT, Gemini or both, continue an earlier thread, or ask one to comment on the other's answer.
- **Layout.** Drag the dividers to resize the sidebar and the side panel, double-click one to reset it, and hide the sidebar with its button or Ctrl+B.
- **Settings.** Chinese and English, light and dark mode, text size.

![Agent tree](docs/images/tree.png)

![Conversation view](docs/images/chat.png)

![Token usage](docs/images/usage.png)

## Install

Requires Windows 10 (1809) or later and the [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/), which Windows 11 already includes.

Download from [Releases](https://github.com/Godwolfs/claude-subagent-tree/releases):

- `ClaudeSubagentTree-x.y.z-Setup.exe`: installer for the current user, no administrator rights needed. It adds a Start menu entry and, unless you clear the option, a desktop shortcut.
- `ClaudeSubagentTree-x.y.z-portable.zip`: unzip and run `ClaudeSubagentTree.exe`. It does not create shortcuts.

"Source code (zip)" and the "Download ZIP" button on GitHub contain only the source, not the program. To run from source, or when no release is listed yet, install [uv](https://docs.astral.sh/uv/) 0.12.4 or later and run:

```bash
git clone https://github.com/Godwolfs/claude-subagent-tree.git
cd claude-subagent-tree
uv run --no-dev claude-subagent-tree
```

The files are not code-signed, so Windows SmartScreen may show a warning the first time.

## What it reads

| Source | Location |
| --- | --- |
| Claude Code sessions and subagents | `~/.claude/projects` |
| [codex-cli-mcp](https://github.com/Godwolfs/codex-cli-mcp) jobs | `~/.codex-cli-mcp/jobs`, and `~/.cli-mcp/jobs` from older versions |
| [agy-cli-mcp](https://github.com/Godwolfs/agy-cli-mcp) jobs | `~/.agy-cli-mcp/jobs`, and `~/.agy-mcp/sessions` from older versions |

When a Codex job does not state its model, reasoning effort or usage, the app looks them up in the matching session under `~/.codex/sessions` (or `CODEX_HOME`), including sessions that Codex has compressed.

If you set `CLAUDE_CONFIG_DIR`, `CODEX_CLI_MCP_HOME` or `AGY_CLI_MCP_HOME`, the app reads from those folders instead.

Calls made through other MCP servers whose name contains `codex`, `agy`, `antigravity` or `gemini` are rebuilt from the Claude session, with less detail.

Viewing never changes these records, and the app sends no telemetry. Its own settings, index and log are in `%LOCALAPPDATA%\ClaudeSubagentTree`; uninstalling keeps that folder, and you can delete it. Messages you send to GPT or Gemini from the app, and their replies, are stored in `~/.codex-cli-mcp/jobs` and `~/.agy-cli-mcp/jobs`.

## Who sees what

GPT and Gemini do not talk to each other directly. Claude asks each of them separately, and each one sees only what Claude sends it. When one responds to the other's opinion, it is because Claude passed that opinion on, in the request or in a file it asked them to read. The same applies here: messages you send from this app reach only the side you choose.

## Asking GPT and Gemini

This needs the [Codex CLI](https://github.com/openai/codex) or the Antigravity CLI (`agy`), installed and signed in. Messages go to OpenAI or Google through those tools and count against your own quota. You do not need the MCP servers for this. If a tool is not on `PATH`, set `CODEX_BIN` or `AGY_BIN` to its program file; `.cmd` and `.bat` files are not accepted, and codex may point to `codex.js`.

- **Read only** (default): Codex runs in its read-only sandbox. `agy` has no such sandbox, so its own permission settings and an added instruction apply.
- **Can edit files**: Codex may change files in the working folder. `agy` runs with `--dangerously-skip-permissions`.

Continuing a thread that Claude started adds to that same thread, so Claude will share it if it continues later.

## Limits

- The Rules & memory page looks up to four folders deep in each project and skips dependency folders such as `node_modules` and folders whose names start with a dot, except `.claude`. It says so when it could not search everything. It lists the files that exist now, not what a given session actually read.
- Claude's token usage comes from the Claude Code session records on this computer. Background calls such as title generation are not recorded, and deleted sessions cannot be counted, so your account may show more. Replies copied into a resumed or forked session are counted once.
- Usage of GPT and Gemini covers only the calls Claude made through MCP. Questions you ask from this app and conversations held directly in Codex or Antigravity are not included. Failed or cancelled jobs and early versions of the tools may lack usage; the page says how many do.
- Only hooks that Claude Code wrote to the session record can be shown.
- Claude Code deletes old sessions, subagents included, after `cleanupPeriodDays` (30 by default); sessions started in the desktop app's Code tab are kept by default. This app does not keep copies. To keep records longer, raise that value in [Claude Code's settings](https://code.claude.com/docs/en/settings-reference#cleanupperioddays).
- Claude Code saves the text of only some thinking steps. The app shows how many are missing.
- Subagents can be read but not messaged.
- Older versions of Claude Code did not record whether a subagent finished; those subagents are shown as interrupted.
- Files a subagent wrote from the command line are inferred: files named in a command that were created or changed while it ran. Files changed again later, or not named in the command, may be missed.
- Search covers each subagent's task and result, not its whole transcript; when one is longer than 3,000 characters, only its first and last 1,500 are included. To search everything it did, open it and press Ctrl+F.
- Only records on the Windows side are read, not those of Claude Code running inside WSL.
- Files written by shell commands are not logged by the CLIs. A file counts as written when a reply mentions it and it changed while the job ran.
- Executables, Office files with macros and the older `.doc`, `.xls` and `.ppt` formats are not opened from the app; use Show in folder.
- Jobs started by a script are matched to a Claude session by job ID and marked "inferred".

## Development

```bash
uv sync
uv run claude-subagent-tree
uv run pytest
```

Use uv 0.12.4 or later. On Windows, the `pythonw.exe` that older versions create is a console program, so an extra console window opens with the app ([uv #19226](https://github.com/astral-sh/uv/issues/19226)). After upgrading uv, delete `.venv` and run `uv sync` again.

Only one copy runs at a time; starting it again brings its window to the front. To run a second copy while developing, point `CLAUDE_SUBAGENT_TREE_HOME` to another folder.

See [CONTRIBUTING.md](CONTRIBUTING.md) for building the packages.

## License

[MIT](LICENSE)
