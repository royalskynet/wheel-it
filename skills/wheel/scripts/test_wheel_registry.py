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
def _with_official(args):
    """新規則：非純 不做／換題 都需要收據；需要收據的裁決預設補 --evidence none:測試，非 --quick 再補 --official none:測試。"""
    a = [str(x) for x in args]
    if not a or a[0] != "add": return list(args)
    rest = a[1:]
    if rest and all(v in ("不做", "換題", "不做｜換題") for v in rest[0].split("｜")): return list(args)
    out = ["add"]
    if "--quick" not in rest and "--official" not in rest: out += ["--official", "none:測試"]
    if "--evidence" not in rest: out += ["--evidence", "none:測試"]
    return out + rest

def run(*args, **kw):
    if not kw.pop("raw", False): args = _with_official(args)
    env = dict(os.environ)
    env.pop("WHEEL_REGISTRY", None)
    if kw.get("registry") is not None: env["WHEEL_REGISTRY"] = kw["registry"]
    env.pop("PYTHONPATH", None)
    if kw.get("pythonpath") is not None: env["PYTHONPATH"] = kw["pythonpath"]
    env["WHEEL_FORCE"] = kw.get("force") or os.path.join(tempfile.gettempdir(), "wheel-test-no-force.json")
    if kw.get("home") is not None: env["HOME"] = env["USERPROFILE"] = kw["home"]
    if kw.get("github") is not None: env["WHEEL_GITHUB_API"] = kw["github"]
    env["WHEEL_LEDGER"] = kw.get("ledger") or fresh_ledger()
    if kw.get("resolve_public"):
        code = ("import sys, socket\n"
                "sys.path.insert(0, %r)\n"
                "import wheel_registry as wr\n"
                "wr._blocked_ip = lambda addr: False   # 測試伺服器就在 loopback；位址規則由 test_ssrf_* 另測\n"
                "sys.exit(wr.main(['wheel_registry.py'] + sys.argv[1:]))\n") % os.path.dirname(CLI)
        cmd = [sys.executable, "-c", code] + [str(a) for a in args]
    else:
        cmd = [sys.executable, CLI] + [str(a) for a in args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, cwd=tempfile.gettempdir())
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
    for v in ("不做", "換題", "不做｜換題"):
        eq(rc("add", v, "q", "none", 30, registry=path, ledger=led), 0, "%s ends before any search and is exempt" % v, fails)
    for v in ("設定", "採用", "設定｜採用"):
        eq(rc("add", v, "q", "pick", 30, registry=path, ledger=led), 2, "%s without receipt is refused" % v, fails)
    eq(rc("add", "--quick", "設定", "q", "pick", 30, registry=path, ledger=led), 2, "--quick still needs receipt", fails)
    def fresh():
        with open(led, "a", encoding="utf-8") as fh: fh.write(receipt(minutes_ago=len(open(led, encoding="utf-8").readlines()) + 1) + "\n")
    fresh()
    p = run("add", "--quick", "採用", "q", "pick", 30, "--evidence", "none:測試", registry=path, ledger=led, raw=True)
    ok(p.returncode == 0 and "官方軸" not in p.stdout, "--quick needs receipt+evidence, no --official", fails)
    with open(led, "a", encoding="utf-8") as fh: fh.write(receipt(minutes_ago=1, gh_issues="ok", hn="unreachable", reddit="blocked") + "\n")
    p = run("add", "借鏡", "q", "pick", 90, registry=path, ledger=led)
    ok(p.returncode == 0 and "社群軸降級" in p.stdout, "one answering source passes but is called degraded", fails)
    p = run("audit", ledger=led)
    ok(p.returncode == 0 and all(x in p.stdout for x in ("quick 1", "no-search 3", "degraded 1", "社群證據：")),
       "audit counts how each card was backed: %r" % (p.stdout[-300:],), fails)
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
def test_official_is_required_except_quick_and_no_search(fails, tmp, path, fj, led):
    fresh = lambda: write_rows(led, [receipt()])  # noqa: E731  一張新收據放行一張 searched／降級卡
    p = run("add", "設定", "q", "c", 30, registry=path, raw=True)
    eq((p.returncode, "--official" in p.stderr, "none:" in p.stderr, rows_of(path)), (2, True, True, []),
       "add without --official exits 2 and explains the usage", fails)
    fresh()
    p = run("add", "採用", "q", "c", 30, registry=path, ledger=led, raw=True)
    eq((p.returncode, "--official" in p.stderr, rows_of(path)), (2, True, []), "設定／採用 without warning also need --official", fails)
    fresh()
    p = run("add", "--official", "none:無官方文件", "--evidence", "none:測試", "設定", "q", "c", 30, registry=path, ledger=led, raw=True)
    eq((p.returncode, len(rows_of(path))), (0, 1), "--official before the verdict works", fails)
    fresh()
    p = run("add", "設定", "q", "c", 30, "--official", "none:無官方文件", "--evidence", "none:測試", registry=path, ledger=led, raw=True)
    eq((p.returncode, len(rows_of(path))), (0, 2), "--official after the arguments works", fails)
    fresh()
    eq(rc("add", "--official", "none:無", "--evidence", "none:測試", "--quick", "採用", "q", "c", 30, registry=path, ledger=led, raw=True), 0,
       "--official and --quick combine", fails)
    eq(rc("add", "不做", "q", "c", 30, registry=path, raw=True), 0, "純 不做 is exempt from --official", fails)
    eq(rc("add", "換題", "q", "c", 30, registry=path, raw=True), 0, "純 換題 is exempt from --official", fails)
    fresh()
    eq(rc("add", "借鏡", "q", "c", 30, registry=path, ledger=led, raw=True), 2, "a searched verdict still needs --official", fails)
    eq(rc("add", "借鏡", "q", "c", 30, "--official", "none:無官方文件", "--evidence", "none:測試", registry=path, ledger=led, raw=True), 0,
       "the same searched verdict passes once --official is given", fails)
    eq(rc("add", "改用", "another question", "c", 30, "--official", "none:無官方文件", "--evidence", "none:測試", registry=path, ledger=led, raw=True), 2,
       "with --official but a used-up receipt it is still refused", fails)
    fresh()
    for bad in ("none:", "none:   ", "ftp://x/y", "not-a-url", ""):
        eq(rc("add", "--official", bad, "設定", "q", "c", 30, registry=path, ledger=led, raw=True), 2, "refuses --official %r" % bad, fails)
    eq(rc("add", "--official", registry=path, raw=True), 2, "--official without a value is a usage error", fails)
    eq(rc("add", "--official", "none:a", "--official", "none:b", "設定", "q", "c", 30, registry=path, raw=True), 2,
       "a second --official is a usage error", fails)
def test_official_http_checks_against_local_server(fails, tmp, path, fj, led):
    import http.server, threading
    hits = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            code = {"verify": 200, "gone": 404, "gd": 410, "private": 401, "forbidden": 403, "slow": 429}.get(self.path.strip("/").split("/")[0], 500)
            self.send_response(code); self.end_headers(); self.wfile.write(b"x")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/" % srv.server_address[1]
    sp = registry(tmp, "reg.http.tsv"); sl = registry(tmp, "led.http.jsonl")
    cnt = [0]
    def add(*a):
        cnt[0] += 1
        with open(sl, "a", encoding="utf-8") as fh: fh.write(receipt(minutes_ago=cnt[0]) + "\n")
        a = list(a)
        if a and a[0] == "add" and "--evidence" not in a:
            a = ["add", "--evidence", "none:測試"] + a[1:]
        return run(*a, registry=sp, ledger=sl, raw=True, resolve_public=True)
    write_rows(sl, [receipt()])
    rp  = run("add", "--quick", "採用", "q", "p", 30, "--evidence", "none:測試", registry=sp, ledger=sl, raw=True)
    eq((rp.returncode, len(rows_of(sp))), (0, 1), "setup: one --quick add opens the local ledger with one receipt", fails)
    try:
        p = add("add", "--official", base + "verify/x", "設定", "q", "verify/x", 30)
        eq((p.returncode, len(rows_of(sp)), ("官方軸：" + base + "verify/x") in p.stdout), (0, 2, True),
           "official URL 200 is verified and recorded", fails)
        for leaf, label in (("gone/y", "404"), ("gd/z", "410")):
            p = add("add", "--official", base + leaf, "設定", "q", leaf, 30)
            eq((p.returncode, len(rows_of(sp))), (2, 2), "official URL HTTP %s refuses the add" % label, fails)
        for leaf, label in (("private/p", "401"), ("forbidden/f", "403"), ("slow/r", "429")):
            p = add("add", "--official", base + leaf, "設定", "q", leaf, 30)
            eq((p.returncode, ("官方軸：" + base + leaf) in p.stdout), (0, True),
               "official URL HTTP %s counts as unverified and is recorded" % label, fails)
        eq(add("add", "--official", "http://127.0.0.1:9/x", "設定", "q", "c", 30).returncode, 2,
           "an unreachable official URL refuses the add", fails)
        eq(len(rows_of(sp)), 5, "setup row + verified + three unverified adds wrote rows; 404/410 wrote none", fails)
        eq(sorted(h for h in hits if h != "/"), ["/forbidden/f", "/gd/z", "/gone/y", "/private/p", "/slow/r", "/verify/x"],
           "each official URL was actually fetched once", fails)
        recs = [x for x in (json.loads(l) for l in open(sl, encoding="utf-8")) if x.get("kind") == "add"]
        eq([r.get("official") for r in recs[1:]], [base + x for x in ("verify/x", "private/p", "forbidden/f", "slow/r")],
           "official column stores the URL for verified and unverified alike", fails)
        eq([r.get("official_status") for r in recs[1:]], ["verified", "unverified", "unverified", "unverified"],
           "ledger records official_status per row (401/403/429 = unverified)", fails)
        eq(len(recs), 5, "the 404 and 410 adds wrote no record", fails)
    finally:
        srv.shutdown(); srv.server_close()
    p = run("audit", registry=sp, raw=True, ledger=sl)
    ok(p.returncode == 0 and "官方軸：verified 1｜unverified 3｜none 0｜舊紀錄無此欄 1" in p.stdout, "audit prints official-axis tally: %r" % p.stdout, fails)
def test_official_none_and_audit_tally(fails, tmp, path, fj, led):
    np_ = registry(tmp, "reg.none.tsv"); nl = registry(tmp, "led.none.jsonl")
    cnt2 = [0]
    def add(*a):
        cnt2[0] += 1
        with open(nl, "a", encoding="utf-8") as fh: fh.write(receipt(minutes_ago=cnt2[0]) + "\n")
        a = list(a)
        if a and a[0] == "add" and "--evidence" not in a:
            a = ["add", "--evidence", "none:測試"] + a[1:]
        return rc(*a, registry=np_, ledger=nl, raw=True)
    write_rows(nl, [json.dumps({"kind": "add", "mode": "quick", "verdict": "採用", "problem": "old", "ts": "2026-12-01T00:00:00+00:00"}),
                    receipt(), json.dumps({"kind": "add", "mode": "searched", "verdict": "借鏡", "problem": "old2", "ts": "2026-12-02T00:00:00+00:00"})])
    eq(add("add", "--official", "none:無官方文件", "設定", "q", "c", 30), 0, "none:reason accepted", fails)
    eq(add("add", "--quick", "採用", "q", "c", 30), 0, "--quick needs no --official", fails)
    eq(add("add", "不做", "q", "c", 30), 0, "純 不做 needs no --official", fails)
    recs = [json.loads(x) for x in open(nl, encoding="utf-8") if '"kind": "add"' in x]
    eq([r.get("official") for r in recs], [None, None, "none:無官方文件", None, None], "official stored on the add record only when given%s" % ("" if len(recs) == 5 else " (recs=%d)" % len(recs)), fails)
    ok(len(rows_of(np_)) == 3 and all(len(r.split("\t")) == 5 for r in rows_of(np_)),
       "official lives in the ledger, registry.tsv stays five columns", fails)
    p = run("audit", registry=np_, raw=True, ledger=nl)
    ok(p.returncode == 0 and "官方軸：verified 0｜unverified 0｜none 1｜舊紀錄無此欄 4" in p.stdout,
       "audit counts none and legacy records: %r" % p.stdout, fails)
def test_evidence_and_repo_facts_new_rules(fails, tmp, path, fj, led):
    import http.server, threading
    GOOD = ["https://u/1", "https://u/2", "https://u/3", "https://u/4"]
    counter = [0]
    def rec(answered=2, urls=GOOD, ago=None, outcomes=None):
        counter[0] += 1
        ts = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=counter[0] * 5 if ago is None else ago)
        if outcomes is None:
            outcomes = {"gh_issues": "ok" if answered >= 1 else "rate-limited", "hn": "ok" if answered >= 2 else ("unreachable" if answered == 1 else "rate-limited"), "reddit": "blocked"}
        sources = {k: {"outcome": v, "n": 1 if v == "ok" else 0} for k, v in outcomes.items()}
        return json.dumps({"kind": "search", "ts": ts.isoformat(timespec="seconds"), "queries": ["q"], "sources": sources, "urls": list(urls)})
    def fresh(answered=2, urls=GOOD, outcomes=None):
        with open(l2, "a", encoding="utf-8") as fh: fh.write(rec(answered, urls, outcomes=outcomes) + "\n")
    now = datetime.datetime.now(datetime.timezone.utc)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            leaf = self.path.rstrip("/").split("/")[-1]
            if leaf == "gone": code, data = 404, {}
            elif leaf == "forbid": code, data = 403, {}
            else:
                code = 200
                if leaf == "small": stars, pushed = 12, (now - datetime.timedelta(days=1)).isoformat()
                elif leaf == "old": stars, pushed = 9000, (now - datetime.timedelta(days=400)).isoformat()
                else: stars, pushed = 9000, (now - datetime.timedelta(days=1)).isoformat()
                data = {"stargazers_count": stars, "license": {"spdx_id": "MIT"}, "pushed_at": pushed, "archived": False, "html_url": "https://github.com/acme/" + leaf}
            self.send_response(code); self.end_headers()
            if code == 200: self.wfile.write(json.dumps(data).encode())
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = "http://127.0.0.1:%d" % srv.server_address[1]
    reg = registry(tmp, "reg.new.tsv"); l2 = registry(tmp, "led.new.jsonl")
    try:
        def add_raw(*a, **kw):
            return run("add", *a, registry=reg, ledger=l2, raw=True, github=api, **kw)
        def rowsn(): return len(rows_of(reg))
        # 不做 no receipt 0; 設定 no receipt 2; --quick 採用 no receipt 2
        eq(add_raw("不做", "q", "c", 30).returncode, 0, "不做 no receipt allowed", fails)
        n0 = rowsn()
        eq(add_raw("設定", "q", "c", 30).returncode, 2, "設定 no receipt refused", fails)
        eq(add_raw("--quick", "採用", "q", "c", 30).returncode, 2, "--quick 採用 no receipt refused", fails)
        eq(rowsn(), n0, "refusals wrote no rows", fails)
        # --quick 採用 with receipt+evidence no official ->0
        fresh(); p = add_raw("--quick", "採用", "q", "c", 30, "--evidence", GOOD[0])
        ok(p.returncode == 0 and "官方軸" not in p.stdout, "--quick 採用 with receipt+evidence no official passes", fails)
        # 設定 with receipt no evidence -> 2; receipt reusable after
        fresh(); before = rowsn(); p = add_raw("--official", "none:x", "設定", "q", "c", 30)
        eq((p.returncode, rowsn()), (2, before), "設定 with receipt no evidence refused, no row", fails)
        # evidence url not in urls -> 2; then same receipt valid evidence -> 0
        p = add_raw("--official", "none:x", "--evidence", "https://nope/9", "設定", "q", "c", 30)
        eq((p.returncode, rowsn()), (2, before), "evidence not in receipt urls refused", fails)
        p = add_raw("--official", "none:x", "--evidence", GOOD[3], "設定", "q", "c", 30)
        ok(p.returncode == 0 and ("社群證據：" + GOOD[3]) in p.stdout, "refused attempt did not consume receipt; valid evidence passes", fails)
        # none blank -> 2; none reason -> 0 prints
        fresh(); p = add_raw("--official", "none:x", "--evidence", "none:   ", "設定", "q", "c", 30)
        eq(p.returncode, 2, "none blank reason refused", fails)
        p = add_raw("--official", "none:x", "--evidence", "none:結果都不對題", "設定", "q", "c", 30)
        ok(p.returncode == 0 and "社群證據：無（結果都不對題）" in p.stdout, "none evidence passes and prints: rc=%s out=%r err=%r" % (p.returncode, p.stdout[:200], p.stderr[:200]), fails)
        # 0 answered -> 2; 1 answered -> 0 degraded
        fresh(answered=0); p = add_raw("--official", "none:x", "--evidence", "none:r", "設定", "q", "c", 30)
        eq(p.returncode, 2, "0 answered source refused", fails)
        fresh(answered=1); p = add_raw("--official", "none:x", "--evidence", "none:r", "設定", "q", "c", 30)
        ok(p.returncode == 0 and "社群軸降級" in p.stdout, "1 answered source passes degraded", fails)
        # repo facts: 9000 stars
        fresh(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "採用", "q", "acme/good", 30)
        ok(p.returncode == 0 and "9000" in p.stdout and "專案數據（GitHub API，" in p.stdout, "9000 stars 採用 passes and prints facts rc=%s out=%r err=%r" % (p.returncode,p.stdout[:200],p.stderr[:200]), fails)
        recs = [json.loads(l) for l in open(l2, encoding="utf-8") if '"kind": "add"' in l]
        ok(recs[-1].get("repo_facts", {}).get("stargazers_count") == 9000, "repo_facts stars 9000 recorded", fails)
        # 12 stars: without 警示 ->2 prints 12; with 警示 ->0
        fresh(); before = rowsn(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "借鏡", "q", "acme/small", 30)
        ok(p.returncode == 2 and "12" in p.stderr and rowsn() == before, "12 stars without warning refused with actual value, no row", fails)
        fresh(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "借鏡", "q", "acme/small（警示：小）", 30)
        eq(p.returncode, 0, "12 stars with 警示 passes", fails)
        # 400 days no push -> 2
        fresh(); before = rowsn(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "採用", "q", "acme/old", 30)
        ok(p.returncode == 2 and rowsn() == before, "400-day stale repo refused, no row", fails)
        # 404 ->2; 403 ->0 unavailable
        fresh(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "採用", "q", "acme/gone", 30)
        eq(p.returncode, 2, "404 repo refused", fails)
        fresh(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "採用", "q", "acme/forbid", 30)
        ok(p.returncode == 0 and "專案數據：未取得，不得填數字" in p.stdout, "403 repo passes with unavailable message", fails)
        recs = [json.loads(l) for l in open(l2, encoding="utf-8") if '"kind": "add"' in l]
        ok(recs[-1].get("repo_facts") == "unavailable", "403 repo_facts recorded unavailable", fails)
        # no owner/repo -> no repo facts message
        fresh(); p = add_raw("--official", "none:x", "--evidence", GOOD[0], "採用", "q", "pick", 30)
        ok(p.returncode == 0 and "專案數據：無 repo，不得填星數" in p.stdout, "no owner/repo passes with no-repo message: rc=%s out=%r err=%r" % (p.returncode, p.stdout[:200], p.stderr[:200]), fails)
        # evidence list in ledger
        ok(isinstance(recs[-1].get("evidence"), list) and recs[-1]["evidence"] == [GOOD[0]], "evidence recorded as list", fails)
    finally:
        srv.shutdown(); srv.server_close()
def test_local_paths_not_repos(fails, tmp, path, fj, led):
    import http.server, threading
    hits = []
    now = datetime.datetime.now(datetime.timezone.utc)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path in ("/repos/acme/missing", "/repos/scripts/a.py"):
                self.send_response(404); self.end_headers(); return
            data = {"stargazers_count": 9000, "license": {"spdx_id": "MIT"},
                    "pushed_at": (now - datetime.timedelta(days=1)).isoformat(), "archived": False,
                    "html_url": "https://github.com/" + self.path.replace("/repos/", "")}
            self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(data).encode())
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = "http://127.0.0.1:%d" % srv.server_address[1]
    reg, l2 = registry(tmp, "reg.local.tsv"), registry(tmp, "led.local.jsonl")
    counter = [0]
    def fresh():
        counter[0] += 1
        ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=counter[0] * 10)).isoformat(timespec="seconds")
        with open(l2, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": "search", "ts": ts, "queries": ["q"],
                                 "sources": {"gh_issues": {"outcome": "ok", "n": 1}, "hn": {"outcome": "ok", "n": 1}}, "urls": []}) + "\n")
    def add(choice):
        fresh(); before = len(rows_of(reg))
        return run("add", "--official", "none:x", "--evidence", "none:測試", "採用", "q", choice, 30,
                   registry=reg, ledger=l2, raw=True, github=api), before
    try:
        # 表列 1：本機路徑不呼叫 API
        locals_ = ("./skills/foo", "首選 ./skills/foo（理由）", "../x/y", "~/x/y", "/Users/x/y")
        for choice in locals_:
            eq(wr.choice_repo(choice), None, "choice_repo local path %r -> None" % choice, fails)
            n_before = len(hits)
            p, before = add(choice)
            ok(p.returncode == 0 and len(rows_of(reg)) == before + 1 and "無 repo，不得填星數" in p.stdout and len(hits) == n_before,
               "local path %r no API call, passes as no repo: rc=%s hits=%r err=%r" % (choice, p.returncode, hits[n_before:], p.stderr[:160]), fails)
        # 表列 2：repo 名含小數點 vercel/next.js 要查 API（不可被小數點略過）
        eq(wr.choice_repo("vercel/next.js"), ("vercel", "next.js"), "choice_repo accepts dotted repo", fails)
        p, before = add("vercel/next.js")
        ok(p.returncode == 0 and len(rows_of(reg)) == before + 1 and hits[-1:] == ["/repos/vercel/next.js"] and "9000" in p.stdout,
           "vercel/next.js queries API and passes with 9000 stars: rc=%s hits=%r out=%r err=%r" % (p.returncode, hits[-1:], p.stdout[:160], p.stderr[:160]), fails)
        # 表列 2：scripts/a.py 也要查 API；404 回 2 並提示改寫 ./
        eq(wr.choice_repo("scripts/a.py"), ("scripts", "a.py"), "choice_repo treats extension token as owner/repo", fails)
        p, before = add("scripts/a.py")
        ok(p.returncode == 2 and len(rows_of(reg)) == before and hits[-1:] == ["/repos/scripts/a.py"] and "若是本機路徑，請改寫成 ./ 開頭" in p.stderr,
           "scripts/a.py calls API, 404 exit 2 with ./ rewrite hint: rc=%s hits=%r err=%r" % (p.returncode, hits[-1:], p.stderr[:240]), fails)
        # 表列 3：GitHub URL 各種後綴都取 owner/repo 查 API
        urls = ["https://github.com/acme/good", "https://github.com/acme/good.git",
                "https://github.com/acme/good/tree/main/x", "https://github.com/acme/good/blob/main/a.py",
                "https://github.com/acme/good?tab=readme", "https://github.com/acme/good#readme",
                "github.com/acme/good", "首選 `https://github.com/acme/good`"]
        for choice in urls:
            eq(wr.choice_repo(choice), ("acme", "good"), "choice_repo GitHub URL %r" % choice, fails)
            n_before = len(hits); p, before = add(choice)
            ok(p.returncode == 0 and len(rows_of(reg)) == before + 1 and hits[n_before:] == ["/repos/acme/good"],
               "GitHub URL %r queries API owner/repo: rc=%s hits=%r err=%r" % (choice, p.returncode, hits[n_before:], p.stderr[:160]), fails)
        # 表列 4：其他網站網址不當專案、不呼叫 API
        for choice in ("https://gitlab.com/acme/good", "https://example.com/acme/good", "看 https://bitbucket.org/acme/good"):
            eq(wr.choice_repo(choice), None, "choice_repo other-site URL %r -> None" % choice, fails)
            n_before = len(hits); p, before = add(choice)
            ok(p.returncode == 0 and len(hits) == n_before and len(rows_of(reg)) == before + 1,
               "other-site URL %r no API call: rc=%s hits=%r" % (choice, p.returncode, hits[n_before:]), fails)
        # 表列 5：裸多層路徑不當專案、不呼叫 API
        for choice in ("a/b/c", "skills/sub/foo.py", "看 a/b/c 範例"):
            eq(wr.choice_repo(choice), None, "choice_repo bare multi-layer path %r -> None" % choice, fails)
            n_before = len(hits); p, before = add(choice)
            ok(p.returncode == 0 and len(hits) == n_before and len(rows_of(reg)) == before + 1,
               "bare multi-layer path %r no API call: rc=%s hits=%r" % (choice, p.returncode, hits[n_before:]), fails)
        # 表列 6：本機路徑與 owner/repo 同時出現 → 查那個 owner/repo
        mixed = "本機 ./skills/foo 或 vercel/next.js 兩者比較"
        eq(wr.choice_repo(mixed), ("vercel", "next.js"), "choice_repo picks owner/repo alongside local path", fails)
        n_before = len(hits); p, before = add(mixed)
        ok(p.returncode == 0 and len(rows_of(reg)) == before + 1 and hits[n_before:] == ["/repos/vercel/next.js"],
           "mixed local path + owner/repo queries owner/repo: rc=%s hits=%r err=%r" % (p.returncode, hits[n_before:], p.stderr[:160]), fails)
        # acme/missing 404 提示
        n_before = len(hits); p, before = add("acme/missing")
        ok(p.returncode == 2 and len(rows_of(reg)) == before and hits[n_before:] == ["/repos/acme/missing"] and "若是本機路徑，請改寫成 ./ 開頭" in p.stderr,
           "404 message tells to rewrite local path with ./", fails)
    finally:
        srv.shutdown(); srv.server_close()

def test_ssrf_official_blocks_internal_urls(fails, tmp, path, fj, led):
    import http.server, threading
    hits = []
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200); self.end_headers(); self.wfile.write(b"x")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/internal" % srv.server_address[1]
    write_rows(led, [receipt()])
    try:
        p = run("add", "--official", url, "設定", "q", "c", 30, registry=path, ledger=led)
    finally:
        srv.shutdown(); srv.server_close()
    eq(p.returncode, 2, "official loopback URL must be refused", fails)
    ok("安全檢查" in p.stderr and "禁止範圍" in p.stderr, "refusal explains blocked address: %r" % p.stderr[:160], fails)
    eq((hits, rows_of(path)), ([], []), "blocked official URL made no request and wrote no row", fails)

def test_concurrent_add_same_receipt_one_wins(fails, tmp, path, fj, led):
    reg = registry(tmp, "reg.concurrent.tsv"); led2 = registry(tmp, "led.concurrent.jsonl")
    write_rows(led2, [receipt()])
    code = ("import sys, time\n"
            "sys.path.insert(0, %r)\n"
            "import wheel_registry as wr\n"
            "if sys.argv[1] == 'slow':\n"
            "    def fake(v):\n"
            "        time.sleep(1.2)\n"
            "        return ('unverified', v)\n"
            "    wr.check_official = fake\n"
            "sys.exit(wr.main(['wheel_registry.py'] + sys.argv[2:]))\n") % os.path.dirname(CLI)
    env = dict(os.environ, WHEEL_REGISTRY=reg, WHEEL_LEDGER=led2,
               WHEEL_FORCE=os.path.join(tmp, "force.json"))
    slow = subprocess.Popen([sys.executable, "-c", code, "slow", "add", "--official", "https://example.test/a",
                             "--evidence", "none:測試", "設定", "q", "c", "30"], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    import time as _time
    _time.sleep(0.25)
    fast = subprocess.Popen([sys.executable, "-c", code, "fast", "add", "--official", "none:x",
                             "--evidence", "none:測試", "設定", "q", "c", "30"], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    slow.wait(timeout=10); fast.wait(timeout=10)
    codes = sorted([slow.returncode, fast.returncode])
    eq(codes, [0, 2], "concurrent adds sharing one receipt: exactly one succeeds", fails)
    eq(len(rows_of(reg)), 1, "concurrent adds with one receipt write exactly one row", fails)
    recs = [json.loads(l) for l in open(led2, encoding="utf-8") if '"kind": "add"' in l]
    eq(len(recs), 1, "concurrent adds record receipt use only once", fails)

def test_evidence_from_earlier_fresh_receipt(fails, tmp, path, fj, led):
    now = datetime.datetime.now(datetime.timezone.utc)
    first = json.dumps({"kind": "search", "ts": (now - datetime.timedelta(minutes=5)).isoformat(timespec="seconds"),
                        "queries": ["q1"], "sources": {"gh_issues": {"outcome": "ok", "n": 1}, "hn": {"outcome": "ok", "n": 1}},
                        "urls": ["https://old/1"]})
    second = json.dumps({"kind": "search", "ts": (now - datetime.timedelta(minutes=1)).isoformat(timespec="seconds"),
                         "queries": ["q2"], "sources": {"gh_issues": {"outcome": "ok", "n": 1}, "hn": {"outcome": "ok", "n": 1}},
                         "urls": []})
    write_rows(led, [first, second])
    p = run("add", "--official", "none:x", "--evidence", "https://old/1", "設定", "q", "c", 30, registry=path, ledger=led, raw=True)
    eq(p.returncode, 0, "evidence URL found in an earlier fresh unused receipt is accepted: %r" % p.stderr[:160], fails)
    p2 = run("add", "--official", "none:x", "--evidence", "https://never/1", "設定", "q", "c", 30, registry=path, ledger=led, raw=True)
    eq(p2.returncode, 2, "URL absent from every receipt is still refused", fails)

def test_ssrf_address_rules_redirect_with_injected_io(fails, tmp, path, fj, led):
    import socket as _sock
    old_resolve, old_open = wr._resolve_host, wr._open_url
    opened = []
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"x"
    def fake_open(req, timeout):
        opened.append(req.full_url)
        return Resp()
    try:
        wr._open_url = fake_open
        for addr in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.1.1", "240.0.0.1", "224.0.0.1",
                     "0.0.0.0", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1"):
            wr._resolve_host = lambda host, port, a=addr: [(_sock.AF_INET6 if ":" in a else _sock.AF_INET, _sock.SOCK_STREAM, 6, '', (a, port))]
            status, msg = wr.check_official("https://docs.example/page")
            ok(status is None and "安全檢查" in msg, "official URL blocks %s: %r" % (addr, msg), fails)
        eq(opened, [], "blocked addresses never opened", fails)
        wr._resolve_host = lambda host, port: [(_sock.AF_INET, _sock.SOCK_STREAM, 6, '', ("93.184.216.34", port))]
        eq(wr.check_official("https://docs.example/page"), ("verified", "https://docs.example/page"),
           "public address with fake open verifies", fails)
        # redirect destination checked before following
        handler = wr._SafeRedirect()
        wr._resolve_host = lambda host, port: [(_sock.AF_INET, _sock.SOCK_STREAM, 6, '', ("127.0.0.1", port))]
        try:
            handler.redirect_request(None, None, 302, "Found", {}, "http://127.0.0.1/secret")
            raised = False
        except wr.OfficialUnsafe as e:
            raised = "轉址目的地不安全" in str(e) and "禁止範圍" in str(e)
        ok(raised, "redirect to blocked address is refused", fails)
        wr._resolve_host = lambda host, port: [(_sock.AF_INET, _sock.SOCK_STREAM, 6, '', ("93.184.216.34", port))]
        def unsafe_open(req, timeout): raise wr.OfficialUnsafe("轉址目的地不安全：位址 127.0.0.1 在禁止範圍")
        wr._open_url = unsafe_open
        status, msg = wr.check_official("https://docs.example/page")
        ok(status is None and "安全檢查" in msg, "OfficialUnsafe fails add without marking verified", fails)
        ok(wr.OFFICIAL_MAX_REDIRECTS == 5 and wr._SafeRedirect.max_redirections == 5, "redirect count capped", fails)
    finally:
        wr._resolve_host, wr._open_url = old_resolve, old_open

def test_official_connection_uses_the_checked_address(fails, tmp, path, fj, led):
    """DNS 第一次回公開位址、連線時換成 loopback：不可連到內部服務。"""
    import http.server, socket as _sock, threading
    hits = []
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.headers.get("Host")); self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    old_resolve, old_blocked, old_getaddrinfo = wr._resolve_host, wr._blocked_ip, _sock.getaddrinfo
    info = lambda a, p: [(_sock.AF_INET, _sock.SOCK_STREAM, 6, '', (a, p))]
    calls = []
    def rebind(host, p, *a, **k):
        if host != "docs.example": return old_getaddrinfo(host, p, *a, **k)
        calls.append(host)
        return info("93.184.216.34" if len(calls) == 1 else "127.0.0.1", p)
    try:
        _sock.getaddrinfo = rebind
        status, msg = wr.check_official("http://docs.example:%d/x" % port)
        ok(status is None and "安全檢查" in msg, "DNS rebinding to loopback is refused: %r" % (msg,), fails)
        eq(hits, [], "rebinding never reaches the internal service", fails)
        # 檢查通過的位址就是實際連線的位址，Host 標頭仍是原主機名稱
        _sock.getaddrinfo = old_getaddrinfo
        wr._resolve_host = lambda host, p: info("127.0.0.1", p)
        wr._blocked_ip = lambda addr: False
        eq(wr.check_official("http://docs.example:%d/x" % port)[0], "verified", "connects to the address that was checked", fails)
        eq(hits, ["docs.example:%d" % port], "original host name kept in the request", fails)
    finally:
        wr._resolve_host, wr._blocked_ip, _sock.getaddrinfo = old_resolve, old_blocked, old_getaddrinfo
        server.shutdown(); server.server_close()

def test_none_evidence_only_uses_latest_receipt(fails, tmp, path, fj, led):
    now = datetime.datetime.now(datetime.timezone.utc)
    older = json.dumps({"kind": "search", "ts": (now - datetime.timedelta(minutes=5)).isoformat(timespec="seconds"),
                        "queries": ["older"], "sources": {"gh_issues": {"outcome": "ok", "n": 1}, "hn": {"outcome": "ok", "n": 1}},
                        "urls": ["https://old/1"]})
    newer = json.dumps({"kind": "search", "ts": (now - datetime.timedelta(minutes=1)).isoformat(timespec="seconds"),
                        "queries": ["newer"], "sources": {"gh_issues": {"outcome": "ok", "n": 1}, "hn": {"outcome": "ok", "n": 1}},
                        "urls": []})
    write_rows(led, [older, newer])
    p1 = run("add", "--official", "none:x", "--evidence", "none:測試", "設定", "q1", "c", 30, registry=path, ledger=led, raw=True)
    eq(p1.returncode, 0, "none evidence consumes the latest receipt: %r" % p1.stderr[:160], fails)
    p2 = run("add", "--official", "none:x", "--evidence", "none:測試", "設定", "q2", "c", 30, registry=path, ledger=led, raw=True)
    eq((p2.returncode, len(rows_of(path))), (2, 1), "second none-evidence add must not fall back to older receipt", fails)
    p3 = run("add", "--official", "none:x", "--evidence", "https://old/1", "設定", "q3", "c", 30, registry=path, ledger=led, raw=True)
    eq((p3.returncode, len(rows_of(path))), (0, 2), "evidence URL from earlier unused receipt is still accepted", fails)

def test_help_documents_evidence_and_no_stale_exemption(fails, tmp, path, fj, led):
    p = run("--help", raw=True)
    text = p.stdout + p.stderr
    ok(p.returncode == 0 and "--evidence" in text, "help documents --evidence: %r" % text[:200], fails)
    ok("首選欄無「警示」" not in text and "只含 不做／換題／設定／採用" not in text,
       "help has no stale exemption wording", fails)
    ok("--quick" in text and "仍要" in text, "help states --quick still needs receipt/evidence", fails)

def test_no_fcntl_windows_lock_fallback(fails, tmp, path, fj, led):
    moddir = os.path.join(tmp, "nofcntl"); os.makedirs(moddir)
    write_rows(os.path.join(moddir, "fcntl.py"), ["raise ImportError('blocked fcntl')"])
    reg = os.path.join(tmp, "reg.nofcntl.tsv")
    write_rows(reg, [today() + "\t採用\toldcard\tfoo\t" + today(90)])
    p = run("find", "oldcard", registry=reg, ledger=led, pythonpath=moddir)
    ok(p.returncode == 0 and "[有效]" in p.stdout, "find works when import fcntl fails: rc=%s err=%r" % (p.returncode, p.stderr[:120]), fails)
    eq(run("--help", raw=True, pythonpath=moddir).returncode, 0, "help works without fcntl", fails)
    eq(run("check", registry=reg, pythonpath=moddir).returncode, 0, "check works without fcntl", fails)
    eq(run("audit", registry=reg, ledger=led, pythonpath=moddir).returncode, 0, "audit works without fcntl", fails)
    eq(run("force", "status", force=fj, pythonpath=moddir).returncode, 0, "force status works without fcntl", fails)
    with open(os.path.join(moddir, "msvcrt.py"), "w", encoding="utf-8") as fh:
        fh.write("import os\nLOG=os.path.join(os.path.dirname(__file__),'msvcrt.log')\n"
                 "LK_LOCK=11\nLK_UNLCK=12\n"
                 "def locking(fd, mode, n):\n"
                 "    open(LOG,'a').write('%d:%d\\n' % (mode, n))\n")
    led2 = os.path.join(tmp, "led.msvcrt.jsonl"); reg2 = os.path.join(tmp, "reg.msvcrt.tsv")
    write_rows(led2, [receipt()])
    p = run("add", "--official", "none:test", "--evidence", "none:test", "設定", "q", "c", 30,
            registry=reg2, ledger=led2, pythonpath=moddir)
    ok(p.returncode == 0, "add uses fake msvcrt lock when fcntl missing: rc=%s err=%r" % (p.returncode, p.stderr[:160]), fails)
    calls = open(os.path.join(moddir, "msvcrt.log")).read().splitlines() if os.path.exists(os.path.join(moddir, "msvcrt.log")) else []
    ok(any(c.startswith("11:") for c in calls) and any(c.startswith("12:") for c in calls),
       "msvcrt lock and unlock were called: %r" % calls, fails)
    nodir = os.path.join(tmp, "nolock"); os.makedirs(nodir)
    write_rows(os.path.join(nodir, "fcntl.py"), ["raise ImportError('blocked fcntl')"])
    led3 = os.path.join(tmp, "led.nolock.jsonl"); reg3 = os.path.join(tmp, "reg.nolock.tsv")
    write_rows(led3, [receipt()])
    p = run("add", "--official", "none:test", "--evidence", "none:test", "設定", "q", "c", 30,
            registry=reg3, ledger=led3, pythonpath=nodir)
    ok(p.returncode != 0 and not rows_of(reg3) and "鎖" in p.stderr,
       "add fails clearly and writes no row when neither lock backend exists: rc=%s err=%r rows=%r" % (p.returncode, p.stderr[:160], rows_of(reg3)), fails)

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
