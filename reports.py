"""Shared by bot.py and admin.py: the group report text and time parsing."""
import html
import logging
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import normatives as nm
from db import DB

log = logging.getLogger("reports")

TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")
DEFAULT_GROUP_REPORT_TIME = "20:00"


def esc(s: str) -> str:
    return html.escape(s or "")


def parse_time(s: str) -> Optional[str]:
    """'9:30' / '09.30' -> '09:30'; None if invalid."""
    m = TIME_RE.match(s.strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def fmt_sums(items: List[Tuple[str, int]]) -> str:
    return " · ".join(f"{esc(code)} {total}" for code, total in items)


def ext_value(doc: dict, key: str, done_value: Optional[int]) -> int:
    """Value an external normative contributes to its mapped code."""
    if key not in nm.BY_KEY:
        return 0
    if "min" in nm.BY_KEY[key]:  # counters map 1:1
        return nm.count(doc, key)
    return (done_value or 1) if nm.is_done(doc, key) else 0


def merged_sums(db: DB, since: datetime, until: datetime, user_id: Optional[int] = None) -> Dict[int, Dict[str, int]]:
    """{user_id: {code: total}} over [since, until). Per user, code and day the larger of
    the bot entry and the mapped Нормативы value counts. Blocking (HTTP): call from a thread."""
    per_day = {(u, c, d): v for u, c, d, v in db.daily_values(since, until, user_id)}

    mapping = db.get_norm_map()
    members = db.ext_member_users()
    if user_id is not None:
        members = {m: u for m, u in members.items() if u == user_id}
    if mapping and members:
        try:
            docs = nm.marks_between(since.date().isoformat(), (until - timedelta(seconds=1)).date().isoformat())
        except Exception as e:  # app down: report bot data only
            log.warning("Normatives API error, reporting bot data only: %s", e)
            docs = []
        ext = {}
        for d in docs:
            uid = members.get(d.get("member"))
            if uid is None:
                continue
            for key, (code, done_value) in mapping.items():
                v = ext_value(d, key, done_value)
                if v > 0:
                    k = (uid, code, d.get("day"))
                    ext[k] = ext.get(k, 0) + v  # several normatives -> one code: add up
        for k, v in ext.items():
            per_day[k] = max(per_day.get(k, 0), v)

    result: Dict[int, Dict[str, int]] = {}
    for (uid, code, _), v in per_day.items():
        if v:
            codes = result.setdefault(uid, {})
            codes[code] = codes.get(code, 0) + v
    return result


def push_to_app(db: DB, user_id: int, day: str, values: List[Tuple[str, int]]) -> Optional[List[str]]:
    """Write the user's mapped codes for `day` to the Нормативы app.
    Returns labels of written normatives, or None if nothing is mapped. Raises on HTTP errors.
    Blocking (HTTP): call from a thread."""
    u = db.get_user(user_id)
    if not u or not u["ext_member"]:
        return None
    by_code: Dict[str, List[Tuple[str, Optional[int]]]] = {}
    for key, (code, done_value) in db.get_norm_map().items():
        if key in nm.BY_KEY:
            by_code.setdefault(code, []).append((key, done_value))

    items, counts, labels = {}, {}, []
    for code, value in values:
        for key, done_value in by_code.get(code, []):
            n = nm.BY_KEY[key]
            if "min" in n:
                counts[key] = value
                items[key] = value >= n["min"]
            else:
                items[key] = value >= (done_value or 1)
            labels.append(n["label"].split(" — ")[0])
    if not items:
        return None
    nm.write_marks(day, u["ext_member"], items, counts)
    return labels


def build_report(db: DB, since: datetime, until: datetime, header: str) -> str:
    """Compact Telegram-HTML report: one line per user, who reported and who didn't.
    Covers [since, until), bot entries merged with mapped Нормативы values. Blocking (HTTP)."""
    users = db.all_users()  # (id, chat_id, full_name)
    created = {uid: c for uid, c in db.user_created_at()}
    users = [u for u in users if created.get(u[0], "") < until.isoformat()]  # registered after: skip

    sums = merged_sums(db, since, until)
    per_user = {uid: sorted(codes.items()) for uid, codes in sums.items()}
    totals: Dict[str, int] = {}
    for codes in sums.values():
        for code, total in codes.items():
            totals[code] = totals.get(code, 0) + total
    names = {uid: name or str(uid) for uid, _, name in users}
    done = sorted((u for u in per_user if u in names), key=lambda u: names[u].lower())
    missing = sorted((u for u in names if u not in per_user), key=lambda u: names[u].lower())

    lines = [header, f"\n✅ <b>Есеп берді ({len(done)}/{len(names)})</b>"]
    lines += [f"{esc(names[u])}: {fmt_sums(per_user[u])}" for u in done] or ["—"]
    if missing:
        lines.append(f"\n❌ <b>Есеп бермеді ({len(missing)})</b>")
        lines.append(", ".join(esc(names[u]) for u in missing))
    if totals:
        lines.append(f"\nΣ {fmt_sums(sorted(totals.items()))}")
    return "\n".join(lines)
