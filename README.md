# wheel-it

> 繁體中文：[README.zh-TW.md](README.zh-TW.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Find the wheel before you build it.** One skill lives here: `wheel` — prior-art search before building (official docs / community consensus / mature open-source repos → a wheel card with a 7-level verdict), plus an optional reverse pass that reads what a shipped, closed-source artifact actually depends on.

The coding-agent behavior doctrine (pre-work discipline, research-first, stop-loss, acceptance, dispatch) now lives in [royalskynet/ether-code](https://github.com/royalskynet/ether-code); its `coding-hermes` Layer 2 points back at this repo's `wheel`.

**Skill type:** doc-only discipline, no third-party runtime dependency; ships one standard-library registry CLI and an optional Devin hook.

## Install

### Devin CLI / Devin Cloud

```bash
devin plugins install royalskynet/wheel-it
```

The repo ships `.devin-plugin/plugin.json`, a short always-on `AGENTS.md`, and a small `PreToolUse` gate. Devin loads the skill as `/wheel:wheel`, reminds the agent to use it before build-like work, and blocks the first new source file, dependency install, or plan hand-off once until a wheel lookup runs; the gate then opens for the rest of the session. Manual `/wheel…` slash invocations are observed too. Set `WHEEL_DEVIN_GATE=0` to disable the hook. **Start a new session** after installing. Devin plugin hooks are best-effort and fail open, so the gate is a reminder, not a security boundary.

### skills.sh / Hermes

```bash
npx skills add https://github.com/royalskynet/wheel-it --skill wheel
```

Installs to `~/.hermes/skills/wheel/`. **Start a new session** for it to be indexed.

## `/wheel` does three things by default

| # | Job | When |
|---|---|---|
| 1. Decision | official docs + community consensus + mature repos feed a 7-level verdict (build / don't / which one) | every time |
| 2. Wheels | inventory of mature options: adoption, license, maintenance, for glue or adoption | every time (Quick runs only this lane) |
| 3. Reverse | target is closed-source (Electron / APK / binary / private-registry package) → infer its dependencies and design from the artifact | when the context needs it or the user asks, not every time |

The reverse pass stops at facts and inventory: asar/package listings, `otool -L`, `codesign -dv`, strings, sourcemaps. No whole-binary decompilation, no DRM. Full REA (Ghidra/IDA deep decompilation) is out of scope.

## `/wheel fix <symptom or error text>`

Use wheel to repair a bug: search the community for the same problem and for ready-made fixes or wheels. It checks which component the error really comes from, searches upstream issues and unmerged PRs with the verbatim error text, compares versions (fixed upstream? workaround?), and only then looks for patch/wrapper wheels. A fix is adopted after a minimal reproduction, and the card carries a `修法來源` (fix source) URL. It does not replace your own debugging flow; reproduction, root cause and acceptance stay yours. Steps: [skills/wheel/references/fix.md](skills/wheel/references/fix.md).

## What it does

- **Restate** — "what if we did nothing?" can end at `不做`; a different real problem ends at `換題`.
- **Depth** — Quick / Standard / Full / Full+reverse; not everything runs every time.
- **Three lanes + a closed-source lane** — `wheel_community.py` searches GitHub issues / PRs / Discussions, HN, Stack Overflow and Reddit in one run for community consensus and leaves a receipt that registration requires for community-checked decisions; `gh search repos` / npm / pip / brew for wheels; deps.dev + download counts to pick the leader; read-only commands for the closed-source lane.
- **Scoring** — activity, license, cost, reversibility, adoption, recurring complaints; stars sort candidates, they do not score them.
- **7-level verdict** — 不做 / 換題 / 設定 / 採用 / 改用 / 借鏡 / 自造; building is the last rung.
- **Asymmetric gate** — a second opinion only for `自造` or a warned adoption.
- **Wheel card** — ≤12 lines; the `輪子：` line of a plan is its first line.
- **Registry** — one row per card; `review_by` expires by domain speed (30 / 90 / 180 days).

## Registry

```bash
python3 skills/wheel/scripts/wheel_registry.py find "<keyword>" "<English term>"   # step 0
python3 skills/wheel/scripts/wheel_registry.py add [--quick] "設定｜借鏡" "<problem>" "<choice>" 90
python3 skills/wheel/scripts/wheel_registry.py audit
python3 skills/wheel/scripts/wheel_registry.py check
python3 skills/wheel/scripts/wheel_registry.py force status
python3 skills/wheel/scripts/wheel_registry.py force on <manual|auto> "<reason>"
python3 skills/wheel/scripts/wheel_registry.py force off
python3 skills/wheel/scripts/wheel_registry.py force mode <force|pause>
python3 skills/wheel/scripts/wheel_registry.py force trip "<fingerprint>"
```

Five-column TSV: date, verdict, problem, choice, review_by; stored in `~/.wheel/registry.tsv` (`WHEEL_REGISTRY` overrides). Force state is `~/.wheel/force.json` (`WHEEL_FORCE`); community receipts are `~/.wheel/ledger.jsonl` (`WHEEL_LEDGER`). Standard library only, no network. A community-checked `add` needs a fresh, unused receipt unless it is `--quick` or an exempt no-search verdict; one receipt opens one card. When the script is absent the skill has equivalent `grep`/`printf` fallbacks, and `scripts/test_skill.py` executes that prose verbatim to keep the two in agreement.

## Community search

```bash
python3 skills/wheel/scripts/wheel_community.py [--repo owner/name] [--limit N] \
  "<error text or problem>" ["<plain-language phrasing>" "<English phrasing>" ...]
```

One run searches GitHub issues / PRs / Discussions, Hacker News, Stack Overflow and Reddit across at most four phrasings, then writes the receipt consumed by `wheel_registry.py add`. `ok` and `no-results` mean the source answered; rate-limit, block, outage and skip outcomes are degradation, not evidence that the community has no solution. If anonymous Reddit search does not answer, the public pullpush archive is tried and marked `via pullpush`.

## Tests

```bash
python3 skills/wheel/scripts/test_wheel_registry.py   # 137 checks across 27 cases: registry CLI behavior
python3 skills/wheel/scripts/test_wheel_community.py  # 35 checks: outcomes, parsers, pullpush, receipt
python3 skills/wheel/scripts/test_skill.py            # 38 checks: SKILL.md ↔ CLI contract, fallbacks run
python3 skills/wheel/scripts/test_devin_plugin.py      # 15 checks: Devin plugin manifest, hook wiring, rule, docs
python3 skills/wheel/scripts/test_devin_gate.py        # 69 checks: gate decisions, escape valve, fail-open
python3 -m pytest skills/wheel/scripts/test_wheel_harness.py -q   # pytest bridge: 5 runner tests
```

## When it triggers / doesn't

**Triggers:** about to build, choosing a tool, "is there an existing/standard way", "what's the latest version", adding a dependency or subsystem, writing more than glue, or two failed attempts at the same approach.

**Does not trigger:** typos, editing existing code, concept explanations, continuing a fresh wheel card.

## Origin

`wheel` merges the design ideas of deja-vu (verdicts + asymmetric gate) with dont-reinvent (license / maintenance checks); Layer 2 of `coding-hermes` was extracted into this standalone skill in v2.4.0. See [HISTORY.md](HISTORY.md) for versions.

## License

MIT. Copyright (c) 2026 royalskynet.
