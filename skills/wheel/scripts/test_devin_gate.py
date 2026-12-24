#!/usr/bin/env python3
"""Self-check for the Devin PreToolUse wheel gate."""
import json
import os
import subprocess
import sys
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = HERE / "devin_wheel_gate.py"
CHECKS, FAILS = [], []


def check(cond, label):
    CHECKS.append(label)
    if not cond:
        FAILS.append(label)


def run_gate(payload, state_dir, project_dir, extra_env=None):
    env = dict(os.environ)
    env["WHEEL_GATE_STATE_DIR"] = str(state_dir)
    env["DEVIN_PROJECT_DIR"] = str(project_dir)
    env.pop("WHEEL_DEVIN_GATE", None)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, str(GATE)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    try:
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        out = {"decode-error": proc.stdout}
    return proc.returncode, out, proc.stderr


def payload(tool_name, tool_input=None, session_id="s1"):
    return {"session_id": session_id, "tool_name": tool_name, "tool_input": tool_input or {}}


def main():
    check(GATE.is_file(), "Devin gate script exists")
    if not GATE.is_file():
        print("FAIL  Devin gate script exists")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()

        new_file = project / "src" / "new.py"
        rc, out, err = run_gate(payload("write", {"file_path": str(new_file)}), state, project)
        check(rc == 0 and out.get("decision") == "block" and "wheel" in out.get("reason", "").lower(),
              "first new source file is blocked with a wheel instruction")
        rc, out, err = run_gate(payload("write", {"file_path": str(new_file)}), state, project)
        check(rc == 0 and out == {}, "second gated write after a block is allowed (escape valve)")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        existing = project / "existing.py"
        existing.write_text("print('ok')\n", encoding="utf-8")
        rc, out, err = run_gate(payload("write", {"file_path": str(existing)}), state, project)
        check(out == {}, "overwriting an existing file is not gated")
        note = project / "note.md"
        rc, out, err = run_gate(payload("write", {"file_path": str(note)}), state, project)
        check(out == {}, "new markdown notes are not gated")
        test_file = project / "tests" / "test_new.py"
        rc, out, err = run_gate(payload("write", {"file_path": str(test_file)}), state, project)
        check(out == {}, "new test files are not gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "dependency installation is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "python3 skills/wheel/scripts/wheel_registry.py audit"}), state, project)
        check(out == {}, "registry audit itself is allowed")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "registry audit does not open the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "cat ~/.wheel/registry.tsv"}), state, project)
        check(out == {}, "reading the registry file is allowed")
        rc, out, err = run_gate(payload("exec", {"command": "uv add requests"}), state, project)
        check(out.get("decision") == "block", "reading the registry file does not open the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "python3 skills/wheel/scripts/wheel_registry.py find date"}), state, project)
        check(out == {}, "running the wheel registry lookup itself is allowed")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after.py")}), state, project)
        check(out == {}, "wheel lookup marks the session seen and later writes pass")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "grep -iF -e date ~/.wheel/registry.tsv | tail -5"}), state, project)
        check(out == {}, "the documented registry grep fallback is observed")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after_grep.py")}), state, project)
        check(out == {}, "registry grep fallback opens the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "uv add requests"}), state, project)
        check(out.get("decision") == "block", "uv dependency installation is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "uv pip install requests"}), state, project)
        check(out.get("decision") == "block", "uv pip installation is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "npm install"}), state, project)
        check(out.get("decision") == "block", "bare package-manager installation is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "pip install -r requirements.txt"}), state, project)
        check(out.get("decision") == "block", "requirements-file installation is gated")
        rc, out, err = run_gate(payload("exec", {"command": "pip install --help"}, "help-session"), state, project)
        check(out == {}, "package-manager help output is not gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        example = "echo 'python3 skills/wheel/scripts/wheel_registry.py find date'"
        rc, out, err = run_gate(payload("exec", {"command": example}), state, project)
        check(out == {}, "echoing a registry lookup example is allowed")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "echoed registry lookup examples do not open the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "echo grep ~/.wheel/registry.tsv"}), state, project)
        check(out == {}, "echoing a registry grep example is allowed")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "echoed grep examples do not open the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("skill", {"skill": "wheel", "command": "invoke"}), state, project)
        check(out == {}, "invoking the wheel skill is allowed")
        rc, out, err = run_gate(payload("exit_plan_mode", {}), state, project)
        check(out == {}, "skill invocation marks the session seen and plan hand-off passes")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("skill", {"skill": "pinwheel", "command": "invoke"}), state, project)
        check(out == {}, "a different skill with wheel in its name is allowed")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "pinwheel.py")}), state, project)
        check(out.get("decision") == "block", "skill names only open the gate on exact wheel identifiers")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exit_plan_mode", {}), state, project)
        check(out.get("decision") == "block", "plan hand-off is gated before wheel")
        rc, out, err = run_gate(payload("exit_plan_mode", {}), state, project)
        check(out == {}, "plan hand-off escape valve opens after one block")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        heredoc = "cat > new.py <<'PY'\nprint('x')\nPY"
        rc, out, err = run_gate(payload("exec", {"command": heredoc}), state, project)
        check(out.get("decision") == "block", "shell heredoc creating a new source file is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        one_line = "printf '%s\n' 'print(1)' > hello.py"
        rc, out, err = run_gate(payload("exec", {"command": one_line}), state, project)
        check(out.get("decision") == "block", "shell redirection creating a new source file is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "echo tee tee_example.py"}), state, project)
        check(out == {}, "echoing tee text is not treated as a file write")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "echo foo#bar > hash.py"}), state, project)
        check(out.get("decision") == "block", "hash text inside a shell word does not hide redirection")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "echo hi # npm install lodash"}), state, project)
        check(out == {}, "shell comments are not treated as executed commands")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "commands inside shell comments do not consume the reminder")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "printf '%s %s\n' '>' 10"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "a quoted redirection operator is treated as output text")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "quoted redirection text does not consume the reminder")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        subdir = project / "subdir"
        subdir.mkdir(parents=True)
        existing = subdir / "existing.py"
        existing.write_text("print('ok')\n", encoding="utf-8")
        cmd = "cd subdir && printf '\n' >> existing.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "relative shell paths after a simple cd resolve in the destination directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        (project / "subdir").mkdir()
        cmd = "cd subdir && printf 'print(1)\n' > new.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "new relative shell paths after a simple cd are still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "python3 skills/wheel/scripts/wheel_registry.py " + "\\" + "\n  find date"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "an indented line-continued registry lookup is observed")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "continued.py")}), state, project)
        check(out == {}, "line-continued registry lookup opens the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "python3 skills/wheel/scripts/wheel_community.py --help > wheel-help.txt"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "saving wheel help is not a lookup")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after_help.py")}), state, project)
        check(out.get("decision") == "block", "first source write after saved help is still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "uv add --help > uv-add-help.txt"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "saving uv add help is not an install")
        rc, out, err = run_gate(payload("exec", {"command": "uv add requests"}), state, project)
        check(out.get("decision") == "block", "the first real install after saved help is still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "python3 skills/wheel/scripts/wheel_community.py 2>community-errors.txt"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "an adjacent stderr fd is not a lookup query")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after_fd.py")}), state, project)
        check(out.get("decision") == "block", "first source write after stderr redirect is still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "cat 0<<'EOF' > lookup.sh\npython3 skills/wheel/scripts/wheel_registry.py find date\nEOF"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "a lookup example inside a numbered heredoc does not observe wheel")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        (project / "notes.md").write_text("notes\n", encoding="utf-8")
        cmd = "cat 0<<'EOF' > notes.md\nnpm install lodash\nEOF"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "an install example inside a numbered heredoc is not an install")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "the first real install after a numbered heredoc is still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = 'cd "$dir" && printf "print(1)\n" > maybe-new.py'
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "an unknown cd target does not use the original directory as evidence")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after_dynamic_cd.py")}), state, project)
        check(out.get("decision") == "block", "first source write after an unknown cd is still gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "uv add -- requests"}), state, project)
        check(out.get("decision") == "block", "packages after an option terminator still count")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("exec", {"command": "cat <> created.py"}), state, project)
        check(out.get("decision") == "block", "read-write redirection that creates a source file is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        (project / "app").mkdir(parents=True)
        cmd = "cd app 2>&1 && printf '%s\n' 'print(1)' > new.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "cd with stderr duplication still gates a new file in the target directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        app = project / "app"
        app.mkdir(parents=True)
        (project / "err.log").write_text("old\n", encoding="utf-8")
        (app / "existing.py").write_text("print(1)\n", encoding="utf-8")
        cmd = "cd app 2>err.log && printf '\n' >> existing.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "the cd command's own redirect stays in the original directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        nested = project / "a" / "b"
        nested.mkdir(parents=True)
        (nested / "existing.py").write_text("print(1)\n", encoding="utf-8")
        cmd = "cd a && cd b && printf '\n' >> existing.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "chained simple cd commands use the final directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        (project / "app").mkdir(parents=True)
        cmd = "cd app &&\nprintf '%s\n' 'print(1)' > new.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "a newline after && keeps the cd target for the next command")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        (project / "app").mkdir(parents=True)
        cmd = "cd app && printf '%s\n' 'print(1)' | tee new.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "pipeline tee output inherits the pipeline working directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        (project / "app").mkdir(parents=True)
        cmd = "cd app && printf '%s\n' 'print(1)' | cat > new.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "pipeline tail redirection inherits the pipeline working directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        (project / "app").mkdir()
        (project / "existing.py").write_text("print(1)\n", encoding="utf-8")
        cmd = "cd app | cat && printf '\n' >> existing.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "cd inside a pipeline does not change the parent directory")

    cd_cases = [
        ("cd app && sleep 1 & printf x > new.py", True, "a cd inside a backgrounded && list does not hide a foreground write"),
        ("cd app && sleep 1 & printf x >> root.py", False, "a cd inside a backgrounded && list keeps the foreground directory"),
        ("mkdir -p app && cd app\nprintf x > new.py", True, "a newline after cd still gates a file missing from both directories"),
        ("mkdir -p app && cd app\nprintf x >> existing.py", False, "a newline after cd accepts a file found in the target directory"),
        ("cd app\nprintf x >> root.py", False, "a newline after cd accepts a file found in the original directory"),
        ("cd app || cd other && printf x >> existing.py", False, "|| keeps the directory reached by its left side"),
        ('cd "$dir"\nprintf x > new.py', False, "an unknown cd before a newline stays unknown"),
    ]
    for cmd, blocked, label in cd_cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            (project / "app").mkdir(parents=True)
            (project / "app" / "existing.py").write_text("print(1)\n", encoding="utf-8")
            (project / "root.py").write_text("print(1)\n", encoding="utf-8")
            rc, out, err = run_gate(payload("exec", {"command": cmd}), root / "state", project)
            check((out.get("decision") == "block") is blocked, label)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        app = project / "app"
        app.mkdir(parents=True)
        (app / "existing.py").write_text("print(1)\n", encoding="utf-8")
        cmd = "test -d app && cd app && printf '\n' >> existing.py"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out == {}, "cd later in an initial && chain still sets the working directory")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        target = project / "absolute-new.py"
        cmd = f'cd "$dir" && printf "print(1)\n" > {target}'
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "an unknown cd does not hide absolute redirect paths")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        existing = project / "hello.py"
        existing.write_text("print('old')\n", encoding="utf-8")
        one_line = "printf '%s\n' 'print(1)' > hello.py"
        rc, out, err = run_gate(payload("exec", {"command": one_line}), state, project)
        check(out == {}, "shell redirection to an existing file is not gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        doc = "cat > setup.md <<'EOF'\nnpm install lodash\nEOF"
        rc, out, err = run_gate(payload("exec", {"command": doc}), state, project)
        check(out == {}, "install examples inside a markdown heredoc are not gated")
        rc, out, err = run_gate(payload("exec", {"command": "npm install lodash"}), state, project)
        check(out.get("decision") == "block", "heredoc document examples do not consume the one-time reminder")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        cmd = "echo '<<EOF'\nnpm install lodash"
        rc, out, err = run_gate(payload("exec", {"command": cmd}), state, project)
        check(out.get("decision") == "block", "quoted heredoc text does not hide a later install command")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        patch = "*** Begin Patch\n*** Add File: added.py\n+print('x')\n*** End Patch"
        rc, out, err = run_gate(payload("apply_patch", {"patch": patch}), state, project)
        check(out.get("decision") == "block", "apply_patch adding a source file is gated")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "off.py")}), state, project, {"WHEEL_DEVIN_GATE": "0"})
        check(out == {}, "WHEEL_DEVIN_GATE=0 disables the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        prompt_payload = payload("unused", {})
        prompt_payload["hook_event_name"] = "UserPromptSubmit"
        prompt_payload["prompt"] = "/wheel:wheel quick check before building"
        rc, out, err = run_gate(prompt_payload, state, project)
        check(out == {}, "manual /wheel:wheel prompt is observed")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "after_slash.py")}), state, project)
        check(out == {}, "manual /wheel:wheel prompt opens the gate")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state"
        project = root / "project"
        project.mkdir()
        prompt_payload = payload("unused", {})
        prompt_payload["hook_event_name"] = "UserPromptSubmit"
        prompt_payload["prompt"] = "```\n/wheel:wheel quick check\n```"
        rc, out, err = run_gate(prompt_payload, state, project)
        check(out == {}, "a slash command inside a prompt code block is ignored")
        rc, out, err = run_gate(payload("write", {"file_path": str(project / "quoted_example.py")}), state, project)
        check(out.get("decision") == "block", "slash command examples inside prompt code blocks do not open the gate")

    hooks_file = HERE.parents[2] / "hooks.json"
    try:
        command = json.loads(hooks_file.read_text(encoding="utf-8"))["PreToolUse"][0]["hooks"][0]["command"]
    except Exception:
        command = ""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = root / "project"
        project.mkdir()
        env = dict(os.environ)
        env.update({
            "PLUGIN_ROOT": str(HERE.parents[2]),
            "WHEEL_GATE_STATE_DIR": str(root / "state"),
            "DEVIN_PROJECT_DIR": str(project),
        })
        proc = subprocess.run(
            [shutil.which("sh") or "sh", "-c", command],
            input=json.dumps(payload("write", {"file_path": str(project / "wired.py")}, "shell-wiring")),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        try:
            wired = json.loads(proc.stdout) if proc.stdout.strip() else {}
        except json.JSONDecodeError:
            wired = {}
        check(proc.returncode == 0 and wired.get("decision") == "block", "hooks.json command resolves PLUGIN_ROOT and runs the gate")

    for label in FAILS:
        print("FAIL ", label)
    if FAILS:
        print("\n%d of %d checks failed" % (len(FAILS), len(CHECKS)))
        return 1
    print("PASS  %d checks: Devin gate blocks first build/decision action, observes wheel, and fails open" % len(CHECKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
