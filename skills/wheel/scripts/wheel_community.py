#!/usr/bin/env python3
"""wheel_community -- 社群軸：並行查 GitHub/HN/SO/Reddit，寫收據供 registry 開門。
ok/no-results 才是有回應；rate-limited/blocked/unreachable/skipped 都不能寫成
「社群沒人提」。查詢送出前去掉家目錄、登入名、email、長 hex。標準庫單檔。
"""
import concurrent.futures, contextlib, datetime, getpass, gzip, json, os, re, shutil, subprocess as sp, sys
import urllib.error, urllib.parse, urllib.request
DEFAULT_LEDGER = os.path.join(os.path.expanduser("~"), ".wheel", "ledger.jsonl")
TIMEOUT, UA, ANSWERED, MAX_QUERIES = 8, "wheel-community/1 (prior-art search)", ("ok", "no-results"), 4
USAGE = """wheel_community -- 社群軸一次查完並留收據（skills/wheel/SKILL.md §3）
  wheel_community.py [--repo owner/name] [--limit N] "<錯誤原文或問題>" ["<通用說法>" "<英文說法>" ...]
    最多 %d 組說法；每組各查 GitHub issues／PRs／Discussions、Hacker News、Stack Overflow、Reddit
    --repo   只查這個 repo 的 issues／PRs（已確認元件歸屬的上游）
    --limit  每個來源最多列幾筆（預設 5）
  每個來源印結果與狀態：ok／no-results＝有回應；rate-limited／blocked／unreachable／skipped＝沒回應，不能當成「社群沒人提」
  Reddit 官方匿名搜尋沒回應時自動改查 pullpush 公開存檔，標題與收據會標示 via pullpush；存檔可能延遲
收據寫入: %s（環境變數 WHEEL_LEDGER 可改）
"""

def ledger_path(): return os.environ.get("WHEEL_LEDGER") or DEFAULT_LEDGER
def emit(stream, text, code): return (stream.write(text), code)[1]
def scrub(text):
    home = os.path.expanduser("~")
    for needle in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        if needle and len(needle) > 3: text = text.replace(needle, "~")
    try: user = getpass.getuser()
    except Exception: user = ""
    if len(user) > 3: text = re.sub(re.escape(user), "user", text, flags=re.I)
    return re.sub(r"\b(?:0x)?[0-9a-fA-F]{32,}\b","<hex>",re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+","<email>",text)).strip()

def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp: raw, headers = resp.read(), resp.headers
    if headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b": raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8", "replace"))

def outcome_of(exc):
    return{429:"rate-limited",403:"blocked"}.get(exc.code,"error-http-%d"%exc.code)if isinstance(exc,urllib.error.HTTPError) \
           else "unreachable" if isinstance(exc,(urllib.error.URLError,TimeoutError,OSError)) else "error"

def item(title, url, votes=None, comments=None, date="", state=""):
    return {"title": " ".join((title or "").split())[:110], "url": url or "", "votes": votes,
            "comments": comments, "date": (date or "")[:10], "state": state or ""}

_GH = None
def gh_ready():
    global _GH
    if _GH is None:
        try: _GH=bool(shutil.which("gh") and sp.run(["gh","auth","status"],capture_output=1,timeout=TIMEOUT).returncode==0)
        except (OSError, sp.SubprocessError): _GH = False
    return _GH

def gh_json(args):
    p = sp.run(["gh"]+args,capture_output=1,timeout=TIMEOUT*2,text=True,encoding="utf-8",errors="replace")
    if p.returncode != 0: raise RuntimeError("rate-limited" if "rate limit" in p.stderr.lower() else "error-gh")
    return json.loads(p.stdout or "null")

def rows_items(rows, keys): return [item(*map(r.get, keys)) for r in rows or []]
def parse_gh_search(rows): return rows_items(rows,("title","url",None,"commentsCount","updatedAt","state"))
def parse_gh_api(data): return rows_items(data.get("items",[]),("title","html_url",None,"comments","updated_at","state"))
def parse_gh_discussions(data):
    nodes = (((data or {}).get("data") or {}).get("search") or {}).get("nodes") or []
    return [item(n.get("title"),n.get("url"),n.get("upvoteCount"),(n.get("comments") or {}).get("totalCount"),
                 n.get("updatedAt"),"answered" if n.get("isAnswered") else "") for n in nodes if n]

def parse_hn(data):
    return [item(h.get("title") or h.get("story_title"),"https://news.ycombinator.com/item?id=%s" % h.get("objectID"),
                 h.get("points"),h.get("num_comments"),h.get("created_at")) for h in data.get("hits", [])]

def epoch_day(ts): return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date().isoformat() if ts else ""
def parse_so(data):
    return [item(q.get("title"),q.get("link"),q.get("score"),q.get("answer_count"),epoch_day(q.get("creation_date")),
                 "answered" if q.get("is_answered") else "") for q in data.get("items", [])]

def reddit_post_item(d):
    return item(d.get("title"),"https://www.reddit.com%s" % d.get("permalink", ""),d.get("score"),
                d.get("num_comments"),epoch_day(d.get("created_utc")),"r/%s" % d.get("subreddit", ""))

def reddit_items(rows): return [reddit_post_item(x or {}) for x in rows or []]
def parse_reddit(data): return reddit_items([x.get("data") for x in (((data or {}).get("data") or {}).get("children", []))])
def parse_pullpush(data): return reddit_items((data or {}).get("data"))

class Via(list):
    def __init__(self, items=(), via=""): (super().__init__(items), setattr(self, "via", via))

def api(url, **params): return http_json(url + "?" + urllib.parse.urlencode(params, safe="/", quote_via=urllib.parse.quote))

def src_gh(kind, query, limit, repo):
    if gh_ready():
        args = ["search", kind, query, "--limit", str(limit), "--json", "title,url,state,commentsCount,updatedAt"]
        return parse_gh_search(gh_json(args + (["--repo", repo] if repo else [])))
    q = query + (" repo:%s" % repo if repo else "") + (" is:pr" if kind == "prs" else " is:issue")
    return parse_gh_api(api("https://api.github.com/search/issues", per_page=limit, q=q))

def src_discussions(query, limit, repo):
    if not gh_ready(): raise RuntimeError("skipped")
    gql = """query($q:String!,$n:Int!){search(query:$q,type:DISCUSSION,first:$n){nodes{\
... on Discussion{title url upvoteCount isAnswered updatedAt comments{totalCount}}}}}"""
    q = query + (" repo:%s" % repo if repo else "")
    args = ["api", "graphql", "-f", "query=" + gql, "-f", "q=" + q, "-F", "n=%d" % limit]
    return parse_gh_discussions(gh_json(args))

def src_hn(query, limit, repo):
    return parse_hn(api("https://hn.algolia.com/api/v1/search", tags="story", hitsPerPage=limit, query=query))

def src_so(query, limit, repo):
    return parse_so(api("https://api.stackexchange.com/2.3/search/advanced",
                        site="stackoverflow", sort="votes", order="desc", pagesize=limit, q=query))

def src_reddit(query, limit, repo):
    try: return parse_reddit(api("https://www.reddit.com/search.json", sort="relevance", limit=limit, q=query))
    except Exception as official_error:
        try:
            return Via(parse_pullpush(api("https://api.pullpush.io/reddit/search/submission/",size=limit,q=query)),"pullpush")
        except Exception: raise official_error

SOURCES = (("gh_issues", lambda q, n, r: src_gh("issues", q, n, r)), ("gh_prs", lambda q, n, r: src_gh("prs", q, n, r)),
           ("gh_discussions", src_discussions), ("hn", src_hn), ("stackoverflow", src_so), ("reddit", src_reddit))

def one(fn, query, limit, repo):
    try: return "ok", fn(query, limit, repo)
    except RuntimeError as e: return str(e), []
    except Exception as e: return outcome_of(e), []

def merge(results):
    byurl = {}
    [byurl.setdefault(it["url"], it) for _, got in results for it in got if it["url"]]
    items, outcomes = list(byurl.values()), [o for o, _ in results]
    return (("ok" if items else "no-results") if "ok" in outcomes else outcomes[0] if outcomes else "error"), items

def summarize(results, limit):
    outcome, items = merge(results)
    vias = sorted({getattr(got, "via", "") for _, got in results if getattr(got, "via", "")})
    return {"outcome": outcome, "items": items[:limit], **({"via": "+".join(vias)} if vias else {})}

def search(queries, limit=5, repo=None, sources=SOURCES):
    gh_ready()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {name: [pool.submit(one, fn, q, limit, repo) for q in queries] for name, fn in sources}
        return {name: summarize([f.result() for f in jobs[name]], limit) for name, _ in sources}

def write_receipt(queries, report, repo=None):
    os.makedirs(os.path.dirname((path := ledger_path())) or ".", exist_ok=True)
    sources = {n: {"outcome": r["outcome"], "n": len(r["items"]), **({"via": r["via"]} if r.get("via") else {})}
               for n, r in report.items()}
    entry=dict(kind="search",ts=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),queries=queries,
                 repo=repo, sources=sources, urls=[it["url"] for r in report.values() for it in r["items"][:2]])
    with open(path, "a", encoding="utf-8", newline="") as fh: fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry

def receipt_line(sources):
    return "｜".join("%s %s%s%s" % (n, s["outcome"], (" %d" % s["n"]) if s["n"] else "",
                                   " via " + s["via"] if s.get("via") else "") for n, s in sources.items())

def render(queries, report):
    out = ["查詢：" + " ｜ ".join(queries)]
    for name, r in report.items():
        via = "（經 %s 存檔，可能延遲）" % r["via"] if r.get("via") else ""
        out.append("## %s — %s%s%s" % (name, r["outcome"], " %d" % len(r["items"]) if r["items"] else "", via))
        for it in r["items"]:
            meta = [m for m in (it["state"], "▲%s" % it["votes"] if it["votes"] is not None else "",
                                "💬%s" % it["comments"] if it["comments"] is not None else "", it["date"]) if m]
            out.append("- %s（%s）%s" % (it["title"], " ".join(meta), it["url"]))
    return "\n".join(out)

def main(argv):
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError): stream.reconfigure(encoding="utf-8")
    args, repo, limit, queries = list(argv[1:]), None, 5, []
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"): return emit(sys.stdout, USAGE % (MAX_QUERIES, ledger_path()), 0)
        if a == "--repo" and args: repo = args.pop(0)
        elif a == "--limit" and args and args[0].isdigit(): limit = max(1, min(20, int(args.pop(0))))
        elif a.startswith("--"): return emit(sys.stderr, "wheel_community: 不認得的選項 %s\n" % a, 2)
        else: queries.append(a)
    queries = [q for q in (scrub(q) for q in queries) if q][:MAX_QUERIES]
    if not queries: return emit(sys.stderr, USAGE % (MAX_QUERIES, ledger_path()), 2)
    report = search(queries, limit, repo)
    entry = (print(render(queries, report)), write_receipt(queries, report, repo))[1]
    answered = [n for n, s in entry["sources"].items() if s["outcome"] in ANSWERED]
    print("\n收據：%s\n有回應的來源 %d 個（%s）。沒回應的來源不算「社群沒人提」，卡片「降級：」照寫。"
          % (receipt_line(entry["sources"]), len(answered), "、".join(answered) or "無"))
    return 0

if __name__ == "__main__": sys.exit(main(sys.argv))
