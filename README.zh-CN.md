# Claude Subagent Tree

[English](README.md) | [简体中文](README.zh-CN.md)

**一个轻量的 Windows 桌面程序，用来查看 Claude Code 的对话、各层子代理的完整记录和 token 用量，以及它通过 MCP 与 GPT（Codex）、Gemini（Antigravity）的讨论。**

这些内容分散在很多日志文件里。这个程序按会话重新拼好，显示谁派出了谁，并列出生成的文件。

![轮次对照](docs/images/rounds.png)

> 0.1.0 版叫 Agent Talk Viewer，0.1.1 版叫 Agent Tree Viewer，从 0.2.0 起改为现在的名字。直接安装新版即可，设置和阅读位置会保留。

> 本项目是非官方社区项目，与 Anthropic、OpenAI、Google 无关联，也未获其认可。

## 功能

- **一个 Claude 会话对应一场讨论。** 按时间显示 Claude 的提问、GPT 和 Gemini 的回复，以及 Claude 自己的结论。
- **架构图。** 主会话和各层子代理画成一张树状图：每一层占一列，主会话是第 1 层；从上往下按派出的先后排列，箭头从派出者指向它派出的子代理；每个都标有派出时间，以及它是整场会话里第几个派出的。某一层在当前画面里没有子代理时，那一列会写明，并能跳到上方或下方最近的一处。可以按名称、状态筛选，或只看派过、没派过下级的，也可以按层展开或收起，按开始时间、调用次数、用时或名称排序。点击任意一个，查看它收到的提示词、发言、已保存的思考、每条命令及输出，以及交回的内容；可以跳到派出它的位置，也可以进入它派出的下一层。
- **模型、思考强度和 hook。** 子代理对话的右上方一直显示它用的模型和思考强度；GPT 和 Gemini 的每条回复上方也有。命令、思考和 hook 默认收起，点开查看：hook 会列出触发时机、用时、执行的命令、输出和它加进对话的内容；正在执行的命令有单独标记。
- **Token 用量。** 左侧的“Token 用量”统计所有项目，可以选时间范围和单个项目，默认显示输入加输出的合计，也可以只看输入或只看输出；会话顶部的同名页签统计这一场，并分别列出主会话和每个子代理。内容有每日用量、各模型用量、模型与思考强度的组合、主会话和子代理各占多少、缓存利用率，以及几条自动得出的分析。上方可以切换到 GPT 或 Gemini，看它们各模型的调用次数、完成情况、用时和 token。
- **规则与记忆。** 会话顶部的“规则与记忆”页签列出这个项目的规则和记忆，左侧的同名入口列出所有项目的：`CLAUDE.md`、`.claude/rules`、`AGENTS.md`、`GEMINI.md` 和记忆文件，包括全局的、上级文件夹和子文件夹里的。点文件名预览，点“资源管理器”按钮在资源管理器中定位。
- **任务划分。** 对任意一个代理，只看它收到的任务、分了几批、哪些子代理同时运行、各自的提示词和交回的结果。
- **与子代理的往来。** 主会话派发的任务、中途补发的说明、子代理交回的内容，以及每个子代理产生的文件，按时间显示在对话里；也可以只看这些往来。
- **实时查看。** Claude 派出子代理后，约 1～3 秒内出现在顶部的“正在运行”一栏，点开就停在最新内容处并持续更新。
- **接着上次的位置看。** 每个对话、对话里的每种筛选都各自记住看到哪里，切换会话或重新打开程序后回到原处；从子代理对话可以随时返回打开它的那个页面。
- **按轮次并排对照。** 每一轮分列显示各方观点；Claude 列过任务清单时，用清单里的步骤作标题。
- **导出。** 每场对话的各个页面右上角都有“导出”按钮。可以把三方讨论、与 GPT 或与 Gemini 的对话、Claude 会话的全部发言、主会话或任意一个子代理的全部过程（含思考、每条命令和完整输出）存为 Markdown。架构图可以存为一个网页文件，全部子代理都展开，用浏览器打开就能搜索、收起、查看每个子代理的任务和打印；也可以存为 Markdown 清单。导出的文件包含对话原文和本机路径，发给别人之前请先检查。
- **筛选。** 只看有 GPT、有 Gemini 或两方都参与的讨论；在一场讨论里也可以只看与其中一方的往来，这一栏固定在顶部，滚动时也能随时切换。
- **其他会话。** 没有派过子代理、也没有找过 GPT 或 Gemini 的会话平时不列出，选左侧的“其他会话”可以查看；在“全部”下搜索时也会查找它们。
- **排序和分类。** 左侧列表可以按最近更新、创建时间、名称、子代理数量或记录大小排序，按文件夹或日期分类，每一类都能收起。
- **图片。** 对话里提到的图片文件（PNG、JPEG、GIF、WebP、BMP、ICO、SVG）直接显示在那段文字下面，你贴在消息里的图片也会显示。点击放大，再点一下按原始大小查看。
- **文件。** 每条回复下面列出它新建、修改或提到的文件，可以在右侧预览、用默认程序打开，或在资源管理器中定位。
- **搜索** 你和 Claude 说的话、GPT 和 Gemini 的提问与回复、文件路径，以及子代理的任务和结果，并标出关键词（Ctrl+Shift+F）。
- **上一问、下一问。** 对话上方显示正在看第几问，点按钮或按 Alt+↑、Alt+↓ 跳到相邻的提问。右侧的导航条用颜色标出整场对话里提问、发言、子代理等的位置，点击或拖动跳到那里；鼠标停在提问上时，小框里显示这次提问和回复的开头。
- **页内查找和提问目录。** Ctrl+F 在正在看的对话里查找，逐处跳转；“提问目录”列出你的各次提问，点击跳到那里。
- **直接提问。** 向 GPT、Gemini 或同时向两方发消息，接着之前的对话继续问，或让一方评论另一方的回答。
- **布局。** 拖动分隔线调整左侧列表和右侧面板的宽度，双击恢复默认；用按钮或 Ctrl+B 收起左侧列表。
- **设置。** 中文和英文、白天和夜间模式、字号。

![架构图](docs/images/tree.png)

![对话](docs/images/chat.png)

![Token 用量](docs/images/usage.png)

## 安装

需要 Windows 10（1809）或更新版本，以及 [WebView2 运行库](https://developer.microsoft.com/microsoft-edge/webview2/)，Windows 11 已自带。

从 [Releases](https://github.com/Godwolfs/claude-subagent-tree/releases) 下载：

- `ClaudeSubagentTree-x.y.z-Setup.exe`：安装包，只为当前用户安装，不需要管理员权限。会加入开始菜单，并在桌面创建快捷方式（安装时可以取消）。
- `ClaudeSubagentTree-x.y.z-portable.zip`：免安装版，解压后运行 `ClaudeSubagentTree.exe`，不创建快捷方式。

GitHub 上的“Source code (zip)”和“Download ZIP”只有源码，不是可以直接运行的程序。想从源码运行，或者还没有发布版本时，请安装 [uv](https://docs.astral.sh/uv/) 0.12.4 或更新版本，再执行：

```bash
git clone https://github.com/Godwolfs/claude-subagent-tree.git
cd claude-subagent-tree
uv run --no-dev claude-subagent-tree
```

程序没有代码签名，首次运行时 Windows SmartScreen 可能会提示。

## 读取哪些内容

| 来源 | 位置 |
| --- | --- |
| Claude Code 会话和子代理 | `~/.claude/projects` |
| [codex-cli-mcp](https://github.com/Godwolfs/codex-cli-mcp) 的任务 | `~/.codex-cli-mcp/jobs`，以及旧版本的 `~/.cli-mcp/jobs` |
| [agy-cli-mcp](https://github.com/Godwolfs/agy-cli-mcp) 的任务 | `~/.agy-cli-mcp/jobs`，以及旧版本的 `~/.agy-mcp/sessions` |

Codex 的任务没有写明模型、思考强度或用量时，再从 `~/.codex/sessions`（或 `CODEX_HOME`）里对应的会话补上，包括已被 Codex 压缩的。

设置了 `CLAUDE_CONFIG_DIR`、`CODEX_CLI_MCP_HOME` 或 `AGY_CLI_MCP_HOME` 时，改为读取它们指定的文件夹。

通过其他 MCP 服务器发起的调用，只要名称里含有 `codex`、`agy`、`antigravity` 或 `gemini`，就从 Claude 会话记录还原，细节会少一些。

查看时不会改动这些记录，程序也不上传任何统计数据。它自己的设置、索引和日志放在 `%LOCALAPPDATA%\ClaudeSubagentTree`，卸载后仍会保留，不需要时可以删除这个文件夹。从本程序发给 GPT、Gemini 的消息和回复，分别存在 `~/.codex-cli-mcp/jobs` 和 `~/.agy-cli-mcp/jobs`。

## 谁能看到什么

GPT 和 Gemini 之间不直接通信。Claude 分别向它们提问，每一方只能看到 Claude 发给它的内容。一方能回应另一方的观点，是因为 Claude 把观点转交给了它：写在提问里，或者写成文件让它去读。在本程序里发消息也一样，只有你选择的一方会收到。

## 向 GPT 和 Gemini 提问

需要安装并登录 [Codex CLI](https://github.com/openai/codex) 或 Antigravity CLI（`agy`）。消息通过这些工具发给 OpenAI 或 Google，用量计入你自己的额度。这个功能不需要安装 MCP 服务器。命令行工具不在 `PATH` 里时，可以用环境变量 `CODEX_BIN`、`AGY_BIN` 指定程序文件；不能指向 `.cmd` 或 `.bat`，codex 可以指向 `codex.js`。

- **只读**（默认）：Codex 在它的只读沙箱里运行。`agy` 没有这种沙箱，靠它自己的权限设置和附加的一句说明约束。
- **可改文件**：Codex 可以改工作目录里的文件。`agy` 会带 `--dangerously-skip-permissions` 运行。

接着 Claude 发起的对话继续问时，内容会加进同一个对话，Claude 之后再续谈时对方也记得这些内容。

## 已知限制

- 规则与记忆页在每个项目里最多往下找四层文件夹，跳过 `node_modules` 等依赖文件夹和名称以点开头的文件夹（`.claude` 除外）；没有全部找完时页面会提示。它列出的是现有的文件，不代表某次会话一定读过。
- Claude 的 token 用量来自本机的 Claude Code 会话记录。后台调用（例如生成标题）不写进记录，已删除的会话无法统计，所以可能比账号里显示的少。恢复或分叉会话时复制来的回复只算一次。
- GPT 和 Gemini 只统计 Claude 通过 MCP 发起的调用，不含你在本程序里直接提问的，也不含直接在 Codex 或 Antigravity 里进行的对话。失败、取消的任务和早期版本的工具可能没有记录用量，页面会写明有几次。
- 只有 Claude Code 写进会话记录的 hook 才能显示。
- Claude Code 会在 `cleanupPeriodDays`（默认 30 天）之后删除旧会话，子代理记录一起删除；在桌面端 Code 标签页发起的会话默认一直保留。本程序不另存副本，想保留更久，请在 [Claude Code 设置](https://code.claude.com/docs/en/settings-reference#cleanupperioddays)里调大这个值。
- Claude Code 只保存了一部分思考的正文，程序会显示缺了多少段。
- 子代理的对话只能查看，不能发消息。
- 较早版本的 Claude Code 没有记下子代理是否完成，这些子代理会显示为“中断”。
- 子代理用命令行写出的文件是推断的：命令里提到、并且在命令执行期间新建或修改过的文件。后来又被改过、或者没有写在命令里的文件可能漏掉。
- 搜索覆盖每个子代理的任务和结果，超过 3000 个字符时只含开头和结尾各 1500 个字符，不搜索它的全部过程；要在全部过程里找，请打开它再按 Ctrl+F。
- 只读取 Windows 下的记录，不读取在 WSL 里运行的 Claude Code。
- 命令行工具不记录用 shell 命令写出的文件。回复里提到、并且在任务期间有改动的文件，会算作该任务写入的。
- 可执行文件、含宏的 Office 文件和旧版 `.doc`、`.xls`、`.ppt` 不从程序里打开，只能在文件夹中定位。
- 由脚本派出的任务按任务编号对应到 Claude 会话，并标为“推断归属”。

## 开发

```bash
uv sync
uv run claude-subagent-tree
uv run pytest
```

请用 uv 0.12.4 或更新版本：旧版在 Windows 上创建的 `pythonw.exe` 其实是控制台程序，启动时会多出一个黑框（[uv #19226](https://github.com/astral-sh/uv/issues/19226)）。升级 uv 后要删掉 `.venv` 重新执行 `uv sync`。

程序只运行一个，再次启动会切到已有窗口。开发时想另开一份，把环境变量 `CLAUDE_SUBAGENT_TREE_HOME` 指向另一个文件夹。

打包方法见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)
