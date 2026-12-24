#!/usr/bin/env python3
"""Small Harvest client. Reads by default; submission requires a reviewed digest."""
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo


class Error(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward authorization to a redirect target.


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, value, exclusive=False):
    path = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    with os.fdopen(os.open(path, flags, 0o600), "w") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise Error("Use same-day HH:MM clock times (00:00 through 23:59).")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def api_minutes(value):
    if not value:
        return None
    for fmt in ("%I:%M%p", "%H:%M", "%H:%M:%S"):
        try:
            t = datetime.strptime(value.replace(" ", "").upper(), fmt)
            return t.hour * 60 + t.minute
        except ValueError:
            continue
    return None


def previous_day(today):
    if today.weekday() >= 5:
        return None
    return today - timedelta(days=3 if today.weekday() == 0 else 1)


class Client:
    def __init__(self, account_id, token=None):
        self.account_id = str(account_id)
        self.token = token or os.environ.get("HARVEST_PAT")
        if not self.account_id.isdigit() or not self.token:
            raise Error("Set a numeric account ID and provide HARVEST_PAT privately in this process environment.")
        self.opener = build_opener(NoRedirect())

    def request(self, path, payload=None):
        # This client exposes only the endpoints needed for this user's timesheet.
        if not re.fullmatch(r"/(users/me|users/me/project_assignments|company|time_entries(?:/\d+)?)(?:\?[^\s]*)?", path):
            raise Error("Unsupported API path.")
        if payload is not None and path != "/time_entries":
            raise Error("Only creation of reviewed time entries is supported.")
        req = Request("https://api.harvestapp.com/v2" + path,
                      data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Authorization": "Bearer " + self.token,
                               "Harvest-Account-ID": self.account_id,
                               "User-Agent": "harvest-timekeep/1.0",
                               "Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=30) as response:
                return json.load(response)
        except HTTPError as exc:
            raise Error(f"Harvest HTTP {exc.code}. No response body or credential logged.") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise Error("Harvest response unavailable or unreadable. A POST may have succeeded; reconcile before retrying.") from None

    def pages(self, path, key, params=None):
        result, page, seen = [], 1, set()
        while page is not None:
            if not isinstance(page, int) or page in seen:
                raise Error("Unexpected pagination; refusing a partial result.")
            seen.add(page)
            data = self.request(path + "?" + urlencode({**(params or {}), "per_page": 2000, "page": page}))
            result.extend(data[key])
            page = data.get("next_page")
        return result

    def assignments(self):
        rows = self.pages("/users/me/project_assignments", "project_assignments")
        return [{"client": p["client"]["name"], "project": p["project"]["name"],
                 "project_id": p["project"]["id"], "task": t["task"]["name"],
                 "task_id": t["task"]["id"]}
                for p in rows if p.get("is_active")
                for t in p["task_assignments"] if t.get("is_active")]

    def entries(self, day, user_id):
        date.fromisoformat(day)
        return self.pages("/time_entries", "time_entries", {"user_id": user_id, "from": day, "to": day})


def validate(draft, config, user, assignments):
    day = date.fromisoformat(draft["date"])
    if day.isoformat() != draft["date"]:
        raise Error("Date must be YYYY-MM-DD.")
    if str(draft["account_id"]) != str(config["account_id"]) or draft["user_id"] != user["id"]:
        raise Error("Draft account/user does not match the authenticated account/user.")
    if draft["timezone"] != config["timezone"]:
        raise Error("Draft timezone differs from configuration.")
    ZoneInfo(draft["timezone"])
    if draft.get("unresolved") != []:
        raise Error("Resolve all draft questions before preparing a submission.")
    if not isinstance(draft["entries"], list):
        raise Error("Entries must be a list.")
    pairs = {(a["project_id"], a["task_id"]) for a in assignments}
    last_end, total = -1, 0
    for row in sorted(draft["entries"], key=lambda e: e["start"]):
        start, end = minutes(row["start"]), minutes(row["end"])
        if end <= start or start < last_end:
            raise Error("Entries overlap, have zero duration, or cross midnight.")
        last_end = end
        if (row["project_id"], row["task_id"]) not in pairs:
            raise Error("Project/task is not an active assignment for this user.")
        if not isinstance(row["notes"], str) or not row["notes"].strip() or not row.get("evidence"):
            raise Error("Each row needs a note and separate review evidence.")
        for term in config.get("excluded_terms", []):
            if term.casefold() in (row["notes"] + " " + row["evidence"]).casefold():
                raise Error("An entry matches a configured exclusion.")
        total += end - start
    return total / 60


def check_existing(draft, existing):
    for old in existing:
        if old["user"]["id"] != draft["user_id"] or old["spent_date"] != draft["date"]:
            raise Error("Harvest returned an unexpected user/date; stopping.")
        a, b = api_minutes(old.get("started_time")), api_minutes(old.get("ended_time"))
        for row in draft["entries"]:
            if a is None or b is None or b <= a or old.get("is_running"):
                raise Error("Existing day has entries without usable clock bounds; review manually before adding time.")
            start, end = minutes(row["start"]), minutes(row["end"])
            same = (old["project"]["id"] == row["project_id"] and old["task"]["id"] == row["task_id"]
                    and old.get("notes") == row["notes"] and abs(old["hours"] - (end - start) / 60) < 0.006)
            if same or max(a, start) < min(b, end):
                raise Error("Existing entry overlaps or matches a proposed entry. Reconcile before submitting.")


def payloads(draft, timestamp_mode):
    result = []
    for row in draft["entries"]:
        item = {"spent_date": draft["date"], "user_id": draft["user_id"],
                "project_id": row["project_id"], "task_id": row["task_id"], "notes": row["notes"]}
        if timestamp_mode:
            item.update(started_time=row["start"], ended_time=row["end"])
        else:
            item["hours"] = round((minutes(row["end"]) - minutes(row["start"])) / 60, 4)
        result.append(item)
    return result


def verify(record, row, draft, timestamp_mode):
    expected_hours = (minutes(row["end"]) - minutes(row["start"])) / 60
    matches = (record["spent_date"] == draft["date"] and record["user"]["id"] == draft["user_id"]
               and record["project"]["id"] == row["project_id"] and record["task"]["id"] == row["task_id"]
               and record.get("notes") == row["notes"] and record.get("is_running") is False
               and record["hours"] > 0 and abs(record["hours"] - expected_hours) < 0.006)
    if timestamp_mode:
        matches = matches and api_minutes(record.get("started_time")) == minutes(row["start"]) \
            and api_minutes(record.get("ended_time")) == minutes(row["end"])
    if not matches:
        raise Error("Created entry failed readback verification; stop and reconcile its known ID.")


def prepare(client, config, draft):
    user, company = client.request("/users/me"), client.request("/company")
    mode = company.get("wants_timestamp_timers")
    if not isinstance(mode, bool):
        raise Error("Harvest timer mode is unknown.")
    total = validate(draft, config, user, client.assignments())
    if mode and user.get("timezone") != draft["timezone"]:
        raise Error("Harvest user timezone differs or is missing; resolve it before clock-time submission.")
    check_existing(draft, client.entries(draft["date"], user["id"]))
    plan = {"draft": draft, "timestamp_mode": mode, "payloads": payloads(draft, mode)}
    return {"sha256": digest(plan), "total_hours": total, **plan}


def submit(client, config, draft, state, approved, foreground):
    if not foreground or not approved:
        raise Error("Submission requires checked foreground approval of the exact prepared digest.")
    plan = prepare(client, config, draft)
    if approved != plan["sha256"]:
        raise Error("Draft or timer mode changed since approval.")
    receipt_path = state / "receipts" / f"{draft['date']}.json"
    receipt_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    receipt = {"date": draft["date"], "account_id": config["account_id"], "user_id": draft["user_id"],
               "sha256": approved, "status": "started", "entries": []}
    try:
        write_json(receipt_path, receipt, exclusive=True)
    except FileExistsError:
        raise Error("A receipt already exists for this day. Reconcile it; no automatic resubmission.") from None
    for row, payload in zip(draft["entries"], plan["payloads"]):
        item = {"payload": payload, "status": "sending"}
        receipt["entries"].append(item)
        write_json(receipt_path, receipt)  # Durable intent before the side effect.
        created = client.request("/time_entries", payload)
        item.update(id=created["id"], status="created_unverified")
        write_json(receipt_path, receipt)
        record = client.request(f"/time_entries/{created['id']}")
        verify(record, row, draft, plan["timestamp_mode"])
        item.update(status="verified", hours=record["hours"])
        write_json(receipt_path, receipt)
    receipt.update(status="verified", total_hours=plan["total_hours"])
    write_json(receipt_path, receipt)
    return {"status": "verified", "count": len(receipt["entries"]),
            "total_hours": receipt["total_hours"], "receipt": str(receipt_path)}
