"""
Unity Console Log Reader — MCP Server
======================================
Exposes Unity's Editor.log file as three tools that Claude Code can call.

HOW MCP WORKS (quick mental model)
------------------------------------
Claude Code acts as an MCP *client*. This file is an MCP *server*. When you
register the server with `claude mcp add`, Claude Code launches this script as
a subprocess and speaks to it over stdin/stdout using the Model Context Protocol
(a JSON-RPC-based wire format). You never call this server yourself — Claude
calls it on your behalf whenever it decides one of the exposed tools is useful.

THE BOILERPLATE EXPLAINED (read top-to-bottom)
------------------------------------------------
1. Create a `FastMCP` instance  → this is your "app object", like Flask's `app`
2. Decorate plain Python functions with `@mcp.tool()`  → each decorated function
   becomes a callable tool that Claude can see and invoke
3. Call `mcp.run()` at the bottom  → starts the stdio event loop that handles
   the JSON-RPC handshake, tool-list requests, and tool calls
"""

import platform
import sys
from pathlib import Path

# `mcp` is the official Anthropic Python SDK for building MCP servers.
# `FastMCP` is the high-level helper class — it handles all the protocol
# boilerplate so you only have to write the tool logic.
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# 1. Create the server instance
#    The string argument is the server's display name — Claude Code shows
#    this name in its UI when listing available MCP servers.
# ---------------------------------------------------------------------------
mcp = FastMCP("unity-logs")


# ---------------------------------------------------------------------------
# HELPER — resolve the Editor.log path for the current OS
# ---------------------------------------------------------------------------
def _get_log_path() -> Path:
    """Return the platform-appropriate path to Unity's Editor.log."""
    system = platform.system()

    if system == "Darwin":  # macOS
        return Path.home() / "Library" / "Logs" / "Unity" / "Editor.log"

    if system == "Windows":
        # LOCALAPPDATA is always set on Windows (e.g. C:\Users\You\AppData\Local)
        import os
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        return Path(local_app_data) / "Unity" / "Editor" / "Editor.log"

    # Linux — Unity Hub installs logs here by default
    return Path.home() / ".config" / "unity3d" / "Editor.log"


def _read_log_lines() -> list[str]:
    """
    Read Editor.log and return all lines as a list.

    Raises FileNotFoundError with a helpful message if the log doesn't exist
    (e.g. Unity has never been opened on this machine, or the path is wrong).
    """
    log_path = _get_log_path()

    if not log_path.exists():
        raise FileNotFoundError(
            f"Unity Editor.log not found at: {log_path}\n"
            "Make sure Unity has been opened at least once on this machine."
        )

    # Unity writes logs in UTF-8, but may occasionally emit bytes that aren't
    # valid UTF-8 (e.g. from native plugin output). `errors="replace"` keeps
    # us from crashing on those bytes by substituting the replacement character.
    return log_path.read_text(encoding="utf-8", errors="replace").splitlines()


# ---------------------------------------------------------------------------
# 2. Tool definitions
#    Each function decorated with @mcp.tool() becomes a tool that Claude can
#    discover and call. The docstring becomes the tool's description — write
#    it clearly because Claude reads it to decide *when* to call the tool.
#    Type annotations become the tool's parameter schema (JSON Schema under
#    the hood), so Claude knows what arguments to pass.
# ---------------------------------------------------------------------------

@mcp.tool()
def get_recent_logs(lines: int = 100) -> str:
    """
    Return the last N lines of the Unity Editor.log file.

    Use this to get a quick snapshot of recent Unity activity, including
    compile output, play-mode messages, and asset import results.

    Args:
        lines: Number of lines to return from the end of the log (default 100).
    """
    all_lines = _read_log_lines()

    # Clamp to the actual file length so we never ask for more than exists
    tail = all_lines[-lines:] if lines < len(all_lines) else all_lines

    log_path = _get_log_path()
    header = f"[unity-logs] Last {len(tail)} lines from {log_path}\n{'─' * 60}\n"
    return header + "\n".join(tail)


@mcp.tool()
def get_errors_only() -> str:
    """
    Scan the Unity Editor.log and return only lines that look like errors,
    exceptions, or stack-trace frames.

    Use this when you want to quickly find what went wrong in Unity without
    reading the entire log. Returns context lines (the error line plus the
    two lines immediately after it) so you can see the surrounding message.
    """
    all_lines = _read_log_lines()

    # Keywords that indicate an error or stack-trace line in Unity's log format.
    # Unity's own logging uses these exact prefixes; the stack-trace lines
    # typically start with whitespace followed by "at " or "  at ".
    ERROR_MARKERS = (
        "error",
        "exception",
        "traceback",
        "   at ",          # C# stack-trace frames
        "  at ",           # alternate indentation
        "nullreferenceexception",
        "missingreferenceexception",
        "indexoutofrangeexception",
        "unhandledexception",
        "failed",
        "fatal",
    )

    result_lines: list[str] = []
    seen_indices: set[int] = set()

    for i, line in enumerate(all_lines):
        lower = line.lower()
        if any(marker in lower for marker in ERROR_MARKERS):
            # Include the matching line plus up to 2 lines of context after it
            for j in range(i, min(i + 3, len(all_lines))):
                if j not in seen_indices:
                    result_lines.append(all_lines[j])
                    seen_indices.add(j)
            result_lines.append("")  # blank line between error blocks

    if not result_lines:
        return "[unity-logs] No errors or exceptions found in the log."

    log_path = _get_log_path()
    header = (
        f"[unity-logs] Errors/exceptions from {log_path} "
        f"({len(seen_indices)} matching lines)\n{'─' * 60}\n"
    )
    return header + "\n".join(result_lines)


@mcp.tool()
def get_logs_since(marker: str) -> str:
    """
    Return only the log lines that appear *after* a given marker string.

    This is useful for seeing only new log output since a known point in time.
    For example, you can pass the first line of the last compile block as the
    marker to see only what happened after that compile.

    The marker is searched as a substring (case-sensitive). The first matching
    line is used as the boundary; everything after it is returned.

    Args:
        marker: A substring to search for in the log. Lines after the *last*
                occurrence of this marker will be returned.
    """
    all_lines = _read_log_lines()

    # Find the *last* occurrence so we get the most-recent "since this point"
    # rather than a very old occurrence that would return almost the whole log.
    last_index = -1
    for i, line in enumerate(all_lines):
        if marker in line:
            last_index = i

    if last_index == -1:
        return (
            f"[unity-logs] Marker not found in log: {marker!r}\n"
            "Try a different substring, or use get_recent_logs() to browse the log."
        )

    after = all_lines[last_index + 1 :]

    if not after:
        return f"[unity-logs] Marker found at the very end of the log — no new lines after it."

    log_path = _get_log_path()
    header = (
        f"[unity-logs] {len(after)} lines after marker {marker!r}\n"
        f"(from {log_path})\n{'─' * 60}\n"
    )
    return header + "\n".join(after)


# ---------------------------------------------------------------------------
# 3. Entry point
#    `mcp.run()` starts the stdio transport loop. Claude Code will launch this
#    script with `python server.py` and communicate over its stdin/stdout.
#    Nothing is printed to stdout outside of this loop — doing so would corrupt
#    the JSON-RPC framing and break the protocol.
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run()
