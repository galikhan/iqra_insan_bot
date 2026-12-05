# Нормативы (normativy-ruslan.web.app): data access guide for Claude

This README tells Claude (or any agent) how to read the data behind the **«Челендж / Нормативы»** app: the list of users, the list of normatives, and analytics such as "which normatives has each user done today".

> The schema below was reverse-engineered from the app's front-end bundle (`/assets/index-*.js`). Confirm it against a real document before you rely on it (see **Verify first**).

---

## 1. Backend at a glance

| Item | Value |
|---|---|
| Hosting | Firebase Hosting: `https://normativy-ruslan.web.app` |
| Firebase project | `chetele-bzh` |
| Database | Cloud Firestore, `(default)` database |
| Main collection | `marks_ruslan`: one document per **user × day** |
| Other collection | `push_tokens`: FCM tokens for notifications (not needed for analytics) |
| Auth | The front end does not sign users in. Users pick their name in the UI ("сменить") |
| Users list | **Hard-coded in the front end** (no `users` collection) |
| Normatives list | **Hard-coded in the front end** (no `normatives` collection) |
| Local cache | browser `localStorage` keys `normativy-ruslan:v1:checks`, `normativy-ruslan:v1:counts` |

---

## 2. Users (members)

There is no users collection. The members are a constant in the app:

```json
["Галихан", "Бакдаулет", "Рауан", "Руслан", "Ернат", "Акберген"]
```

In Firestore, a user appears only as the `member` field of their `marks_ruslan` documents. To list "active" users from data, take the distinct `member` values.

---

## 3. Normatives

Also a front-end constant. `key` is what appears in Firestore.

| key | Label | Required | Period | Counter (`min`) |
|---|---|---|---|---|
| `quran` | Коран — 5 бет | ✅ | daily | — (checkbox) |
| `istighfar` | Истигфар — 100 раз | ✅ | daily | 100 |
| `salawat` | Салават — 100 раз | ✅ | daily | 100 |
| `asma` | Аллах коркем есими | ✅ | daily | 100 |
| `kitap` | Китап — 5 бет | ❌ optional | daily | — |
| `tahajjud` | Тахаджуд — 1 раз в неделю | ✅ | **weekly** | — |
| `oraza` | Ораза — 1 раз в неделю | ❌ optional | **weekly** | — |

Derived groups used by the app:

- **Required daily:** `quran, istighfar, salawat, asma` (4). This is the "x/4" in the group view.
- **Required weekly:** `tahajjud`
- **Counter normatives:** `istighfar, salawat, asma` (counts are clamped to 0…10 000)

**Fine (штраф):** the UI shows a fine per day *"если не выполнены все обязательные (после 00:00)"*, i.e. a day is fined when not all 4 required daily normatives are done by midnight. The UI showed 1 000 ₸ for one missed day. Treat 1 000 ₸/day as observed, not confirmed.

---

## 4. Document schema: `marks_ruslan/{docId}`

```jsonc
{
  "day": "2026-12-05",          // YYYY-MM-DD, local date (Asia/Almaty)
  "member": "Галихан",          // one of the names in section 2
  "items": {                    // checkbox state per normative key
    "quran": true,
    "kitap": false,
    "tahajjud": true
  },
  "counts": {                   // counter normatives only
    "istighfar": 100,
    "salawat": 100,
    "asma": 37
  },
  "updatedAt": "<timestamp>"    // written with setDoc(..., {merge: true})
}
```

- **docId** is likely `${day}_${member}` (e.g. `2026-12-05_Галихан`). Don't rely on it: always query by the `day` / `member` fields.
- Any key may be missing. Missing means not done.
- The app listens to the whole collection with `onSnapshot`, so it's small enough to read in full.

### "Is normative X done?" (the app's exact rule)

```text
done(doc, key) =
    doc.items[key] == true
 OR (key has min AND count(doc, key) >= min)

count(doc, key) =
    doc.counts[key]            if it is a number > 0
    else (doc.items[key] ? min : 0)   // ticked checkbox counts as full
```

Weekly normatives (`tahajjud`, `oraza`) count as done for the **week** if any day of that week has them done. Weeks are assumed to run Mon–Sun; confirm this in the UI if it matters.

---

## 5. How to fetch the data

Pick whichever access you have. The Admin SDK (service account) is the reliable option. It ignores security rules.

### 5a. Python, Firebase Admin SDK (recommended)

```bash
pip install firebase-admin
# service account JSON: Firebase Console → Project settings → Service accounts → Generate key
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/chetele-bzh-sa.json
```

```python
import firebase_admin
from firebase_admin import firestore
from datetime import datetime
from zoneinfo import ZoneInfo

firebase_admin.initialize_app(options={"projectId": "chetele-bzh"})
db = firestore.client()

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
REQUIRED_DAILY = [n["key"] for n in NORMATIVES if n["required"] and not n.get("weekly")]

def count(doc, key):
    n = BY_KEY[key]
    c = (doc.get("counts") or {}).get(key)
    if isinstance(c, (int, float)) and c > 0:
        return c
    return n.get("min", 0) if (doc.get("items") or {}).get(key) else 0

def is_done(doc, key):
    if (doc.get("items") or {}).get(key):
        return True
    n = BY_KEY[key]
    return "min" in n and count(doc, key) >= n["min"]

def today():
    return datetime.now(ZoneInfo("Asia/Almaty")).strftime("%Y-%m-%d")

# --- list of users that have data ---
def users_with_data():
    return sorted({d.to_dict().get("member") for d in db.collection("marks_ruslan").stream()})

# --- all marks for one day ---
def marks_for_day(day):
    q = db.collection("marks_ruslan").where("day", "==", day)
    return {d.to_dict()["member"]: d.to_dict() for d in q.stream()}

# --- analytics: what each user has done today ---
def done_today(day=None):
    day = day or today()
    marks = marks_for_day(day)
    report = []
    for m in MEMBERS:
        doc = marks.get(m, {})
        done = [k for k in BY_KEY if not BY_KEY[k].get("weekly") and is_done(doc, k)]
        req_done = [k for k in REQUIRED_DAILY if k in done]
        report.append({
            "member": m,
            "done": done,
            "missing_required": [k for k in REQUIRED_DAILY if k not in done],
            "required_score": f"{len(req_done)}/{len(REQUIRED_DAILY)}",
            "counts": {k: count(doc, k) for k in ("istighfar", "salawat", "asma")},
            "complete": len(req_done) == len(REQUIRED_DAILY),
        })
    return report

if __name__ == "__main__":
    for row in done_today():
        print(row)
```

### 5b. Node.js, Firebase Admin SDK

```js
// npm i firebase-admin
import { initializeApp, applicationDefault } from "firebase-admin/app";
import { getFirestore } from "firebase-admin/firestore";

initializeApp({ credential: applicationDefault(), projectId: "chetele-bzh" });
const db = getFirestore();

const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Almaty" }).format(new Date()); // YYYY-MM-DD
const snap = await db.collection("marks_ruslan").where("day", "==", day).get();
snap.forEach(d => console.log(d.id, d.data()));
```

### 5c. Firestore REST API (no SDK)

Base URL:

```
https://firestore.googleapis.com/v1/projects/chetele-bzh/databases/(default)/documents
```

List everything (paginate with `pageToken`):

```bash
curl -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://firestore.googleapis.com/v1/projects/chetele-bzh/databases/(default)/documents/marks_ruslan?pageSize=300"
```

Query one day:

```bash
curl -X POST -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "Content-Type: application/json" \
  "https://firestore.googleapis.com/v1/projects/chetele-bzh/databases/(default)/documents:runQuery" \
  -d '{
    "structuredQuery": {
      "from": [{"collectionId": "marks_ruslan"}],
      "where": {"fieldFilter": {
        "field": {"fieldPath": "day"}, "op": "EQUAL",
        "value": {"stringValue": "2026-12-05"}}}
    }
  }'
```

REST responses wrap values in type objects (`{"stringValue": ...}`, `{"booleanValue": ...}`, `{"integerValue": "100"}`, `{"mapValue": {"fields": {...}}}`). Unwrap them before applying the rules in section 4.

---

## 6. Ready-made analytics recipes

| Question | How |
|---|---|
| Who completed all required today? | `done_today()` → filter `complete == True` |
| What's missing for user X today? | `done_today()` → `missing_required` for X |
| Counter progress (Истигфар / Салават / Асма) | `counts` in the `done_today()` row |
| Did X do Тахаджуд this week? | query X's docs with `day` in the current Mon–Sun range → any `is_done(doc, "tahajjud")` |
| Fines per user for a period | for each user × day in range: if not all `REQUIRED_DAILY` done → +1 000 ₸ (only for finished days, i.e. before today) |
| Streak | count consecutive past days where the user's required score is 4/4 |
| Group leaderboard | sum of done normatives (or 4/4 days) per member over a range |

Note: a day with **no document** for a member means 0/4 (nothing done).

---

## 7. Verify first (checklist for Claude)

1. Read 2–3 documents from `marks_ruslan` and confirm the fields `day`, `member`, `items`, `counts`, `updatedAt` and the docId format.
2. Compare one user's `done_today()` result with the group view in the app ("Сегодня" tab, x/4 per person).
3. If a normative or member exists in data but not in the constants above, the front end has changed. Re-check the bundle (`key:"…"`, `label:"…"` literals near the string `marks_ruslan`).
4. Treat the data as read-only. Never write to `marks_ruslan` from analytics code. The app uses `setDoc(..., {merge: true})` and the live UI will reflect any change immediately.
