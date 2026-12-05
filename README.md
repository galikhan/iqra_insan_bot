# iqra_insan_bot

Telegram bot that collects daily numeric reports from users by code and sends todo reminders.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill BOT_TOKEN and ADMIN_IDS
python bot.py
```

Every user (including admins) must press **/start** once to get registered and receive notifications.

## Reporting

Send `kk:10`, `kk10`, `kk-10`, `kk_12` (several at once: `kk:10 ab5`). Only codes listed in `/codes` are accepted.

One value per code per day: a new message **replaces** today's value for that code, so users send the day's total (`kk:10` in the morning, `kk:15` after reading 5 more pages). `kk:0` deletes today's value.

## Commands

| Everyone | |
|---|---|
| `/codes` | list codes |
| `/todos` | daily todo list |
| `/today` `/week` `/month` | your sums per code |

| Admin | |
|---|---|
| `/add_code kk Description` / `/del_code kk` | manage codes |
| `/add_codes` + one `code — description` per line | add many codes at once |
| `/add_todo text` / `/del_todo 2` / `/clear_todos` | manage daily todos |
| `/set_notification_at 10:00 18:00` | reminder times (default 10:00, 18:00) |
| `/notify_now` | send reminder now |
| `/users` | registered users |
| `/set_report_group` (send inside the group) | post daily report of all users to that group |
| `/set_report_at 20:00` / `/unset_report_group` | group report time (default 20:00) / stop it |
| `/report_now` | post today's report to the group now |
| `/today all` (also week/month) | report for all users |

Week runs Wednesday–Tuesday; month starts on the 1st. Times use `TIMEZONE`.

## Web admin

Starts together with `python bot.py` (same process) at `http://ADMIN_HOST:ADMIN_PORT`, default `127.0.0.1:8000`. Set `ADMIN_HOST=0.0.0.0` to open it from outside. Login `admin` / `12345` (`ADMIN_LOGIN` / `ADMIN_PASSWORD` in `.env`). `python admin.py` still runs it alone.

- **Пайдаланушылар**: registered users. You can edit a user's name and link them to a person in the Нормативы app, or delete them together with their entries. A deleted user is registered again the next time they write to the bot. A name edited here is kept: the bot no longer overwrites it with the Telegram name.
- **Нормативтер**: for any date, what each person did in [normativy-ruslan.web.app](https://normativy-ruslan.web.app), shown next to the linked bot user. The page also lists the normatives. Weekly normatives (Тахаджуд, Ораза) count for the Mon–Sun week. Data is read-only, from the public Firestore REST API (see `README_normatives_api.md`).
- **Есеп**: the daily group report for any date, the same text the bot posts to the group.
- **Баптаулар**: reminder times and group report time. The bot picks up changes within 30 seconds. The Telegram commands `/set_notification_at` and `/set_report_at` still work too.
- **Нормативтер → mapping**: link each Нормативы normative to one of our codes. For users linked to a person in the app:
  - a mapped code sent to the bot (`kk:10`) is also written to the app for that day. Counters (Истигфар, Салават, Асма) get the number, checkbox normatives are ticked when the value reaches the mapping's "✓ =" value, and `kk:0` unticks it;
  - what they mark in the app counts in our reports (`/today`, `/week`, `/month`, group report), and per day the larger of the bot value and the app value wins.
