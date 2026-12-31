# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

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
