# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.2.1] - 2027-01-02

### Added

- Images in conversations. An image file mentioned in a message (PNG, JPEG, GIF, WebP, BMP, ICO or SVG) is shown below the text, and images you pasted into a message are shown with it. Click an image to enlarge it, and click again for its original size. File lists show a thumbnail for images.

### Fixed

- Messages you sent while Claude was still working were missing from the conversation, the question list, search and exports.
- Messages that contain only an image were missing.

## [0.2.0] - 2026-12-31

### Changed

- Renamed from Agent Tree Viewer to Claude Subagent Tree. The program, the package, the data folder (`%LOCALAPPDATA%\ClaudeSubagentTree`) and the `CLAUDE_SUBAGENT_TREE_HOME` variable use the new name. Settings and reading positions from 0.1.0 and 0.1.1 are moved to the new folder on the first start, and the installer removes the earlier program files and shortcuts.
- The first start scans all session records once more, because the index now includes token usage.

### Added

- Token usage page for all projects or one of them, and a tab in each session that lists the main session and every subagent: daily usage, usage by model and by reasoning effort, cache hit rate and findings.
- Model and reasoning effort above every reply from GPT and Gemini, and their calls, models, effort, time and tokens on the token usage pages.
- Previous and next prompt buttons above a conversation (Alt+Up, Alt+Down), and a colored strip on the right that shows the whole conversation and jumps to any part of it. Hovering over a prompt there shows how it and its reply begin.
- The model and reasoning effort of a subagent stay visible at the top of its conversation, and are shown wherever it was started.
- Hooks: every hook run is listed among the steps with its event and duration. Open it to see the command, its output and the text it added to the conversation. Exported transcripts include them.
- "Rules & memory" page in the sidebar and tab in each session: `CLAUDE.md`, `.claude/rules`, `AGENTS.md`, `GEMINI.md` and memory files, for all projects and for each one, with preview and Show in File Explorer.
- Calls that a running subagent has not finished yet are marked as running.

## [0.1.1] - 2026-12-31

### Changed

- Renamed from Agent Talk Viewer to Agent Tree Viewer. The program, the package, the data folder (`%LOCALAPPDATA%\AgentTreeViewer`) and the `AGENT_TREE_VIEWER_HOME` variable use the new name. Settings, the index and reading positions from 0.1.0 are moved to the new folder on the first start.
- The installer replaces version 0.1.0 and removes its program file and shortcuts.

## [0.1.0] - 2026-12-31

### Added

- Discussions rebuilt from Claude Code sessions and codex-cli-mcp / agy-cli-mcp jobs, with conversation, rounds and files views.
- Agent tree with the full transcript of the main session and of subagents at every level, and a task breakdown view. The tree has one column per level, lists agents in the order they were started, and connects each one to the agents it started.
- Exchanges between an agent and its subagents (tasks, follow-ups, reports) and the files each subagent produced, in the conversation and files views.
- Live view: a bar listing the subagents that are running, whose conversations keep updating while open.
- Reading position remembered for every conversation and for each filter within it; a fixed bar to go back to the previous page.
- File preview, open in the default app, and show in File Explorer.
- Export from every discussion: the three-way discussion, the conversation with GPT or Gemini, a Claude session, or any subagent as Markdown, and the agent tree as a self-contained web page or a Markdown list.
- Filters by participant, for the discussion list and within a discussion, where they stay at the top while scrolling.
- Sidebar sorting (last activity, creation time, name, subagents, record size) and collapsible groups by folder or date.
- Resizable sidebar and side panel, and a sidebar that can be hidden (Ctrl+B).
- Records are read incrementally, and command input and output are loaded only when a step is opened, so large sessions open faster.
- Search across discussions, including what you and Claude said, with highlighted matches.
- Find on page (Ctrl+F) and a list of your own questions to jump to.
- Agent tree sorting, a status filter, filters for agents that did or did not start others, and buttons to expand or collapse each level. A column with nothing in view says so and links to the nearest agents of that level.
- A filter for sessions without subagents, GPT or Gemini.
- Direct messages to GPT (Codex CLI) and Gemini (agy), including follow-ups in existing threads.
- Chinese and English interface, light and dark mode, text size.
- Single instance, remembered window size, and a clear message when the WebView2 runtime is missing.
