#!/usr/bin/env python3
"""Devin PreToolUse hook: require one wheel lookup before the first build-like action.

The gate is deliberately small and host-local: it watches for the first action that
usually means "about to build or decide" (a new source file, a dependency install,
or plan hand-off), blocks it once with a wheel instruction, then opens for the rest
of the session. Running the wheel skill or one of its lookup commands also opens the gate.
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
CONTROL_OPERATORS = {";", "&", "&&", "|", "||", "|&"}
FILE_REDIRECTS = (">", ">>", "&>", "&>>", ">|")
REDIRECT_TARGET = re.compile(r"^(?:[0-9]+)?(>>?)(?!&)(.+)$")
USER_SLASH_WHEEL = re.compile(r"^/(?:[A-Za-z0-9_.-]+:)?wheel(?:\s|$)", re.I)
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PYTHON_EXE = re.compile(r"^python(?:\d(?:\.\d+)?)?$")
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


def command_start(tokens):
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if ASSIGNMENT.match(token) or token in ("sudo", "env", "command"):
            index += 1
            continue
        break
    return index


def script_args(tokens, script_name):
    start = command_start(tokens)
    if start >= len(tokens):
        return None
    if tokens[start].endswith(script_name):
        return tokens[start + 1:]
    exe = os.path.basename(tokens[start])
    if not PYTHON_EXE.fullmatch(exe):
        return None
    index = start + 1
    while index < len(tokens) and tokens[index].startswith("-") and tokens[index] != "-m":
        index += 1
    if index < len(tokens) and tokens[index].endswith(script_name):
        return tokens[index + 1:]
    return None


def registry_lookup(tokens):
    args = script_args(tokens, "wheel_registry.py")
    if args and args[0] == "find":
        return True
    args = script_args(tokens, "wheel_community.py")
    return bool(args and args_after_options(args))


def registry_grep(tokens):
    start = command_start(tokens)
    if start >= len(tokens) or os.path.basename(tokens[start]) not in ("grep", "rg"):
        return False
    return any(".wheel/registry.tsv" in token for token in tokens[start + 1:])


def skill_is_wheel(tool_input):
    name = str(tool_input.get("skill") or "").strip().lower().lstrip("/")
    return name == "wheel" or name.endswith(":wheel")


def ran_wheel(tool_name, tool_input):
    if tool_name == "exec":
        command = str(tool_input.get("command") or "")
        return any(registry_lookup(tokens) or registry_grep(tokens) for tokens in shell_tokens(command))
    if tool_name == "skill":
        return skill_is_wheel(tool_input)
    return False


def strip_shell_comment(line):
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char == "#" and (index == 0 or line[index - 1].isspace() or line[index - 1] in ";&|<>()"):
            return line[:index]
    return line


def lex_shell_line(line):
    """Tokenize one shell line closely enough for policy checks."""
    lexer = shlex.shlex(strip_shell_comment(line), posix=True, punctuation_chars=";&|><")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return line.split()


def heredoc_starts(line):
    tokens = lex_shell_line(line)
    starts = []
    for index, token in enumerate(tokens[:-1]):
        if token != "<<":
            continue
        delimiter = tokens[index + 1]
        strip_tabs = delimiter.startswith("-")
        if strip_tabs:
            delimiter = delimiter[1:]
        if re.fullmatch(r"[A-Za-z0-9_]+", delimiter):
            starts.append((delimiter, strip_tabs))
    return starts


def executable_shell(command):
    """Return command lines outside heredoc bodies."""
    output = []
    pending = []
    for line in (command or "").splitlines():
        if pending:
            delimiter, strip_tabs = pending[0]
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == delimiter:
                pending.pop(0)
            continue
        output.append(line)
        pending.extend(heredoc_starts(line))
    return "\n".join(output)


def shell_tokens(command):
    for line in executable_shell(command).splitlines():
        tokens = []
        for token in lex_shell_line(line):
            if token in CONTROL_OPERATORS:
                if tokens:
                    yield tokens
                    tokens = []
            else:
                tokens.append(token)
        if tokens:
            yield tokens


def args_after_options(args, valued=()):
    out = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in valued:
            index += 2
            continue
        if re.fullmatch(r"[0-9]+", arg) and index + 1 < len(args) and redirect_operator(args[index + 1]):
            index += 1
            continue
        if redirect_operator(arg):
            index += 2
            continue
        if not arg.startswith("-"):
            out.append(arg)
        index += 1
    return out


def help_requested(args):
    return "--help" in args or "-h" in args


def install_command(command):
    for tokens in shell_tokens(command):
        tokens = tokens[command_start(tokens):]
        if len(tokens) < 2:
            continue
        exe, sub = os.path.basename(tokens[0]), tokens[1]
        rest = tokens[2:]
        if exe in ("npm", "pnpm", "yarn", "bun") and sub in ("install", "i", "ci") and not help_requested(rest):
            return True
        if exe in ("npm", "pnpm", "yarn", "bun") and sub == "add" and args_after_options(rest):
            return True
        if exe in ("pip", "pip3") and sub == "install" and not help_requested(rest):
            return True
        if exe in ("python", "python3") and len(tokens) >= 4 and tokens[1:3] == ["-m", "pip"] \
                and tokens[3] == "install" and not help_requested(tokens[4:]):
            return True
        if exe == "brew" and sub == "install" and args_after_options(rest):
            return True
        if exe == "cargo" and sub == "add" and args_after_options(rest):
            return True
        if exe == "uv" and sub == "add" and args_after_options(rest):
            return True
        if exe == "uv" and sub == "pip" and len(tokens) >= 3 and tokens[2] == "install" \
                and not help_requested(tokens[3:]):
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
        return list(redirect_paths(command))
    return []


def redirect_operator(token):
    return bool(token) and all(char in "<>&|" for char in token) and any(char in "<>" for char in token)


def tee_paths(args):
    index = 0
    while index < len(args):
        arg = args[index]
        if re.fullmatch(r"[0-9]+", arg) and index + 1 < len(args) and redirect_operator(args[index + 1]):
            index += 1
            continue
        if redirect_operator(arg):
            index += 2
            continue
        if not arg.startswith("-"):
            yield arg
        index += 1


def redirect_paths(command):
    for tokens in shell_tokens(command):
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token in FILE_REDIRECTS and index + 1 < len(tokens):
                yield tokens[index + 1]
                index += 2
                continue
            match = REDIRECT_TARGET.match(token)
            if match:
                yield match.group(2)
            index += 1
        start = command_start(tokens)
        if start < len(tokens) and os.path.basename(tokens[start]) == "tee":
            yield from tee_paths(tokens[start + 1:])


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
