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
    -v       把實際送出的說法（含自動縮短的版本）也印出來（沒加時，縮短過的版本只在那一列的標題與收據裡看得到）
  每個來源印結果與狀態：ok／no-results／too-long＝有回應；rate-limited／blocked／unreachable／skipped＝沒回應，不能當成「社群沒人提」
  too-long＝查詢太長（>6 詞，或含中日韓字的查詢去掉空白後 >12 字）且無法再縮短仍沒有結果；不是「沒人提」，改用 3–6 個關鍵詞重跑
  長句（英文 >3 詞）原句沒結果時，自動改用去停用詞後的約 5 詞、再約 3 詞的說法重查（不連網、不依賴斷詞）；
  仍沒有結果時，無空格的中文長句回 no-results（不能可靠斷詞）
  Reddit 官方匿名搜尋沒回應時自動改查 pullpush 公開存檔，標題與收據會標示 via pullpush；存檔可能延遲
收據寫入: %s（環境變數 WHEEL_LEDGER 可改）
"""
STOPWORDS = set("""a an the and or but if then than so of to in on at by for from with without within into onto about as is are was were be been being am do does did doing have has had having i me my we our you your he she it its they them their this that these those there here what which who whom whose when where why how all any both each few more most other some such no nor not only own same too very can will just should now s t don doesn didn won wouldn isn aren wasn weren ll ve re d m o e g ie eg vs etc""".split())
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")
IDENT_RE = re.compile(r"[A-Za-z0-9_]*[_.\-/\\:][A-Za-z0-9_.\-/\\:]*|[A-Za-z]*[0-9][A-Za-z0-9]*|[A-Za-z]+[A-Z][A-Za-z]*|[A-Z]{2,}[A-Za-z0-9]*")
TOO_LONG_HINT = "改用 3–6 個關鍵詞重跑"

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
    return {"title": " ".join((title or "").split()), "url": url or "", "votes": votes,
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
    def __init__(self, items=(), via="", relaxed=False):
        super().__init__(items); setattr(self, "via", via)
        if relaxed: setattr(self, "relaxed", True)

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
    rows = parse_hn(api("https://hn.algolia.com/api/v1/search", tags="story", hitsPerPage=limit, query=query))
    if rows: return rows
    # HN Algolia 實測：removeWordsIfNoResults=allOptional 有作用（預設全詞 AND 常 0 筆）→ 取代 HN 的縮短重查
    rows = parse_hn(api("https://hn.algolia.com/api/v1/search", tags="story", hitsPerPage=limit, query=query, removeWordsIfNoResults="allOptional"))
    return Via(rows, relaxed=True) if rows else rows

def src_so(query, limit, repo):
    return parse_so(api("https://api.stackexchange.com/2.3/search/advanced",
                        site="stackoverflow", sort="relevance", order="desc", pagesize=limit, q=query))

def src_reddit(query, limit, repo):
    try: return parse_reddit(api("https://www.reddit.com/search.json", sort="relevance", limit=limit, q=query))
    except Exception as official_error:
        try:
            return Via(parse_pullpush(api("https://api.pullpush.io/reddit/search/submission/",size=limit,q=query)),"pullpush")
        except Exception: raise official_error

SOURCES = (("gh_issues", lambda q, n, r: src_gh("issues", q, n, r)), ("gh_prs", lambda q, n, r: src_gh("prs", q, n, r)),
           ("gh_discussions", src_discussions), ("hn", src_hn), ("stackoverflow", src_so), ("reddit", src_reddit))

def is_too_long(query):
    """無法再縮短的長查詢：>6 詞，或含中日韓字且去空白後 >12 字。"""
    q = " ".join((query or "").split())
    if len(q.split()) > 6: return True
    return bool(CJK_RE.search(q)) and len(re.sub(r"\s+", "", q)) > 12

def relax(query):
    """逐步縮短的說法（不含原句，最多 2 個）：英文去停用詞，先約 5 詞再約 3 詞；原句 <=3 詞、
    或沒有空格的中文長句，回空 list。有辨識度的詞（識別字、錯誤碼、專有名詞）優先保留。"""
    q = " ".join((query or "").split())
    words = q.split()
    if len(words) <= 3: return []
    if len(words) == 1: return []                       # 沒空格的句子（含中文長句）：不猜斷詞
    kept = [i for i, w in enumerate(words) if w.lower().strip(".,;:!?()[]{}'\"") not in STOPWORDS]
    if not kept: kept = list(range(len(words)))
    def rank(i, minlen=3):
        w = words[i]
        a, b = re.sub(r"^[^\w]+|[^\w]+$", "", w), re.sub(r"[^A-Za-z0-9]", "", w)
        ident = bool(IDENT_RE.fullmatch(a or "x")) or (len(b) > 1 and b.isalnum() and not b.isalpha())
        return (0 if ident else 1, -min(len(b), 12), i)
    order = sorted(kept, key=rank)
    def pick(n):
        chosen = sorted(order[:n]); return " ".join(words[i] for i in chosen)
    out, seen = [], {q}
    for n in (5, 3):
        cand = pick(n)
        if cand and cand not in seen: out.append(cand); seen.add(cand)
    return out[:2]

RELAX_RETRY_LIMIT = 2
RELAX_REASON_TEXT = {"limit": "達到次數上限", "result": "前面已有結果而提早停止", "error": "出錯而停止"}

def relax_plan(queries):
    per = [(q, relax(q)) for q in queries]
    rounds = max((len(rel) for _, rel in per), default=0)
    pairs = []
    for r in range(rounds):
        for q, rel in per:
            if r < len(rel):
                c = rel[r]
                if c and c not in queries and all(c != x for x, _ in pairs):
                    pairs.append((c, q))
    return pairs

def relax_queue(queries, cap=RELAX_RETRY_LIMIT):
    pairs = relax_plan(queries)
    sent = pairs[:cap]
    sent_orig = {orig for _, orig in sent}
    omitted = [q for q in queries if relax(q) and q not in sent_orig]
    return sent, omitted

def _outcome_exc(e):
    try: return outcome_of(e)
    except Exception: return "error"

WORD_RE = re.compile(r"[a-z0-9]+")

def _norm_word(w):
    w = w.lower()
    if len(w) > 4 and w.endswith("ies"): return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"): return w[:-1]
    return w

def _terms(text):
    return {_norm_word(w) for w in WORD_RE.findall((text or "").lower()) if _norm_word(w) not in STOPWORDS}

def relevance_filter(items, query):
    """標題與原句（去停用詞）至少共用 min(2, 原句有效詞數) 個不同有效詞才留；依交集數穩定排序。
    含 CJK 的查詢無法可靠斷詞→不過濾。回 (kept, dropped)。"""
    items = list(items or [])
    if not query or CJK_RE.search(query): return items, 0
    terms = _terms(query)
    if not terms: return items, 0
    need = min(2, len(terms))
    scored, dropped = [], 0
    for it in items:
        n = len(terms & _terms(it.get("title") or ""))
        if n >= need: scored.append((n, it))
        else: dropped += 1
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored], dropped

def _source_search(fn, queries, limit, repo, allow_relax=True, meta=None):
    """原句＋縮短（＋HN 放寬）結果一律用『使用者原句』過濾；全部不對題→空/no-results。
    每來源最多 2 次縮短重查，只在所有說法都空（無錯誤）時。"""
    traces, errors, all_empty, dropped, raw_items = [], [], True, 0, 0
    for q in queries:
        try: raw = fn(q, limit, repo) or []
        except Exception as e:
            oc = str(e) if isinstance(e, RuntimeError) else _outcome_exc(e)
            traces.append((oc, [], q)); errors.append(oc); all_empty = False; continue
        raw_items += len(raw)
        kept, dr = relevance_filter(raw, q); dropped += dr
        via, rel = getattr(raw, "via", ""), getattr(raw, "relaxed", False)
        if via or rel: kept = Via(kept, via, rel)
        if kept:
            traces.append(("ok", kept, q)); all_empty = False
        else:
            traces.append(("ok", kept, q))
    if errors or not all_empty or not queries: return traces, dropped, raw_items
    if allow_relax:
        plan = relax_plan(queries)
        pairs = plan[:RELAX_RETRY_LIMIT]
        sent, stop_reason = [], None
        for c, orig in pairs:
            sent.append((c, orig))
            try: raw = fn(c, limit, repo) or []
            except Exception as e:
                oc = str(e) if isinstance(e, RuntimeError) else _outcome_exc(e)
                traces = [(oc, [], c)]; stop_reason = "error"; break
            raw_items += len(raw)
            kept, dr = relevance_filter(raw, orig); dropped += dr
            if kept:
                if getattr(raw, "via", ""): kept = Via(kept, raw.via)
                traces = [("ok", kept, c)]; stop_reason = "result"; break
        if meta is not None:
            sent_orig = {orig for _, orig in sent}
            omitted = [q for q in queries if relax(q) and q not in sent_orig]
            meta["relax_sent"] = len(sent)
            if omitted:
                reason = stop_reason if stop_reason in ("result", "error") else "limit"
                meta["relax_omitted"] = omitted
                meta["relax_reason_code"] = reason
                meta["relax_reason"] = RELAX_REASON_TEXT[reason]
            elif stop_reason:
                meta["relax_reason_code"] = stop_reason
                meta["relax_reason"] = RELAX_REASON_TEXT[stop_reason]
    return traces, dropped, raw_items

def _merge(results):
    """→ (outcome, items, used)。results 每筆是 (outcome, items) 或 one() 回的 (outcome, items, used)。
    任何一組有結果＝ok；否則只要有一組是真 no-results 就是 no-results；
    too-long（縮到底仍空的長查詢）排最末，其餘照舊取第一個 outcome。"""
    rs = [tuple(r) if len(r) == 3 else (r[0], r[1], "") for r in results]
    got_of = lambda r: r[1]                                  # noqa: E731
    byurl = {}
    [byurl.setdefault(it["url"], it) for r in rs for it in got_of(r) if it["url"]]
    items, outcomes = list(byurl.values()), [r[0] for r in rs]
    used = lambda pred: next((r[2] for r in rs if pred(r)), "")  # noqa: E731
    if items: return "ok", items, used(lambda r: bool(got_of(r)))
    if any(o == "no-results" for o in outcomes): return "no-results", items, used(lambda r: r[0] == "no-results")
    if outcomes and all(o == "too-long" for o in outcomes): return "too-long", items, used(lambda r: r[0] == "too-long")
    if "ok" in outcomes: return "no-results", items, used(lambda r: r[0] == "ok")   # 一組回 ok 卻沒有項目：照舊是有回應、沒結果
    return (outcomes[0] if outcomes else "error"), items, (rs[0][2] if rs else "")

def merge(results):
    outcome, items, _ = _merge(results)
    return outcome, items

def summarize(results, limit, dropped=0, unfiltered=False):
    outcome, items, used = _merge(results)
    vias = sorted({getattr(r[1], "via", "") or getattr(r[2] if len(r) > 2 else "", "via", "") for r in results
                   if getattr(r[1], "via", "") or getattr(r[2] if len(r) > 2 else "", "via", "")})
    relaxed = any(getattr(r[1], "relaxed", False) or getattr(r[2] if len(r) > 2 else "", "relaxed", False) for r in results)
    out = {"outcome": outcome, "items": items[:limit], **({"via": "+".join(vias)} if vias else {}), **({"used": used} if used else {})}
    if dropped: out["dropped"] = dropped
    if unfiltered: out["unfiltered"] = True
    if relaxed: out["relaxed"] = True
    return out

def search(queries, limit=5, repo=None, sources=SOURCES):
    gh_ready()
    unfiltered = any(CJK_RE.search(q or "") for q in queries)
    def run_source(name, fn):
        meta = {}
        traces, dropped, raw_items = _source_search(fn, queries, limit, repo, allow_relax=(name != "hn"), meta=meta)
        rep = summarize(traces, limit, dropped=dropped, unfiltered=unfiltered)
        if rep.get("used") and rep["used"] not in queries: rep["relaxed"] = True
        if meta.get("relax_omitted"): rep["relax_omitted"] = list(meta["relax_omitted"])
        if "relax_sent" in meta: rep["relax_sent"] = meta["relax_sent"]
        if meta.get("relax_reason"): rep["relax_reason"] = meta["relax_reason"]
        if meta.get("relax_reason_code"): rep["relax_reason_code"] = meta["relax_reason_code"]
        # 過濾後全空（有拿到結果但都不對題）→ no-results；純空才可能是 too-long
        if rep["outcome"] == "no-results" and dropped == 0 and raw_items == 0 and queries and all(is_too_long(q) for q in queries):
            rep["outcome"] = "too-long"
        return rep
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {name: pool.submit(run_source, name, fn) for name, fn in sources}
        return {name: jobs[name].result() for name, _ in sources}

def write_receipt(queries, report, repo=None):
    os.makedirs(os.path.dirname((path := ledger_path())) or ".", exist_ok=True)
    sources = {n: {"outcome": r["outcome"], "n": len(r["items"]), **({"via": r["via"]} if r.get("via") else {}),
                   **({"used": r["used"]} if r.get("used") and r["used"] not in queries else {}),
                   **({"dropped": r["dropped"]} if r.get("dropped") else {}),
                   **({"unfiltered": True} if r.get("unfiltered") else {}),
                   **({"relaxed": True} if r.get("relaxed") else {}),
                   **({"relax_omitted": list(r["relax_omitted"])} if r.get("relax_omitted") else {}),
                   **({"relax_sent": r["relax_sent"]} if "relax_sent" in r else {}),
                   **({"relax_reason": r["relax_reason"]} if r.get("relax_reason") else {}),
                   **({"relax_reason_code": r["relax_reason_code"]} if r.get("relax_reason_code") else {})}
               for n, r in report.items()}
    entry=dict(kind="search",ts=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),queries=queries,
                 repo=repo, sources=sources,
                 relaxed=sorted({r["used"] for r in report.values() if r.get("used") and r["used"] not in queries}),
                 urls=list(dict.fromkeys(it["url"] for r in report.values() for it in (r.get("items") or []) if it.get("url"))))
    with open(path, "a", encoding="utf-8", newline="") as fh: fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry

def receipt_line(sources):
    rows = []
    for n, s in sources.items():
        line = "%s %s%s%s%s%s%s%s" % (n, s["outcome"], (" %d" % s["n"]) if s["n"] else "",
                                      " via " + s["via"] if s.get("via") else "",
                                      ' 縮「%s」' % s["used"] if s.get("used") else "",
                                      (" 丟%d" % s["dropped"]) if s.get("dropped") else "",
                                      " unfiltered" if s.get("unfiltered") else "",
                                      (" 未送出「%s」" % "、".join(s["relax_omitted"])) if s.get("relax_omitted") else "")
        if s.get("relax_omitted") or s.get("relax_reason"):
            bits = []
            if s.get("relax_reason"): bits.append(s["relax_reason"])
            if "relax_sent" in s: bits.append("送出 %d 次" % s["relax_sent"])
            if bits: line += "（%s）" % "，".join(bits)
        rows.append(line)
    return "｜".join(rows)

def render(queries, report):
    out = ["查詢：" + " ｜ ".join(queries)]
    for name, r in report.items():
        via = "（經 %s 存檔，可能延遲）" % r["via"] if r.get("via") else ""
        used = r.get("used")
        short = "（縮短為「%s」）" % used if used and used not in queries else ""
        unf = "（未過濾：含中日韓字）" if r.get("unfiltered") else ""
        rel = "（放寬查詢，未必對題，先讀內容再引用）" if r.get("relaxed") else ""
        out.append("## %s — %s%s%s%s%s%s" % (name, r["outcome"], " %d" % len(r["items"]) if r["items"] else "", short, via, unf, rel))
        if r["outcome"] == "no-results" and r.get("dropped"):
            out.append("- 有 %d 筆但都不對題（已依相關性過濾）" % r["dropped"])
        if r["outcome"] == "too-long": out.append("- 查詢太長，縮短後仍沒有結果：%s（%s）" % (TOO_LONG_HINT, "縮短為「%s」" % short[4:-1] if used and used not in queries else "原句"))
        if r.get("relax_omitted"):
            code = r.get("relax_reason_code")
            if code == "limit": prefix = "縮短重查達到次數上限（%d 次）" % RELAX_RETRY_LIMIT
            elif code == "result": prefix = "縮短重查前面已有結果而提早停止"
            elif code == "error": prefix = "縮短查詢出錯而停止"
            else: prefix = "縮短重查停止"
            if "relax_sent" in r: prefix += "（實際送出 %d 次）" % r["relax_sent"]
            out.append("- %s，未送出：%s" % (prefix, "、".join(r["relax_omitted"])))
        for it in r["items"]:
            meta = [m for m in (it["state"], "▲%s" % it["votes"] if it["votes"] is not None else "",
                                "💬%s" % it["comments"] if it["comments"] is not None else "", it["date"]) if m]
            out.append("- %s（%s）%s" % (it["title"][:110], " ".join(meta), it["url"]))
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
