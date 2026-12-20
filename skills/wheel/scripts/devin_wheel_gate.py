#!/usr/bin/env python3
"""Devin PreToolUse hook: require one wheel lookup before the first build-like action.

The gate is deliberately small and host-local: it watches for the first action that
usually means "about to build or decide" (a new source file, a dependency install,
or plan hand-off), blocks it once with a wheel instruction, then opens for the rest
of the session. Running the wheel skill or its registry lookup also opens the gate.
It never edits input and fails open on any error.
"""
import json
import os
import re
import shlex
import sys
import time

STALE_SECONDS = 6 * 3600
DOC_SUFFIXES = (".md", ".txt", ".rst")
TEST_PATH = re.compile(r"(?:^|/)(?:tests?/|test_[^/]*$|[^/]*[._]test\.[^/]*$)", re.I)
ADD_FILE = re.compile(r"^\*\*\* Add File: *(.+?) *$", re.M)
HEREDOC = re.compile(r"<<-?\s*['\"]?\w")
SEGMENT = re.compile(r";|&&|\|\||\$\(|`")
REDIRECT = re.compile(r"(?:(?<![0-9&>])>(?![>&])|\btee\s+(?:-a\s+)?)\s*['\"]?([^\s'\";|&<>]+)")
USER_SLASH_WHEEL = re.compile(r"(?:^|\s)/(?:[A-Za-z0-9_.-]+:)?wheel(?:\s|$)", re.I)
REASON = (
    "wheel gate: this is a build, dependency, or decision step, and no prior-art "
    "search has run in this Devin session. Invoke the wheel skill first "
    "(/wheel:wheel when installed as the Devin plugin). If you already know wheel "
    "has nothing to add, say so in one line and retry; this gate opens after one block."
)


def state_dir():
    override = os.environ.get("WHEEL_GATE_STATE_DIR")
    if override:
        return override
    plugin_data = os.environ.get("PLUGIN_DATA")
    if plugin_data:
        return os.path.join(plugin_data, "wheel-gate")
    return os.path.expanduser("~/.wheel/devin-gate")


def session_key(session_id):
    return re.sub(r"[^A-Za-z0-9_-]", "", str(session_id or "")) or "unknown"


def seen_path(session_id):
    return os.path.join(state_dir(), "seen-%s" % session_key(session_id))


def mark_seen(session_id):
    path = seen_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(str(time.time()))


def fresh_seen(session_id):
    try:
        return time.time() - os.stat(seen_path(session_id)).st_mtime <= STALE_SECONDS
    except OSError:
        return False


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def ran_wheel(tool_name, tool_input):
    if tool_name == "exec":
        command = str(tool_input.get("command") or "")
        return "wheel_registry.py" in command or ".wheel/registry.tsv" in command
    if tool_name == "skill":
        text = " ".join(strings(tool_input)).lower()
        return "wheel" in text
    return False


def shell_tokens(command):
    parts = re.split(r"&&|\|\||[;|\n]", command or "")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        try:
            yield shlex.split(part)
        except ValueError:
            yield part.split()


def args_after_options(args, valued=()):
    out = []
    skip = 0
    for arg in args:
        if skip:
            skip -= 1
            continue
        if arg in valued:
            skip = 1
            continue
        if arg.startswith("-"):
            continue
        out.append(arg)
    return out


def install_command(command):
    for tokens in shell_tokens(command):
        while tokens and (("=" in tokens[0] and not tokens[0].startswith("-")) or tokens[0] in ("sudo", "env")):
            tokens = tokens[1:]
        if len(tokens) < 2:
            continue
        exe, sub = tokens[0], tokens[1]
        rest = tokens[2:]
        if exe in ("npm", "pnpm", "yarn", "bun") and sub in ("install", "i", "add") and args_after_options(rest):
            return True
        if exe in ("pip", "pip3") and sub == "install" and args_after_options(rest, ("-r", "--requirement")):
            return True
        if exe in ("python", "python3") and len(tokens) >= 5 and tokens[1:3] == ["-m", "pip"] \
                and tokens[3] == "install" and args_after_options(tokens[4:], ("-r", "--requirement")):
            return True
        if exe == "brew" and sub == "install" and args_after_options(rest):
            return True
        if exe == "cargo" and sub == "add" and args_after_options(rest):
            return True
        if exe == "go" and sub == "get" and args_after_options(rest):
            return True
    return False


def new_paths(tool_name, tool_input):
    if tool_name == "write":
        return [str(tool_input.get("file_path") or tool_input.get("path") or "")]
    if tool_name == "apply_patch" or tool_name.endswith("apply_patch"):
        return [path for text in strings(tool_input) for path in ADD_FILE.findall(text)]
    if tool_name == "exec":
        command = str(tool_input.get("command") or "")
        return [
            path
            for line in command.splitlines()
            if HEREDOC.search(line)
            for segment in SEGMENT.split(line)
            if HEREDOC.search(segment)
            for path in REDIRECT.findall(segment)
        ]
    return []


def is_new_source(path, project_dir):
    if not path or path.lower().endswith(DOC_SUFFIXES) or TEST_PATH.search(path):
        return False
    full = os.path.expandvars(os.path.expanduser(path))
    if not os.path.isabs(full) and project_dir:
        full = os.path.join(project_dir, full)
    return not os.path.exists(full)


def is_gated(tool_name, tool_input, project_dir):
    if tool_name == "exit_plan_mode":
        return True
    if tool_name == "exec" and install_command(str(tool_input.get("command") or "")):
        return True
    return any(is_new_source(path, project_dir) for path in new_paths(tool_name, tool_input))


def block():
    return {"decision": "block", "reason": REASON}


def hook(raw):
    if os.environ.get("WHEEL_DEVIN_GATE") == "0":
        return None
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        return None
    tool_name = str(data.get("tool_name") or "")
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    session_id = data.get("session_id")

    if data.get("hook_event_name") == "UserPromptSubmit":
        if USER_SLASH_WHEEL.search(str(data.get("prompt") or "")):
            try:
                mark_seen(session_id)
            except OSError:
                pass
        return None

    if ran_wheel(tool_name, tool_input):
        try:
            mark_seen(session_id)
        except OSError:
            pass
        return None
    project_dir = str(data.get("cwd") or os.environ.get("DEVIN_PROJECT_DIR") or "")
    if not is_gated(tool_name, tool_input, project_dir):
        return None
    if fresh_seen(session_id):
        return None
    try:
        mark_seen(session_id)
    except OSError:
        return None  # cannot remember the first block -> fail open
    return block()


def main():
    try:
        result = hook(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        result = None  # fail open
    if result is not None:
        sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
