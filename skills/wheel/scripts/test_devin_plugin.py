#!/usr/bin/env python3
"""Self-check for Devin plugin packaging."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHECKS, FAILS = [], []


def check(cond, label):
    CHECKS.append(label)
    if not cond:
        FAILS.append(label)


def main():
    manifest_path = ROOT / ".devin-plugin" / "plugin.json"
    check(manifest_path.is_file(), "Devin plugin manifest exists")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        manifest = {}
    check(isinstance(manifest, dict) and manifest.get("name") == "wheel", "plugin name is wheel")
    name = manifest.get("name") if isinstance(manifest, dict) else ""
    check(bool(re.fullmatch(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", str(name))), "plugin name matches Devin naming rules")
    check(bool(re.fullmatch(r"\d+\.\d+\.\d+", str(manifest.get("version") or ""))), "plugin version is semver")
    check((ROOT / "skills" / "wheel" / "SKILL.md").is_file(), "default skills/ layout contains wheel/SKILL.md")

    hooks_path = ROOT / "hooks.json"
    check(hooks_path.is_file(), "plugin ships hooks.json")
    try:
        hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
    except Exception:
        hooks = {}
    pre = hooks.get("PreToolUse", []) if isinstance(hooks, dict) else []
    entries = [hook for group in pre for hook in group.get("hooks", [])]
    commands = [str(hook.get("command") or "") for hook in entries]
    check(any("devin_wheel_gate.py" in command for command in commands), "PreToolUse hook runs devin_wheel_gate.py")
    check(any("exit_plan_mode" in str(group.get("matcher") or "") for group in pre), "hook matcher covers plan hand-off")
    check((ROOT / "skills" / "wheel" / "scripts" / "devin_wheel_gate.py").is_file(), "Devin gate script exists at the hooked path")
    prompt_entries = [hook for group in hooks.get("UserPromptSubmit", []) for hook in group.get("hooks", [])]
    check(any("devin_wheel_gate.py" in str(hook.get("command") or "") for hook in prompt_entries), "UserPromptSubmit observes manual /wheel invocations")

    rule_path = ROOT / "AGENTS.md"
    check(rule_path.is_file(), "plugin ships an always-on AGENTS.md rule")
    rule = rule_path.read_text(encoding="utf-8") if rule_path.is_file() else ""
    check("`wheel`" in rule and "state-changing" in rule, "always-on rule points pre-work traffic at wheel")
    check("shallowest sufficient" in rule, "always-on rule keeps wheel depth proportional")

    for filename, needle in (
        ("README.md", "devin plugins install royalskynet/wheel-it"),
        ("README.zh-TW.md", "devin plugins install royalskynet/wheel-it"),
    ):
        text = (ROOT / filename).read_text(encoding="utf-8")
        check(needle in text, "%s documents the Devin install command" % filename)

    for label in FAILS:
        print("FAIL ", label)
    if FAILS:
        print("\n%d of %d checks failed" % (len(FAILS), len(CHECKS)))
        return 1
    print("PASS  %d checks: Devin manifest, skill layout, hook wiring, always-on rule, README install commands" % len(CHECKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
