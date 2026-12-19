#!/usr/bin/env python3
"""No-network self-check for wheel_community.py."""
import contextlib, io, json, os, sys, tempfile, threading, time, urllib.error
__test__ = False
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import wheel_community as wc  # noqa: E402
import test_wheel_registry as regtest  # noqa: E402
CHECKS, FAILS = [], []
def check(cond, label):
    CHECKS.append(label)
    if not cond: FAILS.append(label)
@contextlib.contextmanager
def patch(name, value):
    old = getattr(wc, name)
    setattr(wc, name, value)
    try: yield
    finally: setattr(wc, name, old)
def search_without_gh(*args, **kwargs):
    with patch("gh_ready", lambda *a, **k: False): return wc.search(*args, **kwargs)
def run_reddit(fake, query="q"):
    with patch("http_json", fake): return search_without_gh([query], 5, None, sources=(("reddit", wc.src_reddit),))
def post():
    return {"title":"A post","permalink":"/r/x/1","score":7,"num_comments":3,"subreddit":"x","created_utc":1767312000}
def test_outcomes_keep_failure_apart_from_silence():
    def hits(q, n, r): return [wc.item("t " + q, "https://x/" + q)]
    def empty(q, n, r): return []
    def limited(q, n, r): raise urllib.error.HTTPError("u", 429, "slow down", None, None)
    def refused(q, n, r): raise urllib.error.HTTPError("u", 403, "forbidden", None, None)
    def down(q, n, r): raise urllib.error.URLError("no route")
    def skipped(q, n, r): raise RuntimeError("skipped")
    report = search_without_gh(["a", "b"], 5, None, sources=(("hits", hits), ("empty", empty),
        ("limited", limited), ("down", down), ("skipped", skipped), ("refused", refused)))
    got = {k: v["outcome"] for k, v in report.items()}
    check(got == {"hits": "ok", "empty": "no-results", "limited": "rate-limited", "down": "unreachable",
                  "skipped": "skipped", "refused": "blocked"}, "each source reports its own outcome: %r" % got)
    check(len(report["hits"]["items"]) == 2, "hits from both phrasings are kept")
def test_merge_dedupes_and_survives_a_partial_failure():
    a = wc.item("one", "https://x/1")
    outcome, items = wc.merge([("rate-limited", []), ("ok", [a, a]), ("ok", [a])])
    check(outcome == "ok" and len(items) == 1, "one query getting through is an answer, de-duplicated")
    check(wc.merge([("ok", []), ("ok", [])])[0] == "no-results", "answered with nothing is no-results")
    check(wc.merge([("unreachable", []), ("unreachable", [])])[0] == "unreachable", "never answered is not no-results")
def test_scrub_strips_what_identifies_the_machine():
    home = os.path.expanduser("~")
    out = wc.scrub("ENOENT %s/proj/a.js mail me@example.com tx 0x%s" % (home, "ab" * 32))
    check(home not in out, "home path removed")
    check("me@example.com" not in out and "<email>" in out, "e-mail removed")
    check("ab" * 32 not in out and "<hex>" in out, "long hex removed")
    check("ENOENT" in out and "a.js" in out, "the error text itself survives")
def test_parsers_read_each_api_shape():
    check(wc.parse_gh_api({"items": [{"title": "T", "html_url": "u", "comments": 3,
        "updated_at": "2026-01-02T00:00:00Z", "state": "open"}]})
        == [wc.item("T", "u", comments=3, date="2026-01-02", state="open")], "GitHub search API")
    check(wc.parse_gh_search([{"title": "T", "url": "u", "commentsCount": 1,
        "updatedAt": "2026-01-02T00:00:00Z", "state": "closed"}])[0]["state"] == "closed", "gh search --json")
    check(wc.parse_hn({"hits": [{"objectID": "7", "title": "T", "points": 9, "num_comments": 2,
        "created_at": "2026-01-02T00:00:00Z"}]})[0]["url"] == "https://news.ycombinator.com/item?id=7", "Hacker News")
    check(wc.parse_so({"items": [{"title": "T", "link": "u", "score": 4, "answer_count": 1,
        "is_answered": True, "creation_date": 1767312000}]})[0]["state"] == "answered", "Stack Overflow")
    reddit_row={"title":"T","permalink":"/r/x/1","score":5,"num_comments":6,"subreddit":"x","created_utc":1767312000}
    check(wc.parse_reddit({"data":{"children":[{"data":reddit_row}]}})[0]["url"]=="https://www.reddit.com/r/x/1","Reddit")
    check(wc.parse_pullpush({"data": [reddit_row]})[0]["url"] == "https://www.reddit.com/r/x/1",
          "pullpush archive rows parse like Reddit rows")
    check(wc.parse_pullpush(None) == [] and wc.parse_pullpush({}) == [], "empty pullpush payloads are empty, not errors")
    check(wc.parse_gh_discussions({"data": {"search": {"nodes": [None, {"title": "T", "url": "u", "upvoteCount": 2,
        "isAnswered": True, "updatedAt": "2026-01-02T00:00:00Z", "comments": {"totalCount": 3}}]}}})[0]["comments"] == 3,
        "GitHub Discussions (null nodes skipped)")
    check(wc.parse_hn({}) == [] and wc.parse_reddit(None) == [], "empty payloads are empty, not errors")
def test_reddit_falls_back_to_pullpush_and_marks_it():
    calls = []
    def fake(url):
        calls.append(url)
        if "pullpush" in url: return {"data": [post()]}
        raise urllib.error.HTTPError(url, 403, "forbidden", None, None)
    report = run_reddit(fake, "jsonrepair quotes")
    r = report["reddit"]
    check(r["outcome"] == "ok" and r.get("via") == "pullpush", "Reddit 403 falls back to pullpush and says so")
    check(r["items"] and r["items"][0]["url"] == "https://www.reddit.com/r/x/1", "pullpush fallback keeps Reddit result URLs")
    check(any("api.pullpush.io" in u and "jsonrepair%20quotes" in u for u in calls), "pullpush archive query is url-encoded")
    check("經 pullpush 存檔" in wc.render(["jsonrepair quotes"], report), "archive use is visible in rendered output")
    check(wc.receipt_line({"reddit": {"outcome": "ok", "n": 1, "via": "pullpush"}}) == "reddit ok 1 via pullpush",
          "archive use is visible in the receipt line")
def test_reddit_archive_failure_keeps_the_official_outcome():
    calls = []
    def fake(url):
        calls.append(url)
        if "pullpush" in url: raise urllib.error.URLError("down")
        raise urllib.error.HTTPError(url, 403, "forbidden", None, None)
    report = run_reddit(fake)
    check(report["reddit"]["outcome"] == "blocked", "archive failure does not replace the official outcome")
    check("via" not in report["reddit"], "failed archive use is not marked as a source")
    check(len(calls) == 2, "archive failure still means both endpoints were tried")
def test_reddit_success_does_not_touch_the_archive():
    calls = []
    def fake(url):
        calls.append(url)
        if "pullpush" in url: raise AssertionError("archive called")
        return {"data": {"children": [{"data": post()}]}}
    report = run_reddit(fake)
    check(report["reddit"]["outcome"]=="ok" and "via" not in report["reddit"],"Reddit success needs no archive marker")
    check(not any("pullpush" in u for u in calls), "official Reddit success does not call pullpush")
def test_receipt_opens_the_registry_gate():
    with tempfile.TemporaryDirectory() as tmp:
        led, reg = os.path.join(tmp, "w", "ledger.jsonl"), os.path.join(tmp, "r.tsv")
        old = os.environ.get("WHEEL_LEDGER")
        os.environ["WHEEL_LEDGER"] = led
        try:
            report = {"gh_issues": {"outcome": "ok", "items": [wc.item("T", "https://x/1")]},
                      "hn": {"outcome": "no-results", "items": []}, "reddit": {"outcome": "rate-limited", "items": []}}
            entry = wc.write_receipt(["q"], report)
        finally:
            if old is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old
        with open(led, encoding="utf-8") as fh: lines = [json.loads(x) for x in fh]
        check(len(lines) == 1 and lines[0]["kind"] == "search" and lines[0]["sources"]["reddit"]["outcome"] == "rate-limited",
              "one receipt line, outcomes preserved")
        check(wc.receipt_line(entry["sources"]) == "gh_issues ok 1｜hn no-results｜reddit rate-limited",
              "receipt line reads the same as the ledger")
        p = regtest.run("add", "借鏡", "q", "pick", 90, registry=reg, ledger=led)
        check(p.returncode == 0 and "社群收據：" in p.stdout, "a receipt this script wrote is accepted by wheel_registry add")
def test_parallel_queries_overlap():
    active, peak, lock = [0], [0], threading.Lock()
    def fake_one(fn, q, limit, repo):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(.03)
        with lock: active[0] -= 1
        return "ok", []
    sources = tuple((str(i), lambda q, n, r: []) for i in range(6))
    with patch("one", fake_one): search_without_gh(["a", "b"], 3, None, sources=sources)
    check(peak[0] > 1, "blindspot-a parallel queries overlap (peak=%d)" % peak[0])
def test_results_print_before_receipt_write():
    report = {"x": {"outcome": "ok", "items": []}}
    def boom(*args): raise OSError("disk full")
    out = io.StringIO()
    with patch("search", lambda *a, **k: report), patch("write_receipt", boom):
        try:
            with contextlib.redirect_stdout(out): wc.main(["wheel_community.py", "q"])
        except OSError: pass
    check("查詢：" in out.getvalue(), "blindspot-b results print before receipt write")
def test_gh_ready_caches_false():
    calls, old_which, old_gh = [], wc.shutil.which, wc._GH
    wc.shutil.which = lambda name: calls.append(name) or None
    wc._GH = None
    try: first, second = wc.gh_ready(), wc.gh_ready()
    finally: wc.shutil.which, wc._GH = old_which, old_gh
    check(first is False and second is False and len(calls) == 1,
          "blindspot-c gh_ready caches False (first=%r, probes=%d)" % (first, len(calls)))
def test_malformed_reddit_payload_falls_back_to_archive():
    calls = []
    def fake(url):
        calls.append(url)
        if "pullpush" in url: return {"data": [post()]}
        return {"data": {"children": None}}
    r = run_reddit(fake)["reddit"]
    check(r["outcome"] == "ok" and r.get("via") == "pullpush" and any("pullpush" in u for u in calls),
          "blindspot-e malformed Reddit payload falls back to archive")
def main():
    for fn in (test_outcomes_keep_failure_apart_from_silence, test_merge_dedupes_and_survives_a_partial_failure,
               test_scrub_strips_what_identifies_the_machine, test_parsers_read_each_api_shape,
               test_reddit_falls_back_to_pullpush_and_marks_it, test_reddit_archive_failure_keeps_the_official_outcome,
               test_reddit_success_does_not_touch_the_archive, test_receipt_opens_the_registry_gate,
               test_parallel_queries_overlap, test_results_print_before_receipt_write,
               test_gh_ready_caches_false, test_malformed_reddit_payload_falls_back_to_archive):
        try: fn()
        except Exception as e: FAILS.append("%s raised %r" % (fn.__name__, e))
    for f in FAILS: print("FAIL ", f)
    if FAILS:
        print("\n%d of %d checks failed" % (len(FAILS), len(CHECKS)))
        return 1
    print("PASS  %d checks: outcomes, merge, scrub, seven parsers, pullpush fallback, receipt -> registry gate" % len(CHECKS))
    return 0
if __name__ == "__main__": sys.exit(main())
