"""Read-only client for the external «Нормативы» app (Firestore project chetele-bzh).

See README_normatives_api.md. The collection is publicly readable, so we use the
Firestore REST API without credentials. Never write to it.
"""
from datetime import date, timedelta
from typing import Dict, List

import httpx

BASE = "https://firestore.googleapis.com/v1/projects/chetele-bzh/databases/(default)/documents"
COLLECTION = "marks_ruslan"
TIMEOUT = 15

MEMBERS = ["Галихан", "Бакдаулет", "Рауан", "Руслан", "Ернат", "Акберген"]
NORMATIVES = [
    {"key": "quran",     "label": "Коран — 5 бет",             "required": True},
    {"key": "istighfar", "label": "Истигфар — 100 раз",        "required": True, "min": 100},
    {"key": "salawat",   "label": "Салават — 100 раз",         "required": True, "min": 100},
    {"key": "asma",      "label": "Аллах коркем есими",        "required": True, "min": 100},
    {"key": "kitap",     "label": "Китап — 5 бет",             "required": False},
    {"key": "tahajjud",  "label": "Тахаджуд — 1 раз в неделю", "required": True,  "weekly": True},
    {"key": "oraza",     "label": "Ораза — 1 раз в неделю",    "required": False, "weekly": True},
]
BY_KEY = {n["key"]: n for n in NORMATIVES}
DAILY = [n["key"] for n in NORMATIVES if not n.get("weekly")]
WEEKLY = [n["key"] for n in NORMATIVES if n.get("weekly")]
REQUIRED_DAILY = [k for k in DAILY if BY_KEY[k]["required"]]


# ---------- REST helpers ----------

def _unwrap(v: dict):
    """Firestore REST typed value -> plain Python."""
    if "mapValue" in v:
        return {k: _unwrap(x) for k, x in (v["mapValue"].get("fields") or {}).items()}
    if "arrayValue" in v:
        return [_unwrap(x) for x in v["arrayValue"].get("values", [])]
    if "integerValue" in v:
        return int(v["integerValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "nullValue" in v:
        return None
    for key in ("stringValue", "booleanValue", "timestampValue"):
        if key in v:
            return v[key]
    return None


def _doc(raw: dict) -> dict:
    return {k: _unwrap(v) for k, v in (raw.get("fields") or {}).items()}


def _str_filter(field: str, op: str, value: str) -> dict:
    return {"fieldFilter": {"field": {"fieldPath": field}, "op": op, "value": {"stringValue": value}}}


def _query(where: dict) -> List[dict]:
    body = {"structuredQuery": {"from": [{"collectionId": COLLECTION}], "where": where}}
    r = httpx.post(f"{BASE}:runQuery", json=body, timeout=TIMEOUT)
    r.raise_for_status()
    return [_doc(x["document"]) for x in r.json() if "document" in x]


def marks_between(start: str, end: str) -> List[dict]:
    """All docs with start <= day <= end (YYYY-MM-DD)."""
    return _query({"compositeFilter": {"op": "AND", "filters": [
        _str_filter("day", "GREATER_THAN_OR_EQUAL", start),
        _str_filter("day", "LESS_THAN_OR_EQUAL", end),
    ]}})


def all_members() -> List[str]:
    """Hard-coded members plus any other names that appear in the data."""
    names, token = set(), None
    while True:
        params = {"pageSize": 300, "mask.fieldPaths": "member"}
        if token:
            params["pageToken"] = token
        r = httpx.get(f"{BASE}/{COLLECTION}", params=params, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        names |= {_doc(d).get("member") for d in data.get("documents", [])}
        token = data.get("nextPageToken")
        if not token:
            break
    extra = sorted(n for n in names if n and n not in MEMBERS)
    return MEMBERS + extra


# ---------- rules (README section 4) ----------

def count(doc: dict, key: str) -> int:
    n = BY_KEY[key]
    c = (doc.get("counts") or {}).get(key)
    if isinstance(c, (int, float)) and c > 0:
        return int(c)
    return n.get("min", 0) if (doc.get("items") or {}).get(key) else 0


def is_done(doc: dict, key: str) -> bool:
    if (doc.get("items") or {}).get(key):
        return True
    n = BY_KEY.get(key, {})
    return "min" in n and count(doc, key) >= n["min"]


def week_bounds(day: date):
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def day_report(day: date) -> List[dict]:
    """One row per member: daily normatives for `day`, weekly ones for its Mon–Sun week."""
    monday, sunday = week_bounds(day)
    docs = marks_between(monday.isoformat(), sunday.isoformat())
    day_s = day.isoformat()

    members = list(MEMBERS)
    members += sorted({d.get("member") for d in docs if d.get("member") and d.get("member") not in MEMBERS})

    rows = []
    for m in members:
        week_docs = [d for d in docs if d.get("member") == m]
        doc: Dict = next((d for d in week_docs if d.get("day") == day_s), {})
        cells = {}
        for k in DAILY:
            cells[k] = {"done": is_done(doc, k), "count": count(doc, k) if "min" in BY_KEY[k] else None}
        for k in WEEKLY:
            days = sorted(d["day"] for d in week_docs if is_done(d, k))
            cells[k] = {"done": bool(days), "count": None, "days": days}
        req = sum(cells[k]["done"] for k in REQUIRED_DAILY)
        rows.append({
            "member": m,
            "has_doc": bool(doc),
            "cells": cells,
            "required_done": req,
            "required_total": len(REQUIRED_DAILY),
            "complete": req == len(REQUIRED_DAILY),
        })
    return rows



# ---------- writing (bot -> app) ----------

def _wrap(v):
    """Plain Python -> Firestore REST typed value."""
    if isinstance(v, bool):
        return {"booleanValue": v}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    if isinstance(v, dict):
        return {"mapValue": {"fields": {k: _wrap(x) for k, x in v.items()}}}
    return {"stringValue": str(v)}


def _doc_name(day: str, member: str) -> str:
    """Existing doc for (day, member), else the app's own id format `${day}_${member}`."""
    body = {"structuredQuery": {
        "from": [{"collectionId": COLLECTION}],
        "where": {"compositeFilter": {"op": "AND", "filters": [
            _str_filter("day", "EQUAL", day), _str_filter("member", "EQUAL", member)]}},
        "limit": 1,
    }}
    r = httpx.post(f"{BASE}:runQuery", json=body, timeout=TIMEOUT)
    r.raise_for_status()
    for x in r.json():
        if "document" in x:
            return x["document"]["name"].rsplit("/", 1)[1]
    return f"{day}_{member}"


def write_marks(day: str, member: str, items: Dict[str, bool], counts: Dict[str, int]):
    """Merge-update one member's day, like the app's setDoc(..., {merge: true}):
    only the given items/counts keys change, everything else is kept."""
    import time
    from urllib.parse import quote

    fields = {"day": day, "member": member, "updatedAt": int(time.time() * 1000)}
    if items:
        fields["items"] = items
    if counts:
        fields["counts"] = {k: max(0, min(10000, v)) for k, v in counts.items()}
    mask = ["day", "member", "updatedAt"] + [f"items.{k}" for k in items] + [f"counts.{k}" for k in counts]

    doc_id = _doc_name(day, member)
    r = httpx.patch(
        f"{BASE}/{COLLECTION}/{quote(doc_id)}",
        params=[("updateMask.fieldPaths", p) for p in mask],
        json={"fields": {k: _wrap(v) for k, v in fields.items()}},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
