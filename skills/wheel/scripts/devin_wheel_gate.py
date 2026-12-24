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
import sys
import time

STALE_SECONDS = 6 * 3600
DOC_SUFFIXES = (".md", ".txt", ".rst")
TEST_PATH = re.compile(r"(?:^|/)(?:tests?/|test_[^/]*$|[^/]*[._]test\.[^/]*$)", re.I)
ADD_FILE = re.compile(r"^\*\*\* Add File: *(.+?) *$", re.M)
CONTROL_OPERATORS = {";", "&", "&&", "|", "||", "|&"}
FILE_REDIRECTS = (">", ">>", "&>", "&>>", ">|", "<>")
USER_SLASH_WHEEL = re.compile(r"^/(?:[A-Za-z0-9_.-]+:)?wheel(?:\s|$)", re.I)
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PYTHON_EXE = re.compile(r"^python(?:\d(?:\.\d+)?)?$")
UNKNOWN_CD = object()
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


def redirect_operator(token):
    bare = re.sub(r"^[0-9]+", "", token)
    return bool(bare) and all(char in "<>&|" for char in bare) and any(char in "<>" for char in bare)


def output_redirect(token):
    return re.sub(r"^[0-9]+", "", token) in FILE_REDIRECTS


def command_words(tokens):
    """Return words with shell redirections and their targets removed."""
    out = []
    index = 0
    while index < len(tokens):
        token, kind = tokens[index]
        if kind == "op":
            if redirect_operator(token) and index + 1 < len(tokens) and tokens[index + 1][1] == "word":
                index += 2
            else:
                index += 1
            continue
        out.append(token)
        index += 1
    return out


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
    tokens = command_words(tokens)
    start = command_start(tokens)
    if start >= len(tokens):
        return None
    if os.path.basename(tokens[start]) == script_name:
        return tokens[start + 1:]
    exe = os.path.basename(tokens[start])
    if not PYTHON_EXE.fullmatch(exe):
        return None
    index = start + 1
    while index < len(tokens) and tokens[index].startswith("-") and tokens[index] != "-m":
        index += 1
    if index < len(tokens) and os.path.basename(tokens[index]) == script_name:
        return tokens[index + 1:]
    return None


def registry_lookup(tokens):
    args = script_args(tokens, "wheel_registry.py")
    if args and args[0] == "find":
        return True
    args = script_args(tokens, "wheel_community.py")
    return bool(args and args_after_options(args))


def registry_grep(tokens):
    tokens = command_words(tokens)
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


def lex_shell(text):
    """Tokenize shell text, preserving the difference between words and operators."""
    tokens = []
    buf = []
    quote = None
    has_word = False
    at_word_start = True
    index = 0

    def flush_word():
        nonlocal buf, has_word, at_word_start
        if buf or has_word:
            tokens.append(("".join(buf), "word"))
        buf = []
        has_word = False
        at_word_start = True

    while index < len(text):
        char = text[index]
        if quote == "'":
            if char == "'":
                quote = None
            else:
                buf.append(char)
            index += 1
            continue
        if quote == '"':
            if char == "\\" and index + 1 < len(text) and text[index + 1] in ('"', "\\", "$", "`", "\n"):
                if text[index + 1] != "\n":
                    buf.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                quote = None
            else:
                buf.append(char)
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            has_word = True
            at_word_start = False
            index += 1
            continue
        if char == "\\":
            if index + 1 < len(text):
                if text[index + 1] != "\n":
                    buf.append(text[index + 1])
                    has_word = True
                    at_word_start = False
                index += 2
            else:
                buf.append(char)
                has_word = True
                at_word_start = False
                index += 1
            continue
        if char == "#" and at_word_start:
            while index < len(text) and text[index] != "\n":
                index += 1
            continue
        if char in " \t\r":
            flush_word()
            index += 1
            continue
        if char == "\n":
            flush_word()
            tokens.append((";", "op"))
            index += 1
            continue
        if char in ";&|><":
            end = index + 1
            while end < len(text) and text[end] in ";&|><":
                end += 1
            operator = text[index:end]
            if char in "<>" and buf and all(char.isdigit() for char in buf):
                tokens.append(("".join(buf) + operator, "op"))
                buf = []
                has_word = False
            else:
                flush_word()
                tokens.append((operator, "op"))
            at_word_start = True
            index = end
            continue
        buf.append(char)
        has_word = True
        at_word_start = False
        index += 1
    flush_word()
    return tokens


def heredoc_starts(line):
    tokens = lex_shell(line)
    starts = []
    for index, (token, kind) in enumerate(tokens[:-1]):
        if kind != "op" or re.sub(r"^[0-9]+", "", token) != "<<":
            continue
        delimiter, delimiter_kind = tokens[index + 1]
        if delimiter_kind != "word":
            continue
        strip_tabs = delimiter.startswith("-")
        if strip_tabs:
            delimiter = delimiter[1:]
        if re.fullmatch(r"[A-Za-z0-9_.-]+", delimiter):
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


def shell_segments(command):
    tokens = []
    separator = None
    for token, kind in lex_shell(executable_shell(command)):
        if kind == "op" and token in CONTROL_OPERATORS:
            if tokens:
                yield tokens, separator
                separator = token
            elif not (token == ";" and separator in ("&&", "||", "|", "|&")):
                separator = token
            tokens = []
        else:
            tokens.append((token, kind))
    if tokens:
        yield tokens, separator


def shell_tokens(command):
    for tokens, _separator in shell_segments(command):
        yield tokens


def args_after_options(args, valued=()):
    out = []
    skip = 0
    options_done = False
    for arg in args:
        if skip:
            skip -= 1
            continue
        if not options_done and arg == "--":
            options_done = True
            continue
        if not options_done and arg in valued:
            skip = 1
            continue
        if options_done or not arg.startswith("-"):
            out.append(arg)
    return out


def help_requested(args):
    return "--help" in args or "-h" in args


def install_command(command):
    for tokens in shell_tokens(command):
        tokens = command_words(tokens)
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
        if PYTHON_EXE.fullmatch(exe) and len(tokens) >= 4 and tokens[1:3] == ["-m", "pip"] \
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
    """每個目標回一組候選路徑；全部候選都不存在才算新檔。"""
    if tool_name == "write":
        return [[str(tool_input.get("file_path") or tool_input.get("path") or "")]]
    if tool_name == "apply_patch" or tool_name.endswith("apply_patch"):
        return [[path] for text in strings(tool_input) for path in ADD_FILE.findall(text)]
    if tool_name == "exec":
        command = str(tool_input.get("command") or "")
        return adjusted_redirect_paths(command)
    return []


def command_token_start(tokens):
    index = 0
    while index < len(tokens):
        token, kind = tokens[index]
        if kind == "word" and (ASSIGNMENT.match(token) or token in ("sudo", "env", "command")):
            index += 1
            continue
        break
    return index


def tee_paths(tokens):
    index = 0
    while index < len(tokens):
        token, kind = tokens[index]
        if kind == "op":
            if redirect_operator(token):
                index += 2
            else:
                index += 1
            continue
        if re.fullmatch(r"[0-9]+", token) and index + 1 < len(tokens) \
                and tokens[index + 1][1] == "op" and redirect_operator(tokens[index + 1][0]):
            index += 1
            continue
        if not token.startswith("-"):
            yield token
        index += 1


def segment_redirect_paths(tokens):
    for index, (token, kind) in enumerate(tokens[:-1]):
        if kind == "op" and output_redirect(token) and tokens[index + 1][1] == "word":
            yield tokens[index + 1][0]
    start = command_token_start(tokens)
    if start < len(tokens) and tokens[start][1] == "word" and os.path.basename(tokens[start][0]) == "tee":
        yield from tee_paths(tokens[start + 1:])


def redirect_paths(command):
    for tokens in shell_tokens(command):
        yield from segment_redirect_paths(tokens)


def cd_target(tokens):
    args = command_words(tokens)
    index = 0
    while index < len(args) and ASSIGNMENT.match(args[index]):
        index += 1
    if index >= len(args) or args[index] != "cd":
        return None
    rest = args[index + 1:]
    if len(rest) == 1 and not any(char in rest[0] for char in "$`?*["):
        return rest[0]
    return UNKNOWN_CD


def resolve_cd(base, target):
    if os.path.isabs(os.path.expandvars(os.path.expanduser(target))):
        return target
    if base is UNKNOWN_CD:
        return UNKNOWN_CD
    if base is None:
        return target
    return os.path.join(base, target)


MAX_CWDS = 16


def merge_cwds(*groups):
    """聯集各組可能的工作目錄；任一組不明或太多就整體不明。"""
    if any(group is UNKNOWN_CD for group in groups):
        return UNKNOWN_CD
    merged = list(dict.fromkeys(cwd for group in groups for cwd in group))
    return merged if len(merged) <= MAX_CWDS else UNKNOWN_CD


def cd_cwds(cwds, target):
    if target is UNKNOWN_CD:
        return UNKNOWN_CD
    if os.path.isabs(os.path.expandvars(os.path.expanduser(target))):
        return [target]
    if cwds is UNKNOWN_CD:
        return UNKNOWN_CD
    return merge_cwds([resolve_cd(cwd, target) for cwd in cwds])


def adjusted_redirect_paths(command):
    """每個寫入目標回一組候選路徑：cd 成敗不明時，兩個目錄都要算進去。"""
    segments = list(shell_segments(command))
    pipe_separators = {"|", "|&"}
    list_separators = pipe_separators | {"&&", "||"}
    success = possible = [None]  # None = 原目錄；success 只算前段成功的情況
    carried = None  # || 左側成功時會略過右側
    pipeline_cwd = [None]
    before_list = (success, possible)
    adjusted = []
    for index, (tokens, separator) in enumerate(segments):
        next_separator = segments[index + 1][1] if index + 1 < len(segments) else None
        in_pipeline = separator in pipe_separators or next_separator in pipe_separators
        if separator not in list_separators:
            before_list = (possible, possible)

        if separator in pipe_separators:
            cwds = pipeline_cwd
        else:
            cwds = success if separator == "&&" else possible
            carried = success if separator == "||" else None
            pipeline_cwd = cwds

        for path in segment_redirect_paths(tokens):
            expanded = os.path.expandvars(os.path.expanduser(path))
            if os.path.isabs(expanded):
                adjusted.append([path])
            elif cwds is not UNKNOWN_CD:
                adjusted.append([path if cwd is None else os.path.join(cwd, path) for cwd in cwds])

        success = cwds
        if not in_pipeline:
            target = cd_target(tokens)
            if target is not None:
                success = cd_cwds(cwds, target)
                possible = merge_cwds(possible, success)
        if carried is not None:
            success = merge_cwds(carried, success)
        if next_separator == "&":  # 整串 && / || 都在背景子 shell，不影響前景目錄
            success, possible = before_list
    return adjusted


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
    return any(all(is_new_source(path, project_dir) for path in paths) for paths in new_paths(tool_name, tool_input))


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
