"""Private, single-user Harvest day editor."""
import fcntl
import json
import os
import secrets
import sys
import time
from datetime import date, timedelta, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
import getpass
import re
import harvest as h

HOST = "127.0.0.1:8741"
PROFILE = HERE / ".local/profile.json"
ROOT = ACCOUNT = USER = None
TZ = "America/New_York"
identity = {}
tickets = {}
zones = {f"{name} Time (US & Canada)": "America/"+city for name, city in
         zip(["Eastern","Central","Mountain","Pacific"],["New_York","Chicago","Denver","Los_Angeles"])}
zones.update(Arizona="America/Phoenix", Hawaii="Pacific/Honolulu", Alaska="America/Anchorage")


def connect(setup=False, offline=False):
    global ROOT, ACCOUNT, USER, TZ, identity
    if not setup and PROFILE.exists():
        saved = h.read_json(PROFILE)
        ROOT = Path(saved["root"])
        cfg = h.read_json(ROOT/"config.json")
        ACCOUNT, USER, TZ = str(cfg["account_id"]), saved["user_id"], cfg["timezone"]
        if offline:
            return
    else:
        print("IP Harvest Entry: open https://id.getharvest.com/developers and create a personal access token.")
        ACCOUNT = os.getenv("HARVEST_ACCOUNT_ID") or (input("Harvest account ID: ").strip() if sys.stdin.isatty() else "")
        if not ACCOUNT.isdigit():
            sys.exit("Run python3 server.py in your own terminal and enter the numeric account ID.")
    if not os.getenv("HARVEST_PAT"):
        if not sys.stdin.isatty():
            sys.exit("Start in an interactive terminal for hidden token entry.")
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            os.environ["HARVEST_PAT"] = getpass.getpass("Harvest personal access token (hidden, this process only): ")
    c = h.Client(ACCOUNT)
    user = c.request("/users/me")
    company = c.request("/company")
    zone = zones.get(user["timezone"], user["timezone"])
    try:
        ZoneInfo(zone)
    except (KeyError,ValueError,TypeError):
        sys.exit("Unsupported Harvest time zone. Add a verified IANA mapping in server.py.")
    if ROOT is None:
        USER, TZ = user["id"], zone
        ROOT = Path.home()/".ip-harvest-entry"/ACCOUNT/str(USER)
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not (ROOT/"config.json").exists():
            h.write_json(ROOT/"config.json",dict(account_id=ACCOUNT,timezone=TZ,excluded_terms=[]))
        config()
        PROFILE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        h.write_json(PROFILE,dict(root=str(ROOT),user_id=USER))
    if user["id"]!=USER or TZ!=zone:
        sys.exit("Harvest identity or time zone changed. Check the account before continuing.")
    url = company.get("base_uri") or "https://"+company.get("full_domain","")
    if not re.fullmatch(r"https://[a-zA-Z0-9-]+\.harvestapp\.com/?",url):
        url = "https://id.getharvest.com"
    identity = dict(name=(user["first_name"]+" "+user["last_name"]).strip(),
                    company=company["name"], user=USER, zone=TZ, url=url.rstrip("/"))



class Client(h.Client):
    def request(self, path, payload=None):
        result = super().request(path, payload)
        if path == "/users/me":
            if result["id"] != USER or zones.get(result.get("timezone"), result.get("timezone")) != TZ:
                raise h.Error("Account user or configured time zone changed.")
            result["timezone"] = TZ
        return result


def config():
    cfg = h.read_json(ROOT / "config.json")
    if str(cfg["account_id"]) != ACCOUNT or cfg["timezone"] != TZ:
        raise h.Error("Unexpected account or time zone.")
    return cfg


def state_for(day):
    # Verified batches are immutable. Corrections live in a new numbered batch.
    state, archive = ROOT, {}
    number = 0
    while (receipt := state/"receipts"/(day+".json")).exists():
        try:
            record = h.read_json(receipt)
            if record["status"] != "verified":
                return state, archive, "reconcile"
            saved = h.read_json(state/"drafts"/receipt.name)
            for item, row in zip(record["entries"], saved["entries"], strict=True):
                archive[str(item["id"])] = row
        except (ValueError, KeyError, OSError, TypeError):
            return state, archive, "reconcile"
        number += 1
        state = ROOT/"gui-batches"/str(number)
    return state, archive, None


def version(r):
    return h.digest([r.get(k) for k in ("id","updated_at","started_time","ended_time","notes",
                                       "hours","is_running","is_locked","is_billed","project","task")])


def editable(r):
    return (not r.get("is_locked") and not r.get("is_billed") and not r["is_running"]
            and r.get("approval_status") != "approved"
            and bool(r.get("started_time") and r.get("ended_time")))


def patch_entry(client, entry_id, payload):
    from urllib.request import Request
    req = Request(f"https://api.harvestapp.com/v2/time_entries/{int(entry_id)}",
                  data=json.dumps(payload).encode(), method="PATCH",
                  headers={"Authorization":"Bearer "+client.token, "Harvest-Account-ID":ACCOUNT,
                           "User-Agent":"IP-Harvest-Entry/1.0","Content-Type":"application/json"})
    with client.opener.open(req, timeout=30) as response:
        return json.load(response)


def correction_plan(c, cfg, draft):
    user = c.request("/users/me")
    if c.request("/company").get("wants_timestamp_timers") is not True or user["timezone"] != TZ:
        raise h.Error("Editing requires configured clock-time tracking.")
    total = h.validate(draft, cfg, user, c.assignments())
    existing = c.entries(draft["date"], USER)
    by_id = {r["id"]: r for r in existing}
    targets = set()
    before = []
    payloads = h.payloads(draft, True)
    for row, payload in zip(draft["entries"], payloads):
        if "id" not in row:
            before.append(None)
            continue
        key = row["id"]
        old = by_id.get(key)
        if (type(key) is not int or key in targets or not old or not editable(old)
                or old["spent_date"] != draft["date"] or old["user"]["id"] != USER
                or version(old) != row.get("base")):
            raise h.Error("Posted entry changed, locked or missing. Pull and reconcile your edits.")
        targets.add(key)
        before.append(dict(project=old["project"]["name"],task=old["task"]["name"],
                           start=old["started_time"],end=old["ended_time"],notes=old["notes"],
                           minutes=round(old["hours"]*60)))
        del payload["spent_date"], payload["user_id"]
    h.check_existing(draft, [r for r in existing if r["id"] not in targets])
    plan = dict(draft=draft, before=before, payloads=payloads, timestamp_mode=True,total_hours=total)
    return dict(plan, sha256=h.digest(plan))


def submit_changes(c, cfg, draft, state, digest):
    plan = correction_plan(c, cfg, draft)
    if plan["sha256"] != digest:
        raise h.Error("Review changed. Please review again.")
    path = state/"receipts"/(draft["date"]+".json")
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    record = dict(status="started", date=draft["date"], account_id=ACCOUNT,user_id=USER,
                  sha256=digest, entries=[], before=plan["before"])
    h.write_json(path,record,exclusive=True)
    for row, payload in zip(draft["entries"],plan["payloads"]):
        item = dict(id=row.get("id"),payload=payload,status="sending")
        record["entries"].append(item)
        h.write_json(path,record)
        if "id" in row:
            old = c.request(f"/time_entries/{row['id']}")
            if (version(old)!=row["base"] or old["spent_date"]!=draft["date"]
                    or old["user"]["id"]!=USER or not editable(old)):
                raise h.Error("Entry changed.")
            result = patch_entry(c,row["id"],payload)
            if result["id"]!=row["id"]:
                raise h.Error("Unexpected update ID.")
        else:
            result = c.request("/time_entries",payload)
        item.update(id=result["id"],status="unverified")
        h.write_json(path,record)
        actual = c.request(f"/time_entries/{item['id']}")
        if actual["id"]!=item["id"]:
            raise h.Error("Unexpected readback ID.")
        h.verify(actual,row,draft,True)
        item.update(status="verified",hours=actual["hours"])
        h.write_json(path,record)
    record.update(status="verified",total_hours=plan["total_hours"])
    h.write_json(path,record)
    return dict(count=len(record["entries"]))


def read_day(day):
    state, archive, status = state_for(day)
    path = state / "drafts" / (day + ".json")
    draft = h.read_json(path) if path.exists() else dict(
        date=day, account_id=ACCOUNT, user_id=USER, timezone=TZ, entries=[], unresolved=[])
    if (draft["date"], str(draft["account_id"]), draft["user_id"], draft["timezone"]) != (day, ACCOUNT, USER, TZ):
        raise h.Error("This saved review uses another date, user or timezone.")
    return dict(draft=draft, revision=h.digest([draft, str(state)]), status=status, archive=archive)


def week(day):
    start = date.fromisoformat(day)
    start -= timedelta(days=start.weekday())
    return [(start + timedelta(days=i)).isoformat() for i in range(7)]


def pull(day):
    c = Client(ACCOUNT)
    c.request("/users/me")
    days = week(day)
    rows = c.pages("/time_entries", "time_entries", {
        "from": days[0], "to": days[-1], "user_id": USER})
    live = {d: [] for d in days}
    for r in rows:
        if r["user"]["id"] != USER or r["spent_date"] not in live:
            raise h.Error("Unexpected user or date.")
        live[r["spent_date"]].append(dict(project=r["project"]["name"], task=r["task"]["name"],
            notes=r.get("notes") or "", start=r.get("started_time"), end=r.get("ended_time"),
            base=version(r), locked=not editable(r), project_id=r["project"]["id"], task_id=r["task"]["id"],
            minutes=round(r["hours"] * 60), running=r["is_running"], id=r["id"]))
    return dict(live=live, catalog=c.assignments())


def action(op, body):
    day = body["date"]
    if date.fromisoformat(day).isoformat() != day:
        raise h.Error("Invalid date.")
    cfg = config()
    if op == "dates":
        return sorted((p.stem for p in [*(ROOT/"drafts").glob("????-??-??.json"), *ROOT.glob("gui-batches/*/drafts/????-??-??.json")]
                       if not (p.parent.parent/"receipts"/p.name).exists()
                       and p.stem.replace("-", "").isdigit()), reverse=True)
    if op == "pull":
        return pull(day)
    with (ROOT / ".gui.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if op == "week":
            return {d: read_day(d) for d in week(day)}
        current = read_day(day)
        state = state_for(day)[0]
        if current["status"]:
            raise h.Error("Submission already attempted. Pull Harvest and reconcile before proceeding.")
        if body["revision"] != current["revision"]:
            raise h.Error("Another edit was saved. Copy your changes before reloading.")
        draft = current["draft"]
        if op == "save":
            rows = body["entries"]
            questions = body["unresolved"]
            if any("id" in row for row in draft["entries"]) and "confirm_edits" not in body and not all(any(x.get("id")==r["id"] for x in rows) for r in draft["entries"] if "id" in r):
                raise h.Error("Preserve staged Harvest edits.")
            if not isinstance(rows, list) or not isinstance(questions, list) or not all(isinstance(q,str) for q in questions):
                raise h.Error("Invalid draft.")
            for row in rows:
                if not all(isinstance(row[k], str) for k in ("start","end","notes","project","task","evidence")):
                    raise h.Error("Invalid entry.")
                if "word500" in json.dumps(row).lower():
                    raise h.Error("Excluded work cannot be saved.")
                row.setdefault("key", secrets.token_hex(8))
            draft.update(entries=rows, unresolved=questions)
            path = state / "drafts" / (day + ".json")
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            tmp = path.with_suffix(".tmp")
            h.write_json(tmp, draft)
            tmp.replace(path)
            tickets.pop(day, None)
            return read_day(day)
        if not draft["entries"]:
            raise h.Error("No entries to push.")
        c = Client(ACCOUNT)
        correcting = any("id" in row for row in draft["entries"])
        if op == "review":
            plan = (correction_plan if correcting else h.prepare)(c, cfg, draft)
            pairs = {(a["project_id"],a["task_id"]):(a["project"],a["task"]) for a in c.assignments()}
            for r in draft["entries"]:
                if pairs.get((r["project_id"],r["task_id"])) != (r["project"],r["task"]):
                    raise h.Error("Project or task changed. Pull and reselect.")
                for clock in (r["start"],r["end"]):
                    dt = datetime.fromisoformat(day+"T"+clock).replace(tzinfo=ZoneInfo(TZ))
                    if dt.utcoffset() != dt.replace(fold=1).utcoffset():
                        raise h.Error("Ambiguous daylight saving time.")
            token = secrets.token_urlsafe()
            tickets[day] = (token, time.monotonic()+300, plan["sha256"], current["revision"])
            return dict(token=token, before=plan.get("before"), draft=draft, hours=plan["total_hours"], clocks=plan["timestamp_mode"])
        if op == "submit":
            token, expiry, digest, rev = tickets.pop(day, (None,0,None,None))
            if not token or body.get("confirm") != token or time.monotonic()>expiry or rev != current["revision"]:
                raise h.Error("Review this version again before submitting.")
            try:
                result = (submit_changes(c,cfg,draft,state,digest) if correcting else
                          h.submit(c,cfg,draft,state,digest,True))
            except Exception:
                if (state/"receipts"/(day+".json")).exists():
                    raise h.Error("Submission interrupted. Pull Harvest and reconcile the receipt. Do not retry.")
                raise
            return dict(count=result["count"])
        raise h.Error("Unknown operation.")

class Handler(BaseHTTPRequestHandler):
    def reply(self, data, mime="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(data if isinstance(data, bytes) else json.dumps(data).encode())

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/profile" and self.headers.get("Host")==HOST:
            return self.reply(identity)
        files = {"/":("index.html","text/html"), "/app.js":("app.js","text/javascript"), "/style.css":("style.css","text/css")}
        if self.headers.get("Host") != HOST or path not in files:
            return self.send_error(404)
        name, mime = files[path]
        self.reply((HERE/name).read_bytes(), mime)

    def do_POST(self):
        if (self.headers.get("Host") != HOST or self.headers.get("Origin") != "http://"+HOST
                or self.headers.get("Content-Type") != "application/json" or self.headers.get("X-IP") != "review"):
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 500000:
                raise ValueError()
            result = action(self.path[1:], json.loads(self.rfile.read(size)))
        except h.Error as e:
            return self.reply({"error":str(e)},code=409)
        except Exception:
            return self.reply({"error":"Unable to process this day. Check the draft, configuration and any receipts."},code=400)
        self.reply(result)


if __name__ == "__main__":
    setup = sys.argv[1:] == ["setup"]
    try:
        connect(setup, sys.argv[1:2] in (["week"], ["save"]))
    except h.Error as exc:
        sys.exit(str(exc))
    if len(sys.argv)>1 and not setup:
        op, day = sys.argv[1:]
        if op not in ("pull","week","save"):
            sys.exit("Use week, pull or save with YYYY-MM-DD.")
        data = json.load(sys.stdin) if op=="save" else {}
        print(json.dumps(action(op,dict(data,date=day)),indent=2))
    else:
        print("IP Harvest Entry: http://"+HOST+"/", flush=True)
        ThreadingHTTPServer(("127.0.0.1",8741),Handler).serve_forever()
