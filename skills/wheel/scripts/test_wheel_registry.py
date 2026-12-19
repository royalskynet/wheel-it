#!/usr/bin/env python3
"""Subprocess self-check for wheel_registry.py; never touches the real ~/.wheel."""
import builtins, datetime, json, os, subprocess, sys, tempfile
__test__ = False
HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(HERE, "wheel_registry.py")
import wheel_registry as wr  # noqa: E402
VERDICTS = ("不做", "換題", "設定", "採用", "改用", "借鏡", "自造")
GOOD_VERDICTS = list(VERDICTS) + ["設定｜不做", "不做｜換題｜設定｜採用｜改用｜借鏡｜自造"]
BAD_VERDICTS = [("plus separator", "借鏡+自造"), ("half-width pipe", "借鏡|自造"), ("space separated", "借鏡 自造"),
    ("comma separated", "借鏡,自造"), ("parenthesised", "(借鏡)"), ("trailing full stop", "借鏡."),
    ("not a verdict at all", "採用吧"), ("near miss 採用/採用了", "採用了"), ("trailing separator", "設定｜"),
    ("leading separator", "｜不做"), ("separator only", "｜"), ("empty", "")]
BAD_DAYS = ["45", "0", "7", "-30", "30.5", "", "3 0", "三十", "180 "]
BAD_FIELDS = [("TAB in problem", "借鏡", "a\tb", "p", "30"), ("TAB in choice", "借鏡", "q", "a\tb", "30"),
    ("TAB in verdict", "借鏡\t自造", "q", "p", "30"), ("newline in problem", "借鏡", "a\nb", "p", "30"),
    ("newline in choice", "借鏡", "q", "a\nb", "30"), ("carriage return in problem", "借鏡", "a\rb", "p", "30")]
CHECKS = []
def eq(got, want, label, fails):
    CHECKS.append(label)
    if got != want: fails.append("%s: got %r, want %r" % (label, got, want))
def ok(cond, label, fails):
    CHECKS.append(label)
    if not cond: fails.append(label)
def run(*args, **kw):
    env = dict(os.environ)
    env.pop("WHEEL_REGISTRY", None)
    if kw.get("registry") is not None: env["WHEEL_REGISTRY"] = kw["registry"]
    env.pop("PYTHONPATH", None)
    env["WHEEL_FORCE"] = kw.get("force") or os.path.join(tempfile.gettempdir(), "wheel-test-no-force.json")
    if kw.get("home") is not None: env["HOME"] = env["USERPROFILE"] = kw["home"]
    env["WHEEL_LEDGER"] = kw.get("ledger") or fresh_ledger()
    return subprocess.run([sys.executable, CLI] + [str(a) for a in args], capture_output=True, text=True,
                          encoding="utf-8", env=env, cwd=tempfile.gettempdir())
def rc(*args, **kw): return run(*args, **kw).returncode
def out(*args, **kw): return run(*args, **kw).stdout
def receipt(minutes_ago=0, **outcomes):
    ts = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes_ago)
    outcomes = outcomes or {"gh_issues": "ok", "hn": "no-results", "reddit": "rate-limited"}
    return json.dumps({"kind": "search", "ts": ts.isoformat(timespec="seconds"), "queries": ["q"],
        "sources": {k: {"outcome": v, "n": 1 if v == "ok" else 0} for k, v in outcomes.items()}})
_FRESH = []
def fresh_ledger():
    if not _FRESH:
        fd, path = tempfile.mkstemp(prefix="wheel-test-ledger-", suffix=".jsonl")
        os.close(fd)
        _FRESH.append(path)
    write_rows(_FRESH[0], [receipt()])
    return _FRESH[0]
def registry(tmp, *parts): return os.path.join(tmp, *parts)
def rows_of(path):
    try:
        with open(path, encoding="utf-8") as fh: return [line.rstrip("\n") for line in fh]
    except FileNotFoundError: return []
def write_rows(path, lines):
    with open(path, "w", encoding="utf-8") as fh: fh.write("".join(line + "\n" for line in lines))
def today(offset=0): return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()
def card(v, problem="q", choice="c", days=30, date=None, review=None):
    return (date or today()) + "\t" + v + "\t" + problem + "\t" + choice + "\t" + (review or today(days))
def test_add_writes_one_row(fails, tmp, path, fj, led):
    path = registry(tmp, "wheel", "cards", "registry.tsv")
    p = run("add", "借鏡", "q one", "pick", 30, registry=path)
    rows = rows_of(path)
    f = rows[0].split("\t") if rows else []
    eq((p.returncode,len(rows),len(f),f[1:4]),(0,1,5,["借鏡","q one","pick"]),"add writes one five-column row in order",fails)
    ok(f[0] == today() and f[4] == today(30), "date and review_by are today/+30", fails)
    eq(out("check", registry=path).strip(), "ok 1 rows", "a row this CLI wrote passes check", fails)
def test_add_accepts_every_verdict_and_separator(fails, tmp, path, fj, led):
    for v in GOOD_VERDICTS: eq(rc("add",v,"problem %s"%v,"choice",90,registry=path),0,"add accepts verdict %r"%v,fails)
    p = run("check", registry=path)
    eq((len(rows_of(path)), p.returncode, p.stdout.strip()), (len(GOOD_VERDICTS), 0, "ok %d rows" % len(GOOD_VERDICTS)),
       "every accepted verdict wrote a row and passes check", fails)
def test_add_honours_the_three_review_windows(fails, tmp, path, fj, led):
    for d in (30, 90, 180): eq(rc("add", "採用", "q%d" % d, "c", d, registry=path), 0, "add accepts %d days" % d, fails)
    eq([r.split("\t")[4]for r in rows_of(path)],[today(30),today(90),today(180)],"review_by follows requested window",fails)
def test_add_refuses_bad_verdicts(fails, tmp, path, fj, led):
    write_rows(path, [card("借鏡", choice="p")])
    before = rows_of(path)
    for label, verdict in BAD_VERDICTS:
        p = run("add", verdict, "q", "p", 30, registry=path)
        eq((p.returncode,bool(p.stderr.strip())),(2,True),"refuses verdict (%s): %r with stderr"%(label,verdict),fails)
    eq(rows_of(path), before, "no refused verdict touched the file", fails)
def test_add_refuses_bad_days(fails, tmp, path, fj, led):
    before = rows_of(path)
    for days in BAD_DAYS:
        p = run("add", "借鏡", "q", "p", days, registry=path)
        eq((p.returncode, bool(p.stderr.strip())), (2, True), "refuses days=%r with stderr" % days, fails)
    eq(rows_of(path), before, "no refused day count touched the file", fails)
def test_add_refuses_embedded_tabs_and_newlines(fails, tmp, path, fj, led):
    before = rows_of(path)
    for label, verdict, problem, choice, days in BAD_FIELDS:
        eq(rc("add", verdict, problem, choice, days, registry=path), 2, "refuses %s" % label, fails)
        eq(rows_of(path), before, "%s wrote nothing" % label, fails)
    eq(rows_of(path), [], "the file still does not exist", fails)
def test_add_refuses_wrong_arg_counts(fails, tmp, path, fj, led):
    for args in ([], ["借鏡"], ["借鏡", "q", "p"], ["借鏡", "q", "p", "30", "extra"]):
        eq((rc(*(["add"] + args), registry=path), os.path.exists(path)), (2, False),
           "add with %d arguments is a usage error and creates no file" % len(args), fails)
def test_find_is_case_insensitive_and_literal(fails, tmp, path, fj, led):
    run("add", "借鏡", "q one", "pick", 30, registry=path)
    p = run("find", "Q ONE", registry=path)
    eq((p.returncode,len(p.stdout.strip().splitlines()),p.stdout.startswith("[有效] "),"q one"in p.stdout),(0,1,True,True),
       "find is case-insensitive, prefixed, and prints the hit", fails)
    write_rows(path, [card("自造", problem="a.c", choice="pick")])
    eq(out("find", "abc", registry=path).strip(), "無舊卡", "find does not treat the keyword as a pattern", fails)
    eq(out("find", "A.C", registry=path).count("[有效] "), 1, "find matches the keyword literally, ignoring case", fails)
def test_find_matches_any_column(fails, tmp, path, fj, led):
    run("add", "採用", "how do I parse tsv", "python csv", 30, registry=path)
    for kw in ("how do I", "採用", "python csv", "csv"):
        eq(out("find", kw, registry=path).count("[有效] "), 1, "keyword %r hits the row" % kw, fails)
def test_find_keeps_only_the_last_five(fails, tmp, path, fj, led):
    for i in range(7): run("add", "借鏡", "shared problem %d" % i, "c", 30, registry=path)
    run("add", "採用", "unrelated", "c", 30, registry=path)
    lines = out("find", "shared problem", registry=path).strip().splitlines()
    eq((len(lines), all(l.startswith("[有效] ") for l in lines), [l.split("\t")[2] for l in lines]),
       (5, True, ["shared problem %d" % i for i in (2, 3, 4, 5, 6)]), "find shows the last five matches, oldest first", fails)
def test_find_marks_expiry_against_today(fails, tmp, path, fj, led):
    write_rows(path,[card("借鏡","fresh",date=today(-1),review=today(1)),card("借鏡","due today",date=today(-1),review=today()),
        card("借鏡","long gone",date=today(-40),review=today(-1)),card("借鏡","ancient",date=today(-400),review=today(-370)),
        "2020-01-01\t設定\tunreadable\tc\tlast tuesday", today() + "\t借鏡\tshort row\tc"])
    got = {kw: out("find", kw, registry=path).strip().split(" ", 1)[0] for kw in
           ("fresh", "due today", "long gone", "ancient", "unreadable", "short row")}
    eq(got, {"fresh": "[有效]", "due today": "[有效]", "long gone": "[過期]", "ancient": "[過期]",
             "unreadable": "[過期]", "short row": "[過期]"}, "expiry uses review_by today; malformed rows never read live", fails)
def test_find_without_a_hit_is_not_a_failure(fails, tmp, path, fj, led):
    p = run("find", "zzz-none", registry=path)
    eq((p.returncode, p.stdout.strip()), (0, "無舊卡"), "no hit is exit 0 and prints 無舊卡", fails)
    run("add", "借鏡", "q one", "pick", 30, registry=path)
    eq(out("find", "zzz-none", registry=path).strip(), "無舊卡", "no hit in a populated registry prints 無舊卡", fails)
    eq(rc("find", registry=path), 2, "find with no keyword is a usage error", fails)
def test_find_on_a_registry_that_does_not_exist_yet(fails, tmp, path, fj, led):
    p = run("find", "anything", registry=registry(tmp, "never-written.tsv"))
    eq((p.returncode, p.stdout.strip()), (0, "無舊卡"), "a missing registry reads as no cards, exit 0", fails)
def test_check_passes_a_clean_file(fails, tmp, path, fj, led):
    for v in GOOD_VERDICTS[:3]: run("add", v, "problem " + v, "choice", 90, registry=path)
    p = run("check", registry=path)
    eq((p.returncode, p.stdout.strip()), (0, "ok 3 rows"), "a clean file passes", fails)
    write_rows(path, [card("借鏡", review=today(1)), ""])
    eq(out("check", registry=path).strip(), "ok 1 rows", "a blank line is formatting, not a broken row", fails)
def test_check_reports_every_violation_by_line_number(fails, tmp, path, fj, led):
    write_rows(path, [card("借鏡", "good"), today() + "\t借鏡\tfour columns\tc",
        today() + "\t借鏡\tslash date\tc\t2026/01/01", today() + "\t借鏡\tnonexistent day\tc\t2026-02-31",
        card("借鏡+自造", "plus verdict"), today() + "\t借鏡\tshort date\tc\t30d",
        card("借鏡", "stale but well formed", date=today(-40), review=today(-1)), card("採用｜不做", "joined")])
    p = run("check", registry=path)
    lines = p.stdout.splitlines()
    eq((p.returncode,[n for n in range(1,9)if sum(l.startswith("line %d: "%n)for l in lines)==1]),(1,[2,3,4,5,6]),
       "every broken line is reported once and legal lines are silent", fails)
    ok("欄數 4" in p.stdout and "date" in p.stdout and "review_by" in p.stdout and "verdict" in p.stdout,
       "column, date, review_by, and verdict reasons are named", fails)
    eq(len(rows_of(path)), 8, "check never rewrites the file", fails)
def test_check_empty_and_missing(fails, tmp, path, fj, led):
    p = run("check", registry=path)
    eq((p.returncode, p.stdout.strip()), (0, "ok 0 rows"), "a missing registry is zero rows, exit 0", fails)
    write_rows(path, [])
    eq(out("check", registry=path).strip(), "ok 0 rows", "an empty registry is zero rows", fails)
def test_default_path_uses_home_not_a_real_registry(fails, tmp, path, fj, led):
    p = run("add", "借鏡", "q", "p", 30, home=tmp)
    default = registry(tmp, ".wheel", "registry.tsv")
    eq((p.returncode, os.path.isfile(default), len(rows_of(default)), rc("find", "q", home=tmp)), (0, True, 1, 0),
       "WHEEL_REGISTRY unset uses HOME/.wheel/registry.tsv for add and find", fails)
    with tempfile.TemporaryDirectory() as other:
        explicit = registry(other, "explicit.tsv")
        run("add", "採用", "q2", "p2", 90, registry=explicit, home=tmp)
        eq(len(rows_of(explicit)), 1, "WHEEL_REGISTRY overrides the default path", fails)
def test_unknown_subcommand_is_a_usage_error(fails, tmp, path, fj, led):
    for args in (["nope"], ["findx", "q"], ["check", "extra"], ["add"]):
        eq(rc(*args, registry=path), 2, "%r is a usage error" % (args,), fails)
    eq((rc("--help", registry=path), rc(registry=path)), (0, 2), "--help exits 0 and no subcommand is usage", fails)
def test_exit_codes_stay_distinct(fails, tmp, path, fj, led):
    write_rows(path, [card("借鏡", choice="p")])
    eq((rc("check", registry=path), rc("add", "借鏡+自造", "q", "p", 30, registry=path)), (0, 2), "0 pass, 2 refused", fails)
    write_rows(path, [today() + "\t借鏡\tbroken row"])
    eq(rc("check", registry=path), 1, "1 = registry broken", fails)
def test_force_trip_defaults_to_force_and_bans_self_build(fails, tmp, path, fj, led):
    ok(out("force", "status", force=fj).startswith("off on_fail2=force"), "fresh state is off with mode force", fails)
    p = run("force", "trip", "Edit a.py", force=fj)
    ok(p.returncode == 0 and "force mode ON" in p.stdout, "default trip turns force on", fails)
    ok(out("force", "status", force=fj).startswith("on（auto："), "status shows auto source", fails)
    for v in ("自造", "借鏡｜自造"): eq(rc("add", v, "q", "p", 30, registry=path, force=fj), 2, "force on refuses %s" % v, fails)
    eq(rows_of(path), [], "refused add leaves the registry untouched", fails)
    p = run("add", "借鏡", "q", "p", 30, registry=path, force=fj)
    ok(p.returncode == 0 and "自動解除" in p.stdout, "force accepts 借鏡 and says it is used up", fails)
    ok(out("force", "status", force=fj).startswith("off"), "one accepted add uses force up", fails)
    eq(rc("add", "自造", "q", "p", 30, registry=path, force=fj), 0, "used-up force accepts 自造 again", fails)
    run("force", "on", "manual", "x", force=fj)
    run("force", "off", force=fj)
    eq(rc("add", "自造", "q", "p", 30, registry=path, force=fj), 0, "force off accepts 自造 again", fails)
def test_force_left_on_expires(fails, tmp, path, fj, led):
    old = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
    for since, want, label in ((today(), "on", "today"), (old, "off", "two days old"), ("soon", "off", "unreadable since")):
        with open(fj,"w",encoding="utf-8") as fh: json.dump({"on":True,"source":"manual","reason":"x","since":since},fh)
        ok(out("force", "status", force=fj).startswith(want), "force %s reads %s" % (label, want), fails)
    eq(rc("add", "自造", "q", "p", 30, registry=path, force=fj), 0, "expired force does not ban 自造", fails)
def test_force_pause_mode_offers_three_ways_out(fails, tmp, path, fj, led):
    eq(rc("force", "mode", "pause", force=fj), 0, "mode pause accepted", fails)
    ok(out("force", "status", force=fj).startswith("off on_fail2=pause"), "status shows pause", fails)
    text = out("force", "trip", "Bash npm test", force=fj)
    for word in ("收尾", "換路", "/wheel f"): ok(word in text, "pause offers %s" % word, fails)
    ok(out("force", "status", force=fj).startswith("off"), "pause does not turn force on", fails)
    p = run("force", "on", "manual", "使用者 /wheel f", force=fj)
    ok(p.returncode == 0 and "manual" in p.stdout, "manual on works in pause mode", fails)
def test_force_refuses_bad_args_and_survives_a_broken_file(fails, tmp, path, fj, led):
    for args in (("force",),("force","on"),("force","on","robot","x"),("force","mode","maybe"),
                 ("force","trip"),("force","bogus")):
        eq(rc(*args, force=fj), 2, "usage error: %s" % " ".join(args), fails)
    with open(fj, "w") as fh: fh.write("{not json")
    ok(out("force", "status", force=fj).startswith("off"), "broken force.json reads as off", fails)
    eq(rc("add", "自造", "q", "p", 30, registry=path, force=fj), 0, "broken force.json does not lock out 自造", fails)
def test_add_needs_a_fresh_community_receipt(fails, tmp, path, fj, led):
    p = run("add", "借鏡", "q", "pick", 90, registry=path, ledger=led)
    eq((p.returncode,"wheel_community.py"in p.stderr,rows_of(path)),(2,True,[]),"no receipt refused; no row",fails)
    write_rows(led, [receipt(minutes_ago=600)])
    eq(rc("add", "借鏡", "q", "pick", 90, registry=path, ledger=led), 2, "a receipt older than the window is refused", fails)
    write_rows(led, ["not json", receipt(minutes_ago=5)])
    p = run("add", "借鏡", "q", "pick", 90, registry=path, ledger=led)
    ok(p.returncode == 0 and "社群收據：" in p.stdout and "reddit rate-limited" in p.stdout,
       "a fresh receipt passes and its outcomes are echoed", fails)
    eq(len(rows_of(path)), 1, "the accepted add wrote one row", fails)
    eq(rc("add", "改用", "another question", "pick", 90, registry=path, ledger=led), 2,
       "a receipt already used by one card does not open a second", fails)
    with open(led, "a", encoding="utf-8") as fh: fh.write(receipt() + "\n")
    eq(rc("add","改用","another question","pick",90,registry=path,ledger=led),0,"a new search opens the next card",fails)
def test_add_gate_exemptions_and_degraded(fails, tmp, path, fj, led):
    eq(rc("add", "--quick", "設定", "q", "pick", 30, registry=path, ledger=led), 0, "--quick is exempt", fails)
    for v in ("不做", "換題", "不做｜換題"):
        eq(rc("add", v, "q", "none", 30, registry=path, ledger=led), 0, "%s ends before any search and is exempt" % v, fails)
    for v in ("設定", "採用", "設定｜採用"):
        eq(rc("add", v, "q", "pick", 30, registry=path, ledger=led), 0, "%s without warning is exempt" % v, fails)
    cases = [(("採用", "q", "pick（警示：一年沒維護）", 30), "採用 with a warning still needs a receipt"),
             (("設定｜借鏡", "q", "pick", 30), "a mixed verdict with a searched part is not exempt"),
             (("不做｜自造", "q", "x", 30), "a mixed verdict with 自造 is not exempt"),
             (("--quick", "胡說", "q", "x", 30), "--quick does not excuse a bad verdict")]
    for args, label in cases: eq(rc("add", *args, registry=path, ledger=led), 2, label, fails)
    with open(led, "a", encoding="utf-8") as fh: fh.write(receipt(gh_issues="ok", hn="unreachable", reddit="blocked") + "\n")
    p = run("add", "借鏡", "q", "pick", 90, registry=path, ledger=led)
    ok(p.returncode == 0 and "社群軸降級" in p.stdout, "one answering source passes but is called degraded", fails)
    p = run("audit", ledger=led)
    ok(p.returncode == 0 and all(x in p.stdout for x in ("quick 1", "no-search 6", "degraded 1", "searched 0")),
       "audit counts how each card was backed", fails)
    eq(rc("check", registry=path), 0, "gated rows still pass check", fails)
def test_ledger_unicode_line_boundary(fails, tmp, path, fj, led):
    sep = chr(0x2028)
    entry = {"kind": "search", "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
             "queries": ["a" + sep + "b"], "sources": {"hn": {"outcome": "ok", "n": 1}}}
    write_rows(led, [json.dumps(entry, ensure_ascii=False)])
    old = os.environ.get("WHEEL_LEDGER")
    os.environ["WHEEL_LEDGER"] = led
    try: rows = wr.read_ledger()
    finally:
        if old is None: os.environ.pop("WHEEL_LEDGER", None)
        else: os.environ["WHEEL_LEDGER"] = old
    ok(len(rows) == 1 and rows[0]["queries"] == ["a" + sep + "b"],
       "blindspot-d U+2028 stays inside a ledger line", fails)
def test_append_row_reads_one_byte_and_repairs_missing_newline(fails, tmp, path, fj, led):
    first = card("借鏡")
    with open(path, "w", encoding="utf-8", newline="") as fh: fh.write(first)
    real_open, reads = builtins.open, []
    class Spy:
        def __init__(self, fh): self.fh = fh
        def read(self, n=-1):
            reads.append(n)
            return self.fh.read(n)
        def __getattr__(self, name): return getattr(self.fh, name)
        def __enter__(self):
            self.fh.__enter__()
            return self
        def __exit__(self, *args): return self.fh.__exit__(*args)
    def spy_open(*args, **kw):
        fh = real_open(*args, **kw)
        return Spy(fh) if args[0] == path and len(args) > 1 and "b" in args[1] else fh
    fields = [today(), "採用", "q2", "c2", today(30)]
    builtins.open = spy_open
    try: wr.append_row(path, fields)
    finally: builtins.open = real_open
    want = (first + "\n" + "\t".join(fields) + "\n").encode("utf-8")
    ok(reads == [1] and open(path, "rb").read() == want,
       "blindspot-f append_row reads one byte and repairs missing newline (reads=%r)" % reads, fails)
def main():
    fails = []
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    for fn in tests:
        with tempfile.TemporaryDirectory() as tmp:
            try: fn(fails, tmp, registry(tmp, "registry.tsv"), registry(tmp, "force.json"), registry(tmp, "ledger.jsonl"))
            except Exception as e: fails.append("%s raised %r" % (fn.__name__, e))
    if fails:
        print("FAIL (%d of %d checks):" % (len(fails), len(CHECKS)))
        for f in fails: print("  " + f)
        sys.exit(1)
    print("PASS  %d checks across %d cases: add rows/verdicts/windows, refusals (%d verdicts, %d day counts), "
          "find literal/case/last-5/expiry/無舊卡, check, env paths, exit codes, force/pause, "
          "fresh-receipt gate, exemptions, degraded, audit" % (len(CHECKS), len(tests), len(BAD_VERDICTS), len(BAD_DAYS)))
if __name__ == "__main__": sys.exit(main())
