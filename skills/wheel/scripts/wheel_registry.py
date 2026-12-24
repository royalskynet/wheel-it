#!/usr/bin/env python3
"""wheel registry — 輪子卡登記簿 CLI。標準庫單檔，五個 TAB 欄位：
date、verdict、problem、choice、review_by；寫入時守語法，check 只回報不改寫。
"""
import collections, contextlib, datetime, io, ipaddress, json, os, pathlib, re, socket, sys
import http.client, urllib.error, urllib.parse, urllib.request
try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

VERDICTS, VERDICT_SEP, COLUMNS = ("不做", "換題", "設定", "採用", "改用", "借鏡", "自造"), "｜", 5
VD, DAY_CHOICES, DATE_RE = " / ".join(VERDICTS), ("30", "90", "180"), re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
DEFAULT_PATH, DEFAULT_FORCE_PATH = os.path.expanduser("~/.wheel/registry.tsv"), os.path.expanduser("~/.wheel/force.json")
DEFAULT_LEDGER_PATH, AUDIT_MODES = os.path.expanduser("~/.wheel/ledger.jsonl"), "searched degraded quick no-search".split()
RECEIPT_MAX_AGE_MIN,ANSWERED,MIN_ANSWERED,NO_SEARCH_VERDICTS,QUICK_FLAG=120,("ok","no-results"),2,("不做","換題"),"--quick"
FORCE_SOURCES, ON_FAIL2, FORCE_TTL_DAYS, FORCE_BANNED = ("manual", "auto"), ("force", "pause"), 1, "自造"
PAUSE_TEXT = """wheel pause：{fp} 在 wheel 發動後連續失敗兩次，先停手，三選一：
  1. 收尾：保留已成功的部分，未完成項寫成待辦回報
  2. 換路：重跑 /wheel，換一個裁決（不重試同一修法）
  3. 強制：/wheel f，之後只准用現成輪子膠水收尾，禁止自造"""
FORCE_TEXT = """wheel force mode ON（{source}：{reason}）：裁決只能是 不做／換題／設定／採用／改用／借鏡，\
禁止自造；只用社群現成輪子或做法膠水收尾。只管下一筆裁決，登記後自動解除；提早解除：/wheel off"""
RECEIPT_ERROR = """沒有 %d 分鐘內、還沒被別張卡用掉的社群收據（沒有證據網址時只認最新一張 search 收據，已用或過期即拒；有證據網址時可找 120 分鐘內未用且含全部網址的收據）。先跑 wheel_community.py \"<錯誤原文或問題>\" \"<通用說法>\" \"<英文說法>\" 再登記；只有純 不做／換題 才免收據"""
USAGE = """wheel_registry -- 輪子卡登記簿（skills/wheel/SKILL.md 第 0 步與收尾登記）
  find <kw> [kw...]                    找舊卡（不分大小寫、字面比對），最多印最後 5 筆
                                      每筆前綴 [有效] 或 [過期]；沒有命中印「無舊卡」
  add [--quick] --official <URL|none:理由> --evidence <URL|none:理由>... <verdict> <problem> <choice> <30|90|180>
                                      登記一筆，review_by = 今天 + 天數
                                      除純 不做／換題 外都要 120 分鐘內、未用過的社群收據（先跑 wheel_community.py），一張收據只放行一張卡；
                                      --quick 仍要收據與 --evidence，只免 --official
                                      --evidence（可重複；需要收據的裁決必填）：URL 必須出現在所選收據 urls，或 none:<理由>（不可空白）；
                                      沒有證據網址時只認最新一張 search 收據（已用或過期即拒）；有證據 URL 時可找 120 分鐘內未用且 urls 含全部證據 URL 的收據
                                      --official（與 --quick 順序不拘）：官方軸證據。URL（只收 http/https，連線前安全檢查並擋內網/保留位址及轉址，
                                      當場 GET，逾時 8 秒；404／410／連不上／不安全回 exit 2；401／403／429 記為 unverified）
                                      或 none:<理由>（沒有官方文件；理由不可空白）。除 --quick 與純 不做／換題 外都要帶
  audit                               統計登記時的查證狀況（searched／degraded／quick／no-search）與官方軸
                                      （verified／unverified／none／無此欄的舊紀錄）
  check                               逐列檢查欄數／日期／verdict；全對印 ok <列數> rows
  force on <manual|auto> <reason>      開 force mode（§6.5）：下一筆裁決收窄為 不做／換題／設定／採用／改用／借鏡
                                      登記那一筆後自動解除；沒用掉的隔 1 天失效
  force off                            解除 force mode
  force status                         印 on/off 與失敗兩次時的行為（force 或 pause）
  force mode <force|pause>             設定失敗兩次時：直接強制，或暫停給三個選項
  force trip <fingerprint>             失敗兩次時呼叫（Genie fail_streak）；依 mode 開 force 或印 pause 選項
verdict: %s
        多個用全形 ｜ 串接，例如 設定｜不做
檔案: %s（環境變數 WHEEL_REGISTRY 可改）
force 檔: %s（環境變數 WHEEL_FORCE 可改）
收據檔: %s（環境變數 WHEEL_LEDGER 可改）
"""

def emit(stream, text, code): return (stream.write(text), code)[1]
def printed(text, code=0): return (print(text), code)[1]
def force_saved(data, text): return (save_force(data), printed(text))[1]
def catch(fn, default, errors):
    try: return fn()
    except errors: return default

def json_obj(line):
    entry = catch(lambda: json.loads(line), None, ValueError)
    return entry if isinstance(entry, dict) else None

def registry_path(): return os.environ.get("WHEEL_REGISTRY") or DEFAULT_PATH
def force_path(): return os.environ.get("WHEEL_FORCE") or DEFAULT_FORCE_PATH
def ledger_path(): return os.environ.get("WHEEL_LEDGER") or DEFAULT_LEDGER_PATH
def today(): return datetime.date.today()

def read_ledger():
    text = catch(lambda: pathlib.Path(ledger_path()).read_text(encoding="utf-8", errors="replace"), "", OSError)
    return [e for e in map(json_obj, io.StringIO(text, newline=None)) if e is not None]

def fresh_receipt(urls=()):
    ledger = read_ledger()
    used = {e.get("receipt") for e in ledger if e.get("kind") == "add"}
    searches = [e for e in ledger if e.get("kind") == "search"]
    entries = list(reversed(searches)) if urls else searches[-1:]
    for entry in entries:
        if entry.get("ts") in used: continue
        ts = catch(lambda: datetime.datetime.fromisoformat(str(entry.get("ts"))), None, ValueError)
        if ts is None: continue
        if ts.tzinfo is None: ts = ts.replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - ts).total_seconds() / 60
        if not (0 <= age <= RECEIPT_MAX_AGE_MIN): continue
        if urls:
            have = entry.get("urls") if isinstance(entry.get("urls"), list) else []
            if not all(u in have for u in urls): continue
        return entry
    return None

def receipt_summary(entry):
    sources = entry.get("sources") if isinstance(entry.get("sources"), dict) else {}
    outcomes = [i.get("outcome") if isinstance(i, dict) else "?" for i in sources.values()]
    return sum(o in ANSWERED for o in outcomes), "｜".join("%s %s" % x for x in zip(sources, outcomes))

def log_add(mode, verdict, problem, detail="", receipt=None, official=None, official_status=None, evidence=None, repo_facts=None):
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname((path := ledger_path())) or ".", exist_ok=True)
        entry = {"kind": "add", "mode": mode, "verdict": verdict, "problem": problem, "detail": detail,
                 "receipt": (receipt or {}).get("ts"), "queries": (receipt or {}).get("queries"),
                 "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
        if official is not None: entry["official"] = official
        if official_status is not None: entry["official_status"] = official_status
        if evidence is not None: entry["evidence"] = list(evidence)
        if repo_facts is not None: entry["repo_facts"] = repo_facts
        with open(path, "a", encoding="utf-8", newline="") as fh: fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

def parse_date(text):
    return catch(lambda:datetime.datetime.fromisoformat(text).date(),None,ValueError) if DATE_RE.match(text or "")else None

def verdict_ok(verdict): return bool(verdict) and all(p in VERDICTS for p in verdict.split(VERDICT_SEP))

def read_rows(path):
    if not os.path.exists(path): return []
    with open(path,encoding="utf-8",errors="replace") as fh:return[(n,line.rstrip("\r\n"))for n,line in enumerate(fh,1)]

def row_problems(text):
    if len(f:=text.split("\t"))!=COLUMNS:return["欄數 %d，應為 %d（date/verdict/problem/choice/review_by）"%(len(f),COLUMNS)]
    out = ["%s 不是 YYYY-MM-DD 的日期：%r" % (label, value)
           for label, value in (("date", f[0]), ("review_by", f[4])) if parse_date(value.strip()) is None]
    if not verdict_ok(f[1]): out.append("verdict 不合法：%r（只能是 %s，或用全形 ｜ 串接數個）" % (f[1], VD))
    return out

def _expired(text):
    return(due:=(parse_date(text.split("\t")[4].strip())if text.count("\t")==COLUMNS-1 else None))is None or due<today()

def cmd_find(keywords):
    if not keywords: return usage("find 需要至少一個關鍵字")
    hits = [text for _, text in read_rows(registry_path()) if any(k.lower() in text.lower() for k in keywords)]
    return printed("\n".join(("[過期] " if _expired(text) else "[有效] ") + text for text in hits[-5:]) if hits else "無舊卡")

OFFICIAL_TIMEOUT = 8
OFFICIAL_MAX_REDIRECTS = 5

class OfficialUnsafe(Exception):
    pass

def _resolve_host(host, port):
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)

def _blocked_ip(addr):
    try:
        ip = ipaddress.ip_address(str(addr).split("%")[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified or not ip.is_global)

def _url_problem(url):
    try:
        parts = urllib.parse.urlsplit(url or "")
        scheme = (parts.scheme or "").lower()
        if scheme not in ("http", "https"): return "只准 http／https"
        host = parts.hostname
        if not host: return "缺少主機名稱"
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as e:
        return "URL 格式錯誤（%s）" % e
    try:
        infos = _resolve_host(host, port)
    except Exception as e:
        return "主機解析失敗（%s）" % type(e).__name__
    if not infos: return "主機解析不到位址"
    for info in infos:
        try: addr = info[4][0]
        except Exception: return "解析結果格式錯誤"
        if _blocked_ip(addr): return "位址 %s 在禁止範圍（loopback／私有／link-local／保留／multicast／未指定）" % addr
    return None

class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    max_repeats = OFFICIAL_MAX_REDIRECTS
    max_redirections = OFFICIAL_MAX_REDIRECTS
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        problem = _url_problem(newurl)
        if problem:
            raise OfficialUnsafe("轉址目的地不安全：%s（%s）" % (problem, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def _connect_checked(address, timeout=None, source_address=None):
    """解析一次、全部位址檢查過，再直接連那個位址；不讓連線時的第二次解析換成內部位址。"""
    host, port = address
    infos = _resolve_host(host, port)
    if not infos: raise OSError("主機解析不到位址")
    for info in infos:
        if _blocked_ip(info[4][0]):
            raise OfficialUnsafe("連線位址 %s 在禁止範圍" % info[4][0])
    error = None
    for info in infos:
        try: return socket.create_connection(info[4][:2], timeout, source_address)
        except OSError as e: error = e
    raise error

class _CheckedHTTP(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_checked

class _CheckedHTTPS(http.client.HTTPSConnection):   # 憑證與 SNI 仍用原主機名稱驗證
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_checked

class _CheckedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req): return self.do_open(_CheckedHTTP, req)

class _CheckedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req): return self.do_open(_CheckedHTTPS, req)

def _open_url(req, timeout):
    # 不走 proxy：proxy 會自己解析主機，位址檢查就管不到
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _CheckedHTTPHandler(),
                                       _CheckedHTTPSHandler(), _SafeRedirect()).open(req, timeout=timeout)
OFFICIAL_REQUIRED_ERROR = """add 缺少 --official：除了 --quick 與純 不做／換題，每筆裁決都要帶官方軸證據。
  正確用法：add [--quick] --official <URL|none:理由> <verdict> <problem> <choice> <30|90|180>
  URL＝官方文件或 release notes 的網址（http/https，當場 GET 檢查）；沒有官方文件寫 none:<理由>，例如 none:無官方文件"""

def check_official(value):
    """→ (status, field)：verified／unverified／none。格式或存取錯回 (None, 錯誤訊息)。
    URL 當場 GET：404／410／連不上回錯；401／403／429 視為存在但 unverified。"""
    v = (value or "").strip()
    if not v: return None, "--official 不可空白：要給 URL 或 none:<理由>"
    if v.startswith("none:"):
        reason = v[5:].strip()
        return ("none", v) if reason else (None, "--official none: 後面要寫理由（為什麼沒有官方文件）")
    if not re.match(r"\Ahttps?://[^\s/]+", v, re.I):
        return None, "--official 只收 http／https URL 或 none:<理由>，收到 %r" % v[:40]
    problem = _url_problem(v)
    if problem:
        return None, "--official URL 被安全檢查拒絕（%s）：%s" % (problem, v[:120])
    req = urllib.request.Request(v, headers={"User-Agent": "wheel-registry/1 (official-proof check)"})
    try:
        with _open_url(req, OFFICIAL_TIMEOUT) as resp:
            resp.read(64)
        return "verified", v
    except OfficialUnsafe as e:
        return None, "--official URL 被安全檢查拒絕（%s）" % str(e)[:160]
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429): return "unverified", v
        return None, "--official URL 取不到（HTTP %d）：%s" % (e.code, v)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return None, "--official URL 連不上（%s）：%s" % (str(e)[:80], v)

GITHUB_API = os.environ.get("WHEEL_GITHUB_API") or "https://api.github.com"
GITHUB_REPO_RE = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?=$|[/?#\s，、；;）)】\]\`\"'])",
    re.I)
CHOICE_TOKEN_RE = re.compile(r"[^\s，、；;（(【[）)】\]\`\"']+")
REPO_VERDICTS = {"採用", "改用", "借鏡"}
REPO_MIN_STARS, REPO_MAX_AGE_DAYS = 5000, 180
EVIDENCE_ERROR = "缺少 --evidence：需要收據的裁決要帶至少一個 --evidence <120 分鐘內未用收據 urls 內的 URL|none:理由>（可重複）"

def _valid_repo(owner, repo):
    if owner in ("", ".", "..") or repo in ("", ".", ".."): return False
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+", owner) and re.fullmatch(r"[A-Za-z0-9_.-]+", repo))

def choice_repo(choice):
    """首選欄抽 owner/repo：支援 GitHub 網址與裸 owner/repo；本機路徑、他站網址、裸多層路徑不當專案。"""
    text = choice or ""
    m = GITHUB_REPO_RE.search(text)
    if m:
        owner, repo = m.group(1), m.group(2)
        if repo.endswith(".git"): repo = repo[:-4]
        if _valid_repo(owner, repo): return owner, repo
    for tok in CHOICE_TOKEN_RE.findall(text):
        t = tok.strip().strip(".,;:!?").strip()
        if not t: continue
        if t.startswith(("./", "../", "~/", "/")): continue
        if "://" in t or t.lower().startswith("github.com/"): continue
        if t.count("/") != 1: continue
        owner, repo = t.split("/", 1)
        if repo.endswith(".git"): repo = repo[:-4]
        if _valid_repo(owner, repo): return owner, repo
    return None

def fetch_repo_facts(owner, repo):
    """→ (status, facts_or_msg)：ok / unavailable / error。不帶憑證。"""
    url = "%s/repos/%s/%s" % (GITHUB_API.rstrip("/"), owner, repo)
    req = urllib.request.Request(url, headers={"User-Agent": "wheel-registry/1 (repo facts)", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=OFFICIAL_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404: return "error", "專案數據：GitHub repo %s/%s 回 404（不存在；若是本機路徑，請改寫成 ./ 開頭），不放行" % (owner, repo)
        return "unavailable", None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return "unavailable", None
    if not isinstance(data, dict): return "unavailable", None
    facts = {k: data.get(k) for k in ("stargazers_count", "license", "pushed_at", "archived", "html_url")}
    return "ok", facts

def repo_facts_problem(facts, choice):
    stars = facts.get("stargazers_count")
    vals = "stars=%s｜license=%s｜pushed_at=%s｜archived=%s｜url=%s" % (
        stars, (facts.get("license") or {}).get("spdx_id") if isinstance(facts.get("license"), dict) else facts.get("license"),
        facts.get("pushed_at"), facts.get("archived"), facts.get("html_url"))
    reasons = []
    try:
        if int(stars) < REPO_MIN_STARS: reasons.append("星數 %s < %d" % (stars, REPO_MIN_STARS))
    except (TypeError, ValueError): reasons.append("星數缺漏")
    if facts.get("archived") is True: reasons.append("已封存 archived=true")
    pushed = facts.get("pushed_at")
    try:
        dt = datetime.datetime.fromisoformat(str(pushed).replace("Z", "+00:00"))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - dt).days
        if age > REPO_MAX_AGE_DAYS: reasons.append("pushed_at %s 已 %d 天（>%d）" % (pushed, age, REPO_MAX_AGE_DAYS))
    except ValueError:
        reasons.append("pushed_at 無法解析：%r" % pushed)
    if reasons and "警示" not in (choice or ""):
        return "；".join(reasons) + "（%s）——首選欄要寫「警示」才放行" % vals
    return ""

@contextlib.contextmanager
def registry_lock():
    if fcntl is None and msvcrt is None:
        raise RuntimeError("系統沒有 fcntl 或 msvcrt 檔案鎖，拒絕在未上鎖下登記")
    path = ledger_path() + ".lock"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a+b") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try: yield
            finally: fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        else:
            fh.seek(0, 2)
            if fh.tell() == 0:
                fh.write(b"0"); fh.flush()
            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            except Exception as e:
                raise RuntimeError("msvcrt 上鎖失敗：%s" % e)
            try: yield
            finally:
                fh.seek(0)
                with contextlib.suppress(Exception):
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)

def cmd_add(args):
    args, quick, official, evidence_list, repo_facts, rest = list(args), False, None, [], None, []
    while args:
        a = args.pop(0)
        if a == QUICK_FLAG and not quick: quick = True
        elif a == QUICK_FLAG: pass
        elif a == "--official":
            if official is not None: return usage("add 只能帶一次 --official")
            if not args: return usage("add 的 --official 需要值：URL 或 none:<理由>")
            official = args.pop(0)
        elif a == "--evidence":
            if not args: return usage("add 的 --evidence 需要值：120 分鐘內未用收據 urls 內的 URL 或 none:<理由>")
            evidence_list.append(args.pop(0))
        else: rest.append(a)
    args = rest
    if len(args) != 4: return usage("add 需要 4 個引數：[--quick] --official <URL|none:理由> [--evidence <URL|none:理由>]... <verdict> <problem> <choice> <30|90|180>")
    verdict, problem, choice, days = args
    parts, bad = verdict.split(VERDICT_SEP), []
    if not verdict_ok(verdict): bad.append("verdict 不合法：%r（只能是 %s，或用全形 ｜ 串接數個）" % (verdict, VD))
    if FORCE_BANNED in parts and force_on():
        bad.append("force mode 開著，裁決不得含「自造」；改選 採用／改用／借鏡，或 /wheel off 解除")
    if days not in DAY_CHOICES: bad.append("天數只能是 %s（依領域變化速度：快 30／中 90／慢 180），收到 %r" % ("/".join(DAY_CHOICES), days))
    bad += ["%s 欄位含 TAB 或換行，會把後面的欄位推歪" % name
        for name,value in (("verdict",verdict),("problem",problem),("choice",choice))if any(c in value for c in "\t\n\r")]
    exempt = set(parts) <= set(NO_SEARCH_VERDICTS)
    mode, detail, receipt = "quick" if quick else "no-search" if exempt else "searched", "", None
    answered = 0
    ev_urls = [str(ev).strip() for ev in evidence_list if (ev or "").strip() and not str(ev).strip().startswith("none:")]
    if not exempt:
        if (receipt := fresh_receipt(ev_urls)) is None: bad.append(RECEIPT_ERROR % RECEIPT_MAX_AGE_MIN)
        else:
            answered, detail = receipt_summary(receipt)
            if answered == 0:
                bad.append("收據中有回應的來源 0 個（%s）：請重跑 wheel_community.py 查詢後再 add" % (detail or "無來源"))
            elif answered < MIN_ANSWERED: mode = "degraded"
    official_field, official_status = None, None
    if not exempt:
        if not quick:
            if official is None: bad.append(OFFICIAL_REQUIRED_ERROR)
            elif not bad:
                status, official_field = check_official(official)
                if status is None: bad.append(official_field)
                else: official_status = status
        if receipt is not None and not bad:
            urls = receipt.get("urls") if isinstance(receipt.get("urls"), list) else []
            if not evidence_list:
                bad.append(EVIDENCE_ERROR)
            else:
                for ev in evidence_list:
                    v = (ev or "").strip()
                    if v.startswith("none:"):
                        if not v[5:].strip(): bad.append("--evidence none: 後面要寫理由（不可空白）")
                    elif v not in urls:
                        bad.append("--evidence %r 不在 120 分鐘內未用收據的 urls 裡：不接受猜的網址" % (v,))
                    elif not re.match(r"\Ahttps?://", v, re.I):
                        bad.append("--evidence 只收 http/https URL 或 none:<理由>，收到 %r" % v[:60])
        if not bad and any(p in REPO_VERDICTS for p in parts):
            rp = choice_repo(choice)
            if rp is None:
                print("專案數據：無 repo，不得填星數")
            else:
                st, info = fetch_repo_facts(*rp)
                if st == "error": bad.append(info)
                elif st == "unavailable":
                    repo_facts = "unavailable"
                    print("專案數據：未取得，不得填數字")
                else:
                    repo_facts = info
                    print("專案數據（GitHub API，%s）：stars=%s｜license=%s｜pushed_at=%s｜archived=%s｜url=%s" % (
                        today().isoformat(), info.get("stargazers_count"),
                        (info.get("license") or {}).get("spdx_id") if isinstance(info.get("license"), dict) else info.get("license"),
                        info.get("pushed_at"), info.get("archived"), info.get("html_url")))
                    prob = repo_facts_problem(info, choice)
                    if prob: bad.append(prob)
    if bad: return emit(sys.stderr, "".join("wheel_registry: %s\n" % line for line in bad), 2)
    evidence = list(evidence_list) if (not exempt and evidence_list) else None
    row = [today().isoformat(), verdict, problem, choice, (today() + datetime.timedelta(days=int(days))).isoformat()]
    lock_ctx = registry_lock() if not exempt else None
    if lock_ctx is not None:
        try: lock_ctx.__enter__()
        except Exception as e:
            return emit(sys.stderr, "wheel_registry: 無法取得檔案鎖（%s）；不在未上鎖下登記\n" % str(e)[:200], 2)
    try:
        if not exempt:
            again = fresh_receipt(ev_urls)
            if again is None or (again or {}).get("ts") != (receipt or {}).get("ts"):
                return emit(sys.stderr, "wheel_registry: 社群收據在等待網路查核期間已被其他登記使用或失效；請重跑 wheel_community.py 後再 add\n", 2)
        try: append_row((path := registry_path()), row)
        except OSError as e: return emit(sys.stderr, "wheel_registry: 寫不進 %s：%s\n" % (path, e), 1)
        log_add(mode, verdict, problem, detail, receipt, official=official_field, official_status=official_status, evidence=evidence, repo_facts=repo_facts)
    finally:
        if lock_ctx is not None: lock_ctx.__exit__(None, None, None)
    if evidence:
        for ev in evidence:
            v = (ev or "").strip()
            if v.startswith("none:"): print("社群證據：無（%s）" % v[5:].strip())
            else: print("社群證據：%s" % v)
    if official_field is not None: print("官方軸：%s" % official_field)
    if mode == "searched": print("社群收據：%s" % detail)
    elif mode == "degraded":
        print("社群軸降級（有回應的來源不到 %d 個）：%s -- 卡片「降級：」照這行寫，不寫成社群共識" % (MIN_ANSWERED, detail or "無來源"))
    if force_on(): (save_force({**load_force(), "on": False}), print("wheel force mode 已用掉這一次，自動解除"))
    return 0

def cmd_audit(args):
    if args: return usage("audit 不接受引數")
    adds = [e for e in read_ledger() if e.get("kind") == "add"]
    tally = collections.Counter(e.get("mode") for e in adds)
    def _ost(e):
        st = e.get("official_status")
        if st in ("verified", "unverified", "none"): return st
        off = str(e.get("official") or "")
        if off.startswith("none:"): return "none"
        if off: return "unverified"  # 舊紀錄只存網址、沒狀態：不當 verified（寧可少算）
        return "legacy"
    ofc = collections.Counter(_ost(e) for e in adds)
    def _evc(e):
        ev = e.get("evidence")
        if not isinstance(ev, list) or not ev: return "legacy"
        return "url" if any(isinstance(x, str) and not x.startswith("none:") for x in ev) else "none"
    evc = collections.Counter(_evc(e) for e in adds)
    lines = ["%s\t%s\t%s\t%s" % (str(e.get("ts"))[:10], e.get("mode"), e.get("verdict"), e.get("problem")) for e in adds[-5:]]
    head = ["登記 %d 筆：%s"%(len(adds),"｜".join("%s %d"%(m,tally[m])for m in AUDIT_MODES)),
            "官方軸：verified %d｜unverified %d｜none %d｜舊紀錄無此欄 %d" % (ofc["verified"], ofc["unverified"], ofc["none"], ofc["legacy"]),
            "社群證據：有網址 %d｜none %d｜舊紀錄無此欄 %d" % (evc["url"], evc["none"], evc["legacy"])]
    return printed("\n".join(head + lines))

def append_row(path, fields):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "ab+") as fh:
        missing = fh.seek(0, os.SEEK_END) and (fh.seek(-1, os.SEEK_END), fh.read(1))[1] != b"\n"
        fh.write((("\n" if missing else "") + "\t".join(fields) + "\n").encode("utf-8"))

def cmd_check(args):
    if args: return usage("check 不接受引數")
    rows = [(n, t) for n, t in read_rows(registry_path()) if t.strip()]
    reported = ["line %d: %s" % (n, why) for n, text in rows for why in row_problems(text)]
    return printed("\n".join(reported) if reported else "ok %d rows" % len(rows), 1 if reported else 0)

def load_force():
    data = catch(lambda: json.loads(pathlib.Path(force_path()).read_text(encoding="utf-8")), {}, (OSError, ValueError))
    return data if isinstance(data, dict) else {}

def save_force(data):
    os.makedirs(os.path.dirname((path := force_path())) or ".", exist_ok=True)
    with open((tmp := path + ".tmp"), "w", encoding="utf-8") as fh: json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)

def force_on(data=None):
    data = load_force() if data is None else data
    since = parse_date(data.get("since") if isinstance(data.get("since"), str) else "")
    return data.get("on") is True and since is not None and (today() - since).days <= FORCE_TTL_DAYS

def mode_of(data): return data.get("on_fail2") if data.get("on_fail2") in ON_FAIL2 else ON_FAIL2[0]

def cmd_force(args):
    if not args: return usage("force 需要子指令：on / off / status / mode / trip")
    sub, rest, data = args[0], args[1:], load_force()
    if sub == "on":
        if len(rest) < 2 or rest[0] not in FORCE_SOURCES: return usage("force on <manual|auto> <reason>")
        data.update(on=True, source=rest[0], reason=" ".join(rest[1:]), since=today().isoformat())
        return force_saved(data, FORCE_TEXT.format(source=data["source"], reason=data["reason"]))
    if sub == "off" and not rest: return force_saved({**data, "on": False}, "wheel force mode OFF")
    if sub == "status" and not rest:
        return printed("on（%s：%s，since %s）on_fail2=%s"%(data.get("source"),data.get("reason"),data.get("since"),mode_of(data))
                       if force_on(data) else "off on_fail2=%s" % mode_of(data))
    if sub == "mode" and len(rest) == 1 and rest[0] in ON_FAIL2:
        return force_saved({**data, "on_fail2": rest[0]}, "on_fail2=%s" % rest[0])
    if sub == "trip" and rest:
        fp = " ".join(rest)
        if force_on(data): return printed(FORCE_TEXT.format(source=data.get("source"), reason=data.get("reason")))
        if mode_of(data) == "pause": return printed(PAUSE_TEXT.format(fp=fp))
        return cmd_force(["on", "auto", "%s 在 wheel 發動後連續失敗兩次" % fp])
    return usage("force 子指令或引數不對：%s" % " ".join(args))

def usage(message=None):
    text = ("wheel_registry: %s\n" % message if message else "") + USAGE % (VD, registry_path(), force_path(), ledger_path())
    return emit(sys.stderr, text, 2)

def main(argv):
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError): stream.reconfigure(encoding="utf-8")
    args = list(argv[1:])
    if not args: return usage()
    if args[0] in("-h","--help","help"):return emit(sys.stdout,USAGE%(VD,registry_path(),force_path(),ledger_path()),0)
    cmd, rest = args[0], args[1:]
    commands = {"find": cmd_find, "add": cmd_add, "check": cmd_check, "audit": cmd_audit, "force": cmd_force}
    try:
        if cmd in commands: return commands[cmd](rest)
    except OSError as e: return emit(sys.stderr, "wheel_registry: %s：%s\n" % (registry_path(), e), 1)
    return usage("未知子指令：%s" % cmd)

if __name__ == "__main__": sys.exit(main(sys.argv))
