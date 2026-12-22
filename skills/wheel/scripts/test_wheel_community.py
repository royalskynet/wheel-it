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
    return {"title":"A post q jsonrepair quotes","permalink":"/r/x/1","score":7,"num_comments":3,"subreddit":"x","created_utc":1767312000}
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
    def fake_source(fn, queries, limit, repo, allow_relax=True, **kw):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(.03)
        with lock: active[0] -= 1
        return [("ok", [], q) for q in queries], 0, 0
    sources = tuple((str(i), lambda q, n, r: []) for i in range(6))
    with patch("_source_search", fake_source): search_without_gh(["a", "b"], 3, None, sources=sources)
    check(peak[0] > 1, "blindspot-a parallel sources overlap (peak=%d)" % peak[0])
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
LONG_Q = "AI code review agent keeps finding new issues every round never converges"
def test_relax_shortens_long_english_and_skips_short_or_cjk():
    r = c_relax = wc.relax(LONG_Q)
    check(1 <= len(r) <= 2 and LONG_Q not in r, "relax gives at most two shorter phrasings, never the original")
    check(len(r[0].split()) <= 5 and len(r[-1].split()) <= 3, "relax steps down to about 5 then about 3 words: %r" % r)
    check(all("the" not in q.split() and "keeps" not in q.split() for q in r), "relax drops stopwords")
    check("AI" in r[0].split(), "relax keeps an identifiable term (AI) ahead of filler")
    check(wc.relax("sqlite lock") == [] and wc.relax("a b c") == [], "relax leaves queries of three words or fewer alone")
    cjk = "為什麼我的程式每次重新啟動之後都會自動斷線而且沒有任何錯誤訊息"
    check(wc.relax(cjk) == [], "relax does not guess how to cut an unspaced CJK sentence")
    code = wc.relax("ENOENT cannot find module node_modules sqlite3 after npm install")
    check(code and "ENOENT" in code[-1].split() and "sqlite3" in code[-1].split(), "relax keeps error codes and identifiers: %r" % code)
def test_one_retries_shortened_phrasings_then_stops():
    # 舊 one() 已移除；改測現行 _source_search/search 的同一批行為（縮短重查、遇錯保留、CJK/長句）
    run = lambda q, fn: search_without_gh([q], sources=(("x", fn),))["x"]
    seen = []
    def hit3(q, n, r):
        seen.append(q)
        return [wc.item("AI code review loop", "https://x/1")] if len(q.split()) <= 3 else []
    rep = run(LONG_Q, hit3)
    check(rep["outcome"] == "ok" and rep["items"] and rep.get("used") not in (LONG_Q, "", None)
          and len(rep["used"].split()) <= 3, "search retries shortened phrasings and reports the one used: %r" % rep.get("used"))
    check(seen == [LONG_Q, wc.relax(LONG_Q)[0], wc.relax(LONG_Q)[-1]], "search tries original then relaxed phrasings in order")
    seen2 = []
    def first_relaxed(q, n, r):
        seen2.append(q)
        return [wc.item("AI code review loop", "https://x/1")] if q == wc.relax(LONG_Q)[0] else []
    rep2 = run(LONG_Q, first_relaxed)
    check(rep2["outcome"] == "ok" and len(seen2) == 2 and rep2.get("used") == wc.relax(LONG_Q)[0], "search stops at the first phrasing that answers")
    calls = []
    def boom3(q, n, r):
        calls.append(q)
        if q == LONG_Q: return []
        raise urllib.error.HTTPError("u", 429, "slow down", None, None)
    check(run(LONG_Q, boom3)["outcome"] == "rate-limited", "a retry that throws reports that outcome, never no-results")
    def flaky(q, n, r):
        if len(q.split()) > 6: return []
        raise RuntimeError("rate-limited")
    check(run(LONG_Q, flaky)["outcome"] == "rate-limited", "a retry raising RuntimeError keeps its name")
    check(run("sqlite lock", lambda q, n, r: [])["outcome"] == "no-results", "short query with nothing is no-results")
    cjk = "為什麼我的程式每次重新啟動之後都會自動斷線而且沒有任何錯誤訊息"
    ccalls = []
    check(run(cjk, lambda q, n, r: ccalls.append(q) or [])["outcome"] == "too-long" and ccalls == [cjk],
          "unrelaxable CJK sentence is sent once and ends as too-long, never no-results")
    rcalls = []
    check(run(LONG_Q, lambda q, n, r: rcalls.append(q) or [])["outcome"] == "too-long" and len(rcalls) == 3,
          "long English query that stays empty after both shortened phrasings is too-long")
def test_too_long_outcome_and_merge_rules():
    check(wc.is_too_long(LONG_Q) and not wc.is_too_long("sqlite lock"), "is_too_long: more than six words")
    cjk = "為什麼我的程式每次重新啟動之後都會自動斷線而且沒有任何錯誤訊息"
    check(wc.is_too_long(cjk) and not wc.is_too_long("為什麼斷線"), "is_too_long: CJK longer than twelve non-space characters")
    empty = lambda q, n, r: []
    run = lambda q, fn: search_without_gh([q], sources=(("x", fn),))["x"]
    r = run(cjk, empty); check(r["outcome"] == "too-long" and "改用 3–6 個關鍵詞重跑" in wc.render([cjk], {"x": r}), "too-long prints the rerun hint")
    check(run("sqlite lock", empty)["outcome"] != "too-long", "short query with no answer is not too-long")
    check("too-long" not in wc.ANSWERED, "too-long is not counted as an answered source")
    hit = lambda q, n, r: [wc.item("AI code review loop", "https://x/1")] if len(q.split()) <= 3 else []
    r = run(LONG_Q, hit)
    check(r["outcome"] == "ok" and r.get("used") in wc.relax(LONG_Q) and ("縮短為「%s」" % r["used"]) in wc.render([LONG_Q], {"x": r}),
          "render shows which shortened phrasing answered")
    check(wc.merge([("too-long", []), ("no-results", [])])[0] == "no-results", "merge: a real no-results beats too-long")
    check(wc.merge([("too-long", []), ("too-long", [])])[0] == "too-long", "merge: all too-long stays too-long")
    check(wc.merge([("too-long", []), ("ok", [wc.item("t", "https://x/1")])])[0] == "ok", "merge: any hit is ok")
    check(wc.merge([("too-long", []), ("rate-limited", [])])[0] == "too-long", "merge: too-long beats a silent failure (first outcome)")
    with tempfile.TemporaryDirectory() as tmp:
        led = os.path.join(tmp, "l.jsonl"); old = os.environ.get("WHEEL_LEDGER"); os.environ["WHEEL_LEDGER"] = led
        try: entry = wc.write_receipt([LONG_Q], {"x": {"outcome": "ok", "items": [], "used": wc.relax(LONG_Q)[0]}, "y": {"outcome": "ok", "items": []}})
        finally:
            if old is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old
        check(entry["sources"]["x"].get("used") == wc.relax(LONG_Q)[0] and entry["relaxed"] == [wc.relax(LONG_Q)[0]] and "used" not in entry["sources"]["y"],
              "receipt records the shortened phrasing actually used")
        check("縮「%s」" % wc.relax(LONG_Q)[0] in wc.receipt_line(entry["sources"]), "receipt line shows the shortened phrasing")
def test_src_so_asks_for_relevance():
    urls = []
    old_http = wc.http_json
    wc.http_json = lambda url: urls.append(url) or {"items": []}
    try: wc.src_so("sqlite lock", 5, None)
    finally: wc.http_json = old_http
    check(len(urls) == 1 and "sort=relevance" in urls[0] and "sort=votes" not in urls[0], "src_so sorts by relevance, not votes: %r" % urls)
def test_receipt_records_dropped_unfiltered_all_urls():
    with tempfile.TemporaryDirectory() as tmp:
        led = os.path.join(tmp, "l.jsonl"); old = os.environ.get("WHEEL_LEDGER"); os.environ["WHEEL_LEDGER"] = led
        try:
            items = [wc.item("item %d" % i, "https://x/%d" % i) for i in range(4)]
            report = {"a": {"outcome": "ok", "items": items}, "b": {"outcome": "no-results", "items": [], "dropped": 3, "unfiltered": True}}
            e = wc.write_receipt(["q"], report)
        finally:
            if old is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old
        check(len(e["urls"]) == 4 and sorted(e["urls"]) == ["https://x/%d" % i for i in range(4)], "receipt urls keeps all 4 result urls (deduped)")
        check(e["sources"]["b"].get("dropped") == 3 and e["sources"]["b"].get("unfiltered") is True, "receipt sources records dropped and unfiltered")
def test_hn_relaxed_result_flag_and_warning():
    # 1) src_hn 原句有結果：不標 relaxed；原句空才用 allOptional：標 relaxed
    calls = []
    def normal_http(url):
        calls.append(url)
        return {"hits": [{"title": "normal AI review result", "objectID": "1"}]}
    old = wc.http_json
    wc.http_json = normal_http
    try: normal = wc.src_hn("AI review", 5, None)
    finally: wc.http_json = old
    check(len(calls) == 1 and not getattr(normal, "relaxed", False) and len(normal) == 1,
          "HN original query result is not marked relaxed")
    calls = []
    def fallback_http(url):
        calls.append(url)
        if len(calls) == 1: return {"hits": []}
        return {"hits": [{"title": "relaxed AI review result", "objectID": "2"}]}
    wc.http_json = fallback_http
    try: fallback = wc.src_hn("AI review", 5, None)
    finally: wc.http_json = old
    check(len(calls) == 2 and "allOptional" in calls[1] and getattr(fallback, "relaxed", False) and len(fallback) == 1,
          "HN allOptional fallback result is marked relaxed: calls=%r" % (calls,))
    # 2) search 結果：HN 放寬才標 relaxed，輸出與收據都有；原句結果不標
    def run_hn(fake):
        with patch("http_json", fake):
            return search_without_gh(["AI review"], 5, None, sources=(("hn", wc.src_hn),))["hn"]
    r_norm = run_hn(normal_http)
    check(r_norm["outcome"] == "ok" and not r_norm.get("relaxed") and "放寬查詢，未必對題，先讀內容再引用" not in wc.render(["AI review"], {"hn": r_norm}),
          "normal HN result has no relaxed flag or warning")
    calls.clear()
    r_rel = run_hn(fallback_http)
    check(r_rel["outcome"] == "ok" and r_rel.get("relaxed") is True and "放寬查詢，未必對題，先讀內容再引用" in wc.render(["AI review"], {"hn": r_rel}),
          "relaxed HN result has relaxed flag and renders the warning")
    with tempfile.TemporaryDirectory() as tmp:
        led = os.path.join(tmp, "l.jsonl"); old_led = os.environ.get("WHEEL_LEDGER"); os.environ["WHEEL_LEDGER"] = led
        try:
            e_rel = wc.write_receipt(["AI review"], {"hn": r_rel})
            e_norm = wc.write_receipt(["AI review"], {"hn": r_norm})
        finally:
            if old_led is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old_led
        check(e_rel["sources"]["hn"].get("relaxed") is True and "relaxed" not in e_norm["sources"]["hn"],
              "receipt sources records relaxed:true only when relaxed result was used: rel=%r norm=%r" % (e_rel["sources"], e_norm["sources"]))
    # 3) 其他來源走縮短重查（used != 原句）也算放寬結果
    rep = search_without_gh([LONG_Q], limit=5, repo=None, sources=(("x", lambda q, n, r: [wc.item("AI code review loop", "https://x/1")] if len(q.split()) <= 3 else []),))["x"]
    check(rep["outcome"] == "ok" and rep.get("relaxed") is True and "放寬查詢，未必對題，先讀內容再引用" in wc.render([LONG_Q], {"x": rep}),
          "shortened-query result also marked relaxed and warned")

def test_relax_two_three_five_and_full_title_match():
    dis = "why is there an ENOENT in sqlite3"
    cands = wc.relax(dis)
    check(any(c == "ENOENT sqlite3" for c in cands), "relax still tries two content words after stopword removal: %r" % cands)
    three = wc.relax("why is there an ENOENT in sqlite3 database")
    check(any(len(c.split()) == 3 for c in three), "relax tries three content words: %r" % three)
    five = wc.relax("why is there an ENOENT in sqlite3 now while opening db")
    check(any(len(c.split()) == 5 for c in five), "relax tries five content words: %r" % five)
    long_title = ("word " * 24) + "sqlite database is locked"
    it = wc.item(long_title, "https://x/long")
    kept, dropped = wc.relevance_filter([it], "sqlite database")
    check(len(kept) == 1 and dropped == 0, "relevance_filter matches keywords after 110 chars")
    check(len(it["title"]) > 110, "item keeps full title for matching")
    rendered = wc.render(["sqlite database"], {"x": {"outcome": "ok", "items": [it]}})
    check(long_title[:110] in rendered and long_title not in rendered, "render truncates title to 110 chars for display")

def test_relax_queue_round_robin_and_omitted():
    q1 = "AI code review agent keeps finding new issues every round never converges"
    q2 = "why is there an ENOENT in sqlite3 database while opening connection"
    q3 = "validate env vars before running shell script with many extra words here"
    assert len(wc.relax(q1)) >= 1 and len(wc.relax(q2)) >= 1 and len(wc.relax(q3)) >= 1
    calls = []
    def fn(q, n, r):
        calls.append(q)
        return []
    rep = search_without_gh([q1, q2], 5, None, sources=(("x", fn),))["x"]
    relaxed_sent = calls[2:]
    check(len(relaxed_sent) == 2 and set(relaxed_sent) == {wc.relax(q1)[0], wc.relax(q2)[0]},
          "two long phrasings share the two relaxed retries round-robin: %r" % relaxed_sent)
    # one group keeps old behavior: first and second shortened candidate
    calls.clear()
    rep1 = search_without_gh([q1], 5, None, sources=(("x", fn),))["x"]
    check(calls[1:] == wc.relax(q1)[:2] and not rep1.get("relax_omitted"),
          "single group still sends both relaxed candidates: %r" % calls[1:])
    # three groups: first two sent, third visibly omitted in report/receipt
    calls.clear()
    with tempfile.TemporaryDirectory() as tmpd:
        led = os.path.join(tmpd, "l.jsonl"); old = os.environ.get("WHEEL_LEDGER"); os.environ["WHEEL_LEDGER"] = led
        try:
            rep3 = search_without_gh([q1, q2, q3], 5, None, sources=(("x", fn),))["x"]
            entry = wc.write_receipt([q1, q2, q3], {"x": rep3})
        finally:
            if old is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old
        text = wc.render([q1, q2, q3], {"x": rep3})
        check(calls[3:] == [wc.relax(q1)[0], wc.relax(q2)[0]], "three groups only send first two relaxed candidates: %r" % calls[3:])
        check(rep3.get("relax_omitted") == [q3] and q3 in text and "未送出" in text,
              "third group marked unsent in report/render: %r / %r" % (rep3.get("relax_omitted"), text[:160]))
        check(entry["sources"]["x"].get("relax_omitted") == [q3], "third group marked unsent in receipt: %r" % (entry["sources"],))

def test_relax_omitted_reflects_actual_sent_and_reason():
    q1 = "AI code review agent keeps finding new issues every round never converges"
    q2 = "why is there an ENOENT in sqlite3 database while opening connection"
    q3 = "validate env vars before running shell script with many extra words here"
    def run_case(queries, mode):
        calls = []
        def fn(q, n, r):
            calls.append(q)
            if q in queries: return []
            if mode == "error": raise RuntimeError("rate-limited")
            orig = next((x for x in queries if q in wc.relax(x)), queries[0])
            if mode == "result": return [wc.item(orig, "https://x/1")]
            return []
        rep = search_without_gh(queries, 5, None, sources=(("x", fn),))["x"]
        return rep, calls
    rep, calls = run_case([q1, q2, q3], "result")
    check(rep.get("relax_omitted") == [q2, q3] and rep.get("relax_reason_code") == "result"
          and rep.get("relax_sent") == 1 and "提早停止" in wc.render([q1, q2, q3], {"x": rep}),
          "3 groups, first relaxed result: later groups omitted with early-stop reason/sent: %r %r" % (rep, calls))
    with tempfile.TemporaryDirectory() as tmpd:
        old = os.environ.get("WHEEL_LEDGER"); os.environ["WHEEL_LEDGER"] = os.path.join(tmpd, "l.jsonl")
        try: e = wc.write_receipt([q1, q2, q3], {"x": rep})
        finally:
            if old is None: os.environ.pop("WHEEL_LEDGER", None)
            else: os.environ["WHEEL_LEDGER"] = old
        src = e["sources"]["x"]
        check(src.get("relax_omitted") == [q2, q3] and src.get("relax_reason_code") == "result" and src.get("relax_sent") == 1,
              "receipt records early-stop reason and actual sent count: %r" % (src,))
    rep, calls = run_case([q1, q2], "result")
    check(rep.get("relax_omitted") == [q2] and rep.get("relax_reason_code") == "result" and rep.get("relax_sent") == 1,
          "2 groups, first result: second omitted with early-stop reason: %r" % (rep,))
    rep, calls = run_case([q1, q2, q3], "empty")
    check(rep.get("relax_omitted") == [q3] and rep.get("relax_reason_code") == "limit" and rep.get("relax_sent") == 2
          and "達到次數上限" in wc.render([q1, q2, q3], {"x": rep}),
          "3 groups empty: only third omitted with limit reason and sent=2: %r" % (rep,))
    rep, calls = run_case([q1, q2, q3], "error")
    check(rep.get("relax_omitted") == [q2, q3] and rep.get("relax_reason_code") == "error" and rep.get("relax_sent") == 1
          and "出錯而停止" in wc.render([q1, q2, q3], {"x": rep}),
          "first relaxed query errors: later groups omitted with error reason: %r %r" % (rep, calls))
    rep, calls = run_case([q1], "empty")
    check(not rep.get("relax_omitted") and rep.get("relax_sent") == 2, "1 group: nothing omitted, sent 2: %r" % (rep,))

def main():
    for fn in (test_relax_shortens_long_english_and_skips_short_or_cjk, test_one_retries_shortened_phrasings_then_stops,
               test_too_long_outcome_and_merge_rules, test_src_so_asks_for_relevance,
               test_outcomes_keep_failure_apart_from_silence, test_merge_dedupes_and_survives_a_partial_failure,
               test_scrub_strips_what_identifies_the_machine, test_parsers_read_each_api_shape,
               test_reddit_falls_back_to_pullpush_and_marks_it, test_reddit_archive_failure_keeps_the_official_outcome,
               test_reddit_success_does_not_touch_the_archive, test_receipt_opens_the_registry_gate,
               test_parallel_queries_overlap, test_results_print_before_receipt_write,
               test_gh_ready_caches_false, test_malformed_reddit_payload_falls_back_to_archive,
               test_receipt_records_dropped_unfiltered_all_urls, test_hn_relaxed_result_flag_and_warning,
               test_relax_two_three_five_and_full_title_match, test_relax_queue_round_robin_and_omitted,
               test_relax_omitted_reflects_actual_sent_and_reason):
        try: fn()
        except Exception as e: FAILS.append("%s raised %r" % (fn.__name__, e))
    for f in FAILS: print("FAIL ", f)
    if FAILS:
        print("\n%d of %d checks failed" % (len(FAILS), len(CHECKS)))
        return 1
    print("PASS  %d checks: outcomes, merge, scrub, seven parsers, pullpush fallback, receipt -> registry gate" % len(CHECKS))
    return 0
if __name__ == "__main__": sys.exit(main())
