#!/usr/bin/env python3
"""wheel registry — 輪子卡登記簿 CLI。標準庫單檔，五個 TAB 欄位：
date、verdict、problem、choice、review_by；寫入時守語法，check 只回報不改寫。
"""
import collections, contextlib, datetime, io, json, os, pathlib, re, sys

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
RECEIPT_ERROR = """沒有 %d 分鐘內、還沒被別張卡用掉的社群收據。先跑 wheel_community.py \"<錯誤原文或問題>\" \
\"<通用說法>\" \"<英文說法>\" 再登記；Quick 深度（易回退小腳本、版本號，且不是除錯題）改用 add %s"""
USAGE = """wheel_registry -- 輪子卡登記簿（skills/wheel/SKILL.md 第 0 步與收尾登記）
  find <kw> [kw...]                    找舊卡（不分大小寫、字面比對），最多印最後 5 筆
                                      每筆前綴 [有效] 或 [過期]；沒有命中印「無舊卡」
  add [--quick] <verdict> <problem> <choice> <30|90|180>
                                      登記一筆，review_by = 今天 + 天數
                                      要有 120 分鐘內的社群收據（先跑 wheel_community.py），一張收據只放行一張卡；
                                      豁免：Quick 深度加 --quick；純 不做／換題；只含 不做／換題／設定／採用
                                      且首選欄無「警示」
  audit                               統計登記時的查證狀況（searched／degraded／quick／no-search）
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

def fresh_receipt():
    ledger, entry = (lambda l: (l, next((e for e in reversed(l) if e.get("kind") == "search"), None)))(read_ledger())
    if entry is None or entry.get("ts") in {e.get("receipt") for e in ledger if e.get("kind") == "add"}: return None
    if (ts := catch(lambda: datetime.datetime.fromisoformat(str(entry.get("ts"))), None, ValueError)) is None: return None
    if ts.tzinfo is None: ts = ts.replace(tzinfo=datetime.timezone.utc)
    age = (datetime.datetime.now(datetime.timezone.utc) - ts).total_seconds() / 60
    return entry if 0 <= age <= RECEIPT_MAX_AGE_MIN else None

def receipt_summary(entry):
    sources = entry.get("sources") if isinstance(entry.get("sources"), dict) else {}
    outcomes = [i.get("outcome") if isinstance(i, dict) else "?" for i in sources.values()]
    return sum(o in ANSWERED for o in outcomes), "｜".join("%s %s" % x for x in zip(sources, outcomes))

def log_add(mode, verdict, problem, detail="", receipt=None):
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname((path := ledger_path())) or ".", exist_ok=True)
        entry = {"kind": "add", "mode": mode, "verdict": verdict, "problem": problem, "detail": detail,
                 "receipt": (receipt or {}).get("ts"), "queries": (receipt or {}).get("queries"),
                 "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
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

def cmd_add(args):
    args = args[1:] if (quick := bool(args) and args[0] == QUICK_FLAG) else args
    if len(args) != 4: return usage("add 需要 4 個引數：[--quick] <verdict> <problem> <choice> <30|90|180>")
    verdict, problem, choice, days = args
    parts, bad = verdict.split(VERDICT_SEP), []
    if not verdict_ok(verdict): bad.append("verdict 不合法：%r（只能是 %s，或用全形 ｜ 串接數個）" % (verdict, VD))
    if FORCE_BANNED in parts and force_on():
        bad.append("force mode 開著，裁決不得含「自造」；改選 採用／改用／借鏡，或 /wheel off 解除")
    if days not in DAY_CHOICES: bad.append("天數只能是 %s（依領域變化速度：快 30／中 90／慢 180），收到 %r" % ("/".join(DAY_CHOICES), days))
    bad += ["%s 欄位含 TAB 或換行，會把後面的欄位推歪" % name
        for name,value in (("verdict",verdict),("problem",problem),("choice",choice))if any(c in value for c in "\t\n\r")]
    exempt = set(parts) <= set(NO_SEARCH_VERDICTS) or (set(parts) <= {"不做", "換題", "設定", "採用"} and "警示" not in choice)
    mode, detail, receipt = "quick" if quick else "no-search" if exempt else "searched", "", None
    if mode == "searched" and not bad:
        if (receipt := fresh_receipt()) is None: bad.append(RECEIPT_ERROR % (RECEIPT_MAX_AGE_MIN, QUICK_FLAG))
        else:
            answered, detail = receipt_summary(receipt)
            if answered < MIN_ANSWERED: mode = "degraded"
    if bad: return emit(sys.stderr, "".join("wheel_registry: %s\n" % line for line in bad), 2)
    row = [today().isoformat(), verdict, problem, choice, (today() + datetime.timedelta(days=int(days))).isoformat()]
    try: append_row((path := registry_path()), row)
    except OSError as e: return emit(sys.stderr, "wheel_registry: 寫不進 %s：%s\n" % (path, e), 1)
    log_add(mode, verdict, problem, detail, receipt)
    if mode == "searched": print("社群收據：%s" % detail)
    elif mode == "degraded":
        print("社群軸降級（有回應的來源不到 %d 個）：%s -- 卡片「降級：」照這行寫，不寫成社群共識" % (MIN_ANSWERED, detail or "無來源"))
    if force_on(): (save_force({**load_force(), "on": False}), print("wheel force mode 已用掉這一次，自動解除"))
    return 0

def cmd_audit(args):
    if args: return usage("audit 不接受引數")
    adds = [e for e in read_ledger() if e.get("kind") == "add"]
    tally = collections.Counter(e.get("mode") for e in adds)
    lines = ["%s\t%s\t%s\t%s" % (str(e.get("ts"))[:10], e.get("mode"), e.get("verdict"), e.get("problem")) for e in adds[-5:]]
    return printed("\n".join(["登記 %d 筆：%s"%(len(adds),"｜".join("%s %d"%(m,tally[m])for m in AUDIT_MODES))]+lines))

def append_row(path, fields):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    old = pathlib.Path(path).read_bytes() if os.path.exists(path) else b""
    row = ("\n" if old and not old.endswith(b"\n") else "") + "\t".join(fields)
    with open(path, "a", encoding="utf-8", newline="") as fh: fh.write(row + "\n")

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
