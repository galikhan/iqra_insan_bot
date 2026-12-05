"""Web admin panel: registered bot users + normatives from the external app.

Run: python admin.py   (then open http://localhost:8000)
Login/password come from ADMIN_LOGIN / ADMIN_PASSWORD (default admin / 12345).
"""
import hmac
import logging
import os
import secrets
from datetime import date, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template_string, request, session, url_for
from jinja2 import DictLoader

import normatives as nm
from db import DB

load_dotenv()

ADMIN_LOGIN = os.getenv("ADMIN_LOGIN", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "12345")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Almaty"))
db = DB(os.getenv("DB_PATH", "bot.db"))
log = logging.getLogger("admin")

app = Flask(__name__)
# Persist the session key so logins survive restarts.
app.secret_key = db.get_setting("admin_secret_key") or secrets.token_hex(32)
db.set_setting("admin_secret_key", app.secret_key)


def today() -> date:
    return datetime.now(TZ).date()


def login_required(view):
    @wraps(view)
    def wrapper(*a, **kw):
        if not session.get("admin"):
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapper


def safe_members():
    """External member list; falls back to the hard-coded one if the API is down."""
    try:
        return nm.all_members(), None
    except Exception as e:
        log.warning("Normatives API error: %s", e)
        return list(nm.MEMBERS), str(e)


# ---------- templates ----------

TEMPLATES = {
"base.html": """<!doctype html>
<html lang="kk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{% block title %}Admin{% endblock %} · iqra_insan_bot</title>
<style>
 :root{--bg:#f6f7f9;--card:#fff;--line:#e3e6ea;--text:#1d232b;--muted:#6b7480;--ok:#1a7f45;--okbg:#e5f5ec;--bad:#b42318;--badbg:#fdecea;--acc:#2457c5}
 *{box-sizing:border-box} body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--text)}
 header{background:var(--card);border-bottom:1px solid var(--line);padding:0 24px;display:flex;gap:24px;align-items:center;height:56px}
 header b{font-size:16px} header nav a{color:var(--muted);text-decoration:none;padding:18px 0;border-bottom:2px solid transparent}
 header nav{display:flex;gap:20px;flex:1} header nav a.on{color:var(--text);border-color:var(--acc)}
 main{max-width:1150px;margin:24px auto;padding:0 24px}
 h1{font-size:22px;margin:0 0 16px} h2{font-size:17px;margin:28px 0 10px}
 .card{background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:auto}
 table{border-collapse:collapse;width:100%} th,td{padding:9px 12px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
 th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);background:#fafbfc} tr:last-child td{border-bottom:0}
 td.c,th.c{text-align:center} .muted{color:var(--muted)} .small{font-size:13px}
 .ok{color:var(--ok);background:var(--okbg)} .bad{color:var(--bad);background:var(--badbg)}
 .pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:13px;font-weight:600}
 a{color:var(--acc)} .btn{display:inline-block;border:1px solid var(--line);background:var(--card);color:var(--text);padding:6px 12px;border-radius:7px;font:inherit;cursor:pointer;text-decoration:none}
 .btn.primary{background:var(--acc);border-color:var(--acc);color:#fff} .btn.danger{color:var(--bad);border-color:#f1b8b2}
 input,select{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:7px;background:#fff}
 form.inline{display:inline} .row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
 .field{margin-bottom:14px} .field label{display:block;font-size:13px;color:var(--muted);margin-bottom:4px} .field input,.field select{width:100%;max-width:380px}
 .flash{padding:10px 14px;border-radius:8px;margin-bottom:14px} .flash.err{background:var(--badbg);color:var(--bad)} .flash.msg{background:var(--okbg);color:var(--ok)}
 .stats{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap} .stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;min-width:150px}
 .stat b{display:block;font-size:22px}
</style></head><body>
{% if session.admin %}
<header><b>iqra_insan_bot</b><nav>
 <a href="{{ url_for('users') }}" class="{{ 'on' if active=='users' }}">Пайдаланушылар</a>
 <a href="{{ url_for('normatives_day') }}" class="{{ 'on' if active=='normatives' }}">Нормативтер</a>
</nav><form method="post" action="{{ url_for('logout') }}" class="inline"><button class="btn">Шығу</button></form></header>
{% endif %}
<main>
{% for cat, m in get_flashed_messages(with_categories=true) %}<div class="flash {{ 'err' if cat=='error' else 'msg' }}">{{ m }}</div>{% endfor %}
{% block body %}{% endblock %}
</main></body></html>""",

"login.html": """{% extends "base.html" %}{% block title %}Кіру{% endblock %}{% block body %}
<div class="card" style="max-width:360px;margin:60px auto;padding:24px">
<h1>Админ панель</h1>
<form method="post">
 <div class="field"><label>Логин</label><input name="login" autofocus required></div>
 <div class="field"><label>Құпиясөз</label><input name="password" type="password" required></div>
 <button class="btn primary">Кіру</button>
</form></div>{% endblock %}""",

"users.html": """{% extends "base.html" %}{% block title %}Пайдаланушылар{% endblock %}{% block body %}
<h1>Тіркелген пайдаланушылар ({{ users|length }})</h1>
{% if api_error %}<div class="flash err">Нормативтер API қолжетімсіз: {{ api_error }}</div>{% endif %}
<div class="card"><table>
<tr><th>Аты</th><th>Username</th><th>Telegram ID</th><th>Тіркелген</th><th>Нормативтегі адам</th><th class="c">Бүгін</th><th></th></tr>
{% for u in users %}
<tr>
 <td><b>{{ u.full_name or '—' }}</b>{% if u.id in admin_ids %} <span class="pill ok">админ</span>{% endif %}</td>
 <td>{% if u.username %}@{{ u.username }}{% else %}<span class="muted">—</span>{% endif %}</td>
 <td><code>{{ u.id }}</code></td>
 <td class="muted small">{{ u.created_at[:16].replace('T',' ') }}</td>
 <td>{% if u.ext_member %}{{ u.ext_member }}{% else %}<span class="muted">байланыстырылмаған</span>{% endif %}</td>
 <td class="c">{% set r = today_rows.get(u.ext_member) %}{% if r %}<span class="pill {{ 'ok' if r.complete else 'bad' }}">{{ r.required_done }}/{{ r.required_total }}</span>{% else %}<span class="muted">—</span>{% endif %}</td>
 <td style="text-align:right"><a class="btn" href="{{ url_for('edit_user', user_id=u.id) }}">Өзгерту</a>
  <form method="post" action="{{ url_for('delete_user', user_id=u.id) }}" class="inline"
   data-msg="{{ u.full_name or u.id }} және оның барлық жазбалары өшірілсін бе?" onsubmit="return confirm(this.dataset.msg)">
  <button class="btn danger">Өшіру</button></form></td>
</tr>
{% else %}<tr><td colspan="7" class="muted">Әзірге ешкім тіркелмеген.</td></tr>{% endfor %}
</table></div>
{% if unmapped %}<p class="muted small">Байланыстырылмаған норматив адамдары: {{ unmapped|join(', ') }}</p>{% endif %}
{% endblock %}""",

"edit_user.html": """{% extends "base.html" %}{% block title %}Өзгерту{% endblock %}{% block body %}
<p><a href="{{ url_for('users') }}">← Пайдаланушылар</a></p>
<h1>{{ u.full_name or u.id }}</h1>
{% if api_error %}<div class="flash err">Нормативтер API қолжетімсіз, тізім толық болмауы мүмкін: {{ api_error }}</div>{% endif %}
<div class="card" style="padding:20px;max-width:520px">
<form method="post">
 <div class="field"><label>Аты</label><input name="full_name" value="{{ u.full_name or '' }}" required></div>
 <div class="field"><label>Нормативтегі адам</label>
  <select name="ext_member"><option value="">— байланыстырылмаған —</option>
  {% for m in members %}<option value="{{ m }}" {{ 'selected' if m == u.ext_member }}>{{ m }}{% if taken.get(m) and taken[m] != u.id %} (қазір: {{ taken_names[m] }}){% endif %}</option>{% endfor %}
  </select></div>
 <p class="small muted">Username: {{ '@' ~ u.username if u.username else '—' }} · ID: <code>{{ u.id }}</code> · Жазбалар: {{ entries }}<br>
 Username Telegram-нан автоматты жаңарады.</p>
 <button class="btn primary">Сақтау</button>
</form></div>{% endblock %}""",

"normatives.html": """{% extends "base.html" %}{% block title %}Нормативтер{% endblock %}{% block body %}
<h1>Нормативтер · {{ day.strftime('%d.%m.%Y') }}</h1>
<form class="row" method="get">
 <a class="btn" href="?day={{ (day - one).isoformat() }}">←</a>
 <input type="date" name="day" value="{{ day.isoformat() }}" onchange="this.form.submit()">
 <a class="btn" href="?day={{ (day + one).isoformat() }}">→</a>
 <a class="btn" href="{{ url_for('normatives_day') }}">Бүгін</a>
 <span class="muted small">Апталық нормативтер: {{ monday.strftime('%d.%m') }}–{{ sunday.strftime('%d.%m') }}</span>
</form>
{% if error %}<div class="flash err">Нормативтер API қолжетімсіз: {{ error }}</div>{% else %}
<div class="stats">
 <div class="stat"><span class="muted small">Барлық міндеттіні орындады</span><b>{{ rows|selectattr('complete')|list|length }}/{{ rows|length }}</b></div>
</div>
<div class="card"><table>
<tr><th>Адам</th><th>Бот пайдаланушысы</th><th class="c">Міндетті</th>
{% for n in normatives %}<th class="c" title="{{ n.label }}">{{ n.label.split(' — ')[0] }}{% if n.weekly %}<br><span style="text-transform:none">апта</span>{% endif %}{% if not n.required %}<br><span style="text-transform:none">қосымша</span>{% endif %}</th>{% endfor %}</tr>
{% for r in rows %}
<tr>
 <td><b>{{ r.member }}</b>{% if not r.has_doc %} <span class="muted small">(жазба жоқ)</span>{% endif %}</td>
 <td>{% set bu = by_member.get(r.member) %}{% if bu %}<a href="{{ url_for('edit_user', user_id=bu.id) }}">{{ bu.full_name }}</a>{% else %}<span class="muted">—</span>{% endif %}</td>
 <td class="c"><span class="pill {{ 'ok' if r.complete else 'bad' }}">{{ r.required_done }}/{{ r.required_total }}</span></td>
 {% for n in normatives %}{% set c = r.cells[n.key] %}
 <td class="c {{ 'ok' if c.done else ('bad' if n.required else '') }}"{% if c.days %} title="{{ c.days|join(', ') }}"{% endif %}>
  {% if c.count is not none %}{{ c.count }}{% else %}{{ '✓' if c.done else '✗' }}{% endif %}</td>
 {% endfor %}
</tr>{% endfor %}
</table></div>
{% endif %}
<h2>Нормативтер тізімі</h2>
<div class="card"><table>
<tr><th>Кілт</th><th>Атауы</th><th>Міндетті</th><th>Кезең</th><th>Минимум</th></tr>
{% for n in normatives %}<tr><td><code>{{ n.key }}</code></td><td>{{ n.label }}</td><td>{{ 'иә' if n.required else 'жоқ' }}</td>
<td>{{ 'апталық' if n.weekly else 'күнделікті' }}</td><td>{{ n.min or '—' }}</td></tr>{% endfor %}
</table></div>
<p class="muted small">Дерек көзі: normativy-ruslan.web.app (тек оқу).</p>
{% endblock %}""",
}
app.jinja_loader = DictLoader(TEMPLATES)


# ---------- routes ----------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ok_login = hmac.compare_digest(request.form.get("login", ""), ADMIN_LOGIN)
        ok_pass = hmac.compare_digest(request.form.get("password", ""), ADMIN_PASSWORD)
        if ok_login and ok_pass:
            session["admin"] = True
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("users"))
        flash("Логин немесе құпиясөз қате.", "error")
    return render_template_string('{% extends "login.html" %}')


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return redirect(url_for("users"))


@app.route("/users")
@login_required
def users():
    all_users = db.list_users_full()
    api_error, today_rows = None, {}
    try:
        today_rows = {r["member"]: r for r in nm.day_report(today())}
    except Exception as e:
        api_error = str(e)
    mapped = {u["ext_member"] for u in all_users if u["ext_member"]}
    unmapped = [m for m in (today_rows or nm.MEMBERS) if m not in mapped]
    return render_template_string(
        '{% extends "users.html" %}', active="users", users=all_users, admin_ids=ADMIN_IDS,
        today_rows=today_rows, unmapped=unmapped, api_error=api_error,
    )


@app.route("/users/<int:user_id>", methods=["GET", "POST"])
@login_required
def edit_user(user_id):
    u = db.get_user(user_id)
    if not u:
        abort(404)
    members, api_error = safe_members()
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        member = request.form.get("ext_member", "").strip() or None
        if not name:
            flash("Аты бос болмауы керек.", "error")
        elif member and member not in members:
            flash("Мұндай адам нормативтерде жоқ.", "error")
        else:
            db.update_user(user_id, name, member)
            flash(f"{name} сақталды.", "msg")
            return redirect(url_for("users"))
    all_users = db.list_users_full()
    taken = {x["ext_member"]: x["id"] for x in all_users if x["ext_member"]}
    taken_names = {x["ext_member"]: x["full_name"] for x in all_users if x["ext_member"]}
    if u["ext_member"] and u["ext_member"] not in members:
        members.append(u["ext_member"])
    return render_template_string(
        '{% extends "edit_user.html" %}', active="users", u=u, members=members, taken=taken,
        taken_names=taken_names, entries=db.entry_count(user_id), api_error=api_error,
    )


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
def delete_user(user_id):
    u = db.get_user(user_id)
    if not u:
        abort(404)
    db.delete_user(user_id)
    flash(f"{u['full_name'] or user_id} өшірілді.", "msg")
    return redirect(url_for("users"))


@app.route("/normatives")
@login_required
def normatives_day():
    try:
        day = date.fromisoformat(request.args.get("day", "")) if request.args.get("day") else today()
    except ValueError:
        day = today()
    rows, error = [], None
    try:
        rows = nm.day_report(day)
    except Exception as e:
        error = str(e)
    by_member = {u["ext_member"]: u for u in db.list_users_full() if u["ext_member"]}
    monday, sunday = nm.week_bounds(day)
    return render_template_string(
        '{% extends "normatives.html" %}', active="normatives", day=day, one=timedelta(days=1),
        monday=monday, sunday=sunday, rows=rows, error=error, normatives=nm.NORMATIVES, by_member=by_member,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(host=os.getenv("ADMIN_HOST", "127.0.0.1"), port=int(os.getenv("ADMIN_PORT", "8000")))
