#!/usr/bin/env python3
"""pytest bridge: run each aggregating self-check and carry its report into failures."""
import os
import subprocess
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
def run_script(filename):
    cmd = [sys.executable, os.path.join(HERE, filename)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=HERE)
    assert proc.returncode == 0, ("%s exited %d\ncommand: %s\n--- stdout ---\n%s\n--- stderr ---\n%s"
        % (filename, proc.returncode, " ".join(cmd), proc.stdout, proc.stderr))
def test_wheel_registry_runner(): run_script("test_wheel_registry.py")
def test_skill_runner(): run_script("test_skill.py")
def test_wheel_community_runner(): run_script("test_wheel_community.py")
def test_devin_plugin_runner(): run_script("test_devin_plugin.py")
def test_devin_gate_runner(): run_script("test_devin_gate.py")
