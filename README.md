# unity-logs MCP Server

An MCP (Model Context Protocol) server that gives Claude Code direct access to
your Unity Editor.log file. Ask Claude things like:

- *"Check if there are any errors in the Unity log"*
- *"Show me the last 50 lines of the Unity log"*
- *"What happened in Unity after the last compile?"*

---

## What is MCP?

MCP is the protocol Claude Code uses to talk to external tools. You write a
small server (this file), register it with Claude Code, and from that point on
Claude can call your tools automatically whenever they're relevant. The server
runs as a local subprocess — no network required, no API keys, no cloud service.

---

## Prerequisites

- Python 3.10 or newer
- Unity installed and opened at least once (so the log file exists)

---

## Installation

**1. Create a virtual environment and install the MCP SDK**

Using a venv gives the server a self-contained, stable Python environment that
works the same regardless of which app or terminal launches Claude Code.

```bash
cd "path/to/Unity Console Log Reader"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # macOS / Linux
# .venv\Scripts\pip install -r requirements.txt  # Windows
```

**2. Register the server globally with Claude Code**

The `--scope user` flag writes the registration to your global Claude config
(`~/.claude.json`) so it is available in *every* Claude Code surface — the
desktop app, any terminal, VS Code's integrated terminal — without needing to
re-register per project. Claude Code handles starting and stopping the server
automatically; you never run it manually.

Use **absolute paths** for both the Python binary and the server script so the
registration works regardless of which directory Claude Code is opened from.

macOS / Linux:
```bash
claude mcp add --scope user unity-logs -- \
  "/absolute/path/to/Unity Console Log Reader/.venv/bin/python" \
  "/absolute/path/to/Unity Console Log Reader/server.py"
```

Windows:
```bash
claude mcp add --scope user unity-logs -- ^
  "C:\absolute\path\to\Unity Console Log Reader\.venv\Scripts\python.exe" ^
  "C:\absolute\path\to\Unity Console Log Reader\server.py"
```

**3. Verify it registered**

```bash
claude mcp list
```

You should see `unity-logs` in the list with a ✓ next to it. If you see ✗,
run the command above again — the most common cause is a typo in one of the paths.

---

## Available Tools

| Tool | What it does |
|---|---|
| `get_recent_logs(lines)` | Returns the last N lines of Editor.log (default: 100) |
| `get_errors_only()` | Scans the whole log and returns only error/exception lines with 2 lines of context each |
| `get_logs_since(marker)` | Returns everything after the last occurrence of a marker string |

---

## Log File Locations

The server detects your OS automatically:

| OS | Path |
|---|---|
| macOS | `~/Library/Logs/Unity/Editor.log` |
| Windows | `%LOCALAPPDATA%\Unity\Editor\Editor.log` |
| Linux | `~/.config/unity3d/Editor.log` |

---

## Usage Examples

Once registered, just talk to Claude naturally in Claude Code:

```
"Are there any null reference exceptions in the Unity log?"
→ Claude calls get_errors_only()

"Show me the last 200 lines of the Unity log"
→ Claude calls get_recent_logs(200)

"What happened after the last time Unity recompiled scripts?"
→ Claude calls get_logs_since("- Finished compile")
```

---

## Removing the Server

```bash
claude mcp remove unity-logs
```

---

## How the Code Works (Learning Notes)

The server is built with `FastMCP`, the high-level helper from the official
`mcp` Python SDK. Here's the full lifecycle:

1. **`FastMCP("unity-logs")`** — creates the server app object. The string is
   the display name Claude sees.

2. **`@mcp.tool()`** — this decorator registers a plain Python function as a
   callable tool. The function's docstring becomes the tool description that
   Claude reads to decide when to call it. The type annotations become the
   JSON Schema that defines what arguments are valid.

3. **`mcp.run()`** — starts the stdin/stdout event loop. Claude Code launches
   this script as a subprocess and sends JSON-RPC messages over its stdin;
   the server replies over stdout. This is why you must never `print()` to
   stdout in your tool functions — it would corrupt the protocol framing.

The three tools all delegate to `_read_log_lines()`, which resolves the
platform-correct log path and reads the file. Error handling is minimal by
design: if the file doesn't exist, a clear `FileNotFoundError` is raised and
MCP automatically surfaces that message back to Claude (and to you).
