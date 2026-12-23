import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
import urllib.request
import urllib.error

# ====== SETTINGS ======
def env(*names, default=""):
    for n in names:
        v = os.environ.get(n)
        if v and v.strip():
            return v.strip()
    return default


# All secrets and deployment-specific values must be set as environment variables.
# TELEGRAM_BOT_TOKEN is checked first because many hosting providers expose this name.
TOKEN = env("TELEGRAM_BOT_TOKEN", "BOT_TOKEN", "TELEGRAM_TOKEN", "TOKEN")
OWNER_RAW = env("OWNER_ID", "OWNER", default="1360855756")
try:
    OWNER = int(OWNER_RAW)ش
except (TypeError, ValueError):
    raise SystemExit("ERROR: OWNER_ID must be a numeric Telegram user ID.")
CHANNEL = env("CHANNEL", default="@omidaw")
# Proxy (only if Telegram is blocked and your VPN is a proxy-type app).
# Leave empty "" if your VPN works for the whole system.
# Example: PROXY=http://127.0.0.1:10809  (environment variable) or edit the default here.
PROXY = env("PROXY", default="")
# Folder for this bot's data files (the mother bot gives every child bot its own folder)
DATA_DIR = env("DATA_DIR", default=os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
# ======================

API = f"https://api.telegram.org/bot{TOKEN}" if TOKEN else ""


def load_json(path, default):
    """Load a data file safely; keep the original file if it is malformed."""
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, type(default)) else default
    except (OSError, json.JSONDecodeError) as exc:
        print(f"WARNING: Could not read {os.path.basename(path)}: {exc}", flush=True)
        return default


def save_json(path, value):
    """Atomic JSON write to reduce corruption if the host restarts mid-write."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


DB = os.path.join(DATA_DIR, "panel_drafts.json")
drafts = load_json(DB, {})
SETTINGS = os.path.join(DATA_DIR, "panel_settings.json")
settings_owner = load_json(SETTINGS, {})
POSTS = os.path.join(DATA_DIR, "channel_posts.json")
posts_owner = load_json(POSTS, {})
AR_CHOICES = ["👍", "🔥", "🎉", "💯", "😍", "🤩", "👏", "🏆"]
ADMINS = os.path.join(DATA_DIR, "panel_admins.json")
USERS = load_json(ADMINS, {})

# ---- who is acting? The owner, or an approved admin (each has own settings/posts/state)
CTX = {"uid": OWNER}
states = {}
uis = {}


def acting():
    return CTX["uid"]


def is_owner():
    return CTX["uid"] == OWNER


class ctx:
    """with ctx(user_id): everything inside runs on behalf of that user."""

    def __init__(self, uid):
        self.uid = uid

    def __enter__(self):
        self.prev = CTX["uid"]
        CTX["uid"] = self.uid

    def __exit__(self, *a):
        CTX["uid"] = self.prev


class Proxy:
    """dict-like object that always points at the acting user's own data."""

    def __init__(self, getter):
        self._g = getter

    def get(self, k, d=None):
        return self._g().get(k, d)

    def __getitem__(self, k):
        return self._g()[k]

    def __setitem__(self, k, v):
        self._g()[k] = v

    def __delitem__(self, k):
        del self._g()[k]

    def __contains__(self, k):
        return k in self._g()

    def __iter__(self):
        return iter(self._g())

    def __len__(self):
        return len(self._g())

    def keys(self):
        return self._g().keys()

    def values(self):
        return self._g().values()

    def items(self):
        return self._g().items()

    def pop(self, *a):
        return self._g().pop(*a)

    def setdefault(self, k, d=None):
        return self._g().setdefault(k, d)

    def update(self, *a, **kw):
        return self._g().update(*a, **kw)

    def clear(self):
        return self._g().clear()


def _rec():
    return USERS.setdefault(str(acting()), {})


settings = Proxy(lambda: settings_owner if is_owner() else _rec().setdefault("settings", {}))
posts = Proxy(lambda: posts_owner if is_owner() else _rec().setdefault("posts", {}))
state = Proxy(lambda: states.setdefault(acting(), {}))
ui = Proxy(lambda: uis.setdefault(acting(), {"panel": None}))


def chan():
    """The channel of the acting user."""
    return CHANNEL if is_owner() else str(_rec().get("channel", ""))


def dchat(d):
    """Chat (user) a draft belongs to."""
    return d.get("owner", OWNER)


def def_sig():
    c = chan()
    return c[1:] if c.startswith("@") else "channel"


PERMS = [("post", "📝 ساخت و انتشار پست"), ("buttons", "🔘 دکمه‌ها (لینک و پاپ‌آپ)"),
         ("vote", "👍 دکمه‌ی لایک/رأی"), ("sig", "✍️ امضا"), ("sched", "⏰ صف و زمان‌بندی"),
         ("manual", "📥 دکمه روی پست‌های دستی کانال"), ("stats", "📊 آمار ریکشن"),
         ("settings", "⚙️ تنظیمات شخصی")]
DEFAULT_PERMS = {"post": True, "buttons": True, "vote": True, "sig": True, "stats": True,
                 "sched": False, "manual": False, "settings": False}


def can(perm):
    if is_owner():
        return True
    r = USERS.get(str(acting()), {})
    if r.get("status") != "active":
        return False
    if perm == "btn":
        return can("buttons") or can("vote")
    return bool(r.get("perms", {}).get(perm))


def is_active_admin(uid):
    return USERS.get(str(uid), {}).get("status") == "active"


def active_users():
    return [OWNER] + [int(u) for u, r in USERS.items() if r.get("status") == "active"]


def log_act(text):
    """Activity log of an admin (the owner can read it)."""
    if is_owner():
        return
    r = _rec()
    r.setdefault("log", []).append([time.time(), text])
    del r["log"][:-200]
    save_users()

COLORS = {"primary": "🔵 آبی", "success": "🟢 سبز", "danger": "🔴 قرمز", "none": "⚪ بدون رنگ"}


# ---------------------------------------------------------------- helpers
def save():
    save_json(DB, drafts)


if PROXY:
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
else:
    opener = urllib.request.build_opener()   # uses the Windows system proxy if one is set


def save_users():
    save_json(ADMINS, USERS)


def save_settings():
    if is_owner():
        save_json(SETTINGS, settings_owner)
    else:
        save_users()


def save_posts():
    for k in sorted(posts, key=int)[:-300]:   # keep only the last 300 posts
        del posts[k]
    if is_owner():
        save_json(POSTS, posts_owner)
    else:
        save_users()


def snippet(m):
    t = m.get("text") or m.get("caption") or ""
    if t:
        return t.replace("\n", " ")[:40]
    if "audio" in m:
        a = m["audio"]
        return "🎵 " + (a.get("title") or a.get("file_name") or "آهنگ")[:35]
    for k, label in (("photo", "🖼 عکس"), ("video", "🎬 ویدیو"), ("voice", "🎙 ویس"),
                     ("document", "📎 فایل"), ("animation", "GIF")):
        if k in m:
            return label
    return "پست"


def post_link(mid):
    if chan().startswith("@"):
        return f"https://t.me/{chan()[1:]}/{mid}"
    return ""


def call(method, **data):
    if not TOKEN:
        return {"ok": False, "description": "Bot token is not configured (TELEGRAM_BOT_TOKEN)."}
    for k in ("chat_id", "from_chat_id"):
        if isinstance(data.get(k), str) and re.fullmatch(r"-?\d+", data[k]):
            data[k] = int(data[k])
    req = urllib.request.Request(
        f"{API}/{method}",
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with opener.open(req, timeout=70) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"ok": False, "description": str(e)}
    except Exception as e:
        return {"ok": False, "description": str(e)}


def err(r):
    return str(r.get("description", "unknown error"))


def B(text, data):
    return {"text": text, "callback_data": data}


def kb(*rows):
    return {"inline_keyboard": [list(r) for r in rows]}


def find(did, bid):
    d = drafts.get(did)
    if not d:
        return None
    for row in d["rows"]:
        for b in row:
            if b["id"] == int(bid):
                return b
    return None


def build_markup(did):
    """Real buttons that appear under the post."""
    rows = []
    for row in drafts[did]["rows"]:
        r = []
        for b in row:
            x = {"text": b["text"]}
            if b["kind"] == "url":
                x["url"] = b["value"]
            elif b["kind"] == "vote":
                n = len(b.get("votes", {}))
                x["text"] = b["text"] + (f" {n}" if n else "")
                x["callback_data"] = f"v:{did}:{b['id']}"
            else:
                x["callback_data"] = f"p:{did}:{b['id']}"
            if b.get("style"):
                x["style"] = b["style"]
            if b.get("emoji"):
                x["icon_custom_emoji_id"] = b["emoji"]
            r.append(x)
        rows.append(r)
    return {"inline_keyboard": rows}


# ---------------------------------------------------------------- preview
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
DEFAULT_SLOTS = ["08:00", "20:00"]


def tz_minutes():
    return settings.get("tz", 210)      # default: Tehran (UTC+3:30)


def tz_label():
    m = tz_minutes()
    return f"UTC{'+' if m >= 0 else '-'}{abs(m) // 60}:{abs(m) % 60:02d}"


def now_local():
    return datetime.now(timezone(timedelta(minutes=tz_minutes())))


def slots():
    return sorted(settings.get("slots", DEFAULT_SLOTS))


def mark_passed_slots():
    """After changing slots/timezone: slots already past today must not fire."""
    now = now_local()
    last = settings.setdefault("last_slot", {})
    for sl in slots():
        h, mi = map(int, sl.split(":"))
        if now >= now.replace(hour=h, minute=mi, second=0, microsecond=0):
            last[sl] = now.strftime("%Y-%m-%d")
    save_settings()


def parse_slots(text):
    out = []
    for tok in re.split(r"[\s,،;]+", text.translate(DIGITS).strip()):
        if not tok:
            continue
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", tok)
        if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
            return None
        out.append(f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}")
    out = sorted(set(out))
    return out if 1 <= len(out) <= 8 else None


def parse_tz(text):
    t = text.translate(DIGITS).replace("UTC", "").strip()
    m = re.fullmatch(r"([+-]?)(\d{1,2})(?::(\d{2}))?", t)
    if m:
        mins = int(m.group(2)) * 60 + int(m.group(3) or 0)
        mins = -mins if m.group(1) == "-" else mins
    else:
        try:
            mins = int(round(float(t) * 60))
        except ValueError:
            return None
    return mins if -720 <= mins <= 840 else None


def parse_at(text):
    t = text.translate(DIGITS).strip()
    now = now_local()
    try:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})", t)
        if m:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                          int(m.group(4)), int(m.group(5)), tzinfo=now.tzinfo)
        else:
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
            if not m:
                return None
            dt = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
            if dt <= now:
                dt += timedelta(days=1)
    except ValueError:
        return None
    return dt.timestamp() if dt > now else None


def fmt_ts(ts):
    return datetime.fromtimestamp(ts, timezone(timedelta(minutes=tz_minutes()))).strftime("%m-%d %H:%M")


def queue_list():
    items = [(d.get("q_order", 0), k) for k, d in drafts.items()
             if d.get("queued") and not d.get("published") and dchat(d) == acting()]
    return [k for _, k in sorted(items)]


def upcoming(n):
    now = now_local()
    out, day = [], 0
    while len(out) < n and day < 400:
        for sl in slots():
            h, mi = map(int, sl.split(":"))
            t = (now + timedelta(days=day)).replace(hour=h, minute=mi, second=0, microsecond=0)
            if t > now and len(out) < n:
                out.append(t)
        day += 1
    return out


def publish_draft(did):
    """Publish a draft to the channel. Returns (ok, message)."""
    d = drafts[did]
    r, snote = deliver(did, chan())
    if not r.get("ok"):
        return False, "⚠️ " + err(r)
    d["cmid"] = r["result"]["message_id"]
    d["chan"] = chan()
    d["published"] = True
    d["queued"] = False
    d.pop("at", None)
    save()
    posts[str(d["cmid"])] = {"t": d.get("snip", f"پست #{did}"), "rx": []}
    save_posts()
    msg = "✅ در کانال منتشر شد"
    if snote:
        msg += "\n" + snote
    emoji = settings.get("auto_reaction")
    if emoji:
        r2 = call("setMessageReaction", chat_id=chan(), message_id=d["cmid"],
                  reaction=[{"type": "emoji", "emoji": emoji}])
        if not r2.get("ok"):
            msg += "\n⚠️ ریکشن خودکار: " + err(r2)
    log_act(f"منتشر شد #{did}: {d.get('snip', '')}")
    if not is_owner() and settings_owner.get("notify_admin_pub", True):
        call("sendMessage", chat_id=OWNER,
             text=f"📣 {_rec().get('name', 'ادمین')} یه پست منتشر کرد\n{d.get('snip', '')}\n{post_link(d['cmid'])}")
    return True, msg


def notify_owner(text):
    call("sendMessage", chat_id=acting(), text=text)


def run_scheduler():
    now = now_local()
    # 1) posts with an exact publish time
    for did, d in list(drafts.items()):
        at = d.get("at")
        if at and not d.get("published") and dchat(d) == acting() and time.time() >= at:
            ok, msg = publish_draft(did)
            if ok:
                late = " (با تأخیر، چون بات خاموش بود)" if time.time() - at > 600 else ""
                notify_owner(f"⏰ پست زمان‌بندی‌شده منتشر شد{late}\n{d.get('snip', '')}\n{post_link(d['cmid'])}")
            else:
                d.pop("at", None)
                save()
                notify_owner(f"⚠️ انتشار زمان‌بندی‌شده‌ی #{did} انجام نشد\n{msg}")
    # 2) queue slots (e.g. 08:00 and 20:00)
    last = settings.setdefault("last_slot", {})
    today = now.strftime("%Y-%m-%d")
    for sl in slots():
        h, mi = map(int, sl.split(":"))
        t = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if now < t or last.get(sl) == today:
            continue
        last[sl] = today
        save_settings()
        if now - t > timedelta(hours=3):
            continue                      # bot was off for a long time: skip this slot
        q = queue_list()
        if not q:
            notify_owner(f"⚠️ ساعت {sl}: صف انتشار خالیه و چیزی منتشر نشد.")
            continue
        did = q[0]
        ok, msg = publish_draft(did)
        if ok:
            left = len(q) - 1
            text = f"🗓 از صف منتشر شد ({sl})\n{drafts[did].get('snip', '')}\n{post_link(drafts[did]['cmid'])}\nباقی‌مونده توی صف: {left}"
            if left == 0:
                text += "\n⚠️ صف خالی شد."
            notify_owner(text)
        else:
            drafts[did]["queued"] = False
            save()
            notify_owner(f"⚠️ انتشار از صف انجام نشد (#{did}) و از صف خارج شد\n{msg}")


def u16(t):
    return len(t.encode("utf-16-le")) // 2


def sig_link():
    return f"https://t.me/{chan()[1:]}" if chan().startswith("@") else ""


def sig_cfg(d=None):
    """Signature settings: global defaults, overridden per post."""
    cfg = {"on": settings.get("sig_on", True), "text": settings.get("sig_text", def_sig()),
           "emojis": settings.get("sig_emojis", ""), "link": settings.get("sig_link", True),
           "pos": settings.get("sig_pos", "bottom")}
    if d is not None:
        cfg.update(d.get("sigcfg", {}))
        if d.get("nosig"):
            cfg["on"] = False
    return cfg


def cfg_set(scope, key, val):
    if scope == "g":
        settings[{"on": "sig_on", "text": "sig_text", "emojis": "sig_emojis",
                  "link": "sig_link", "pos": "sig_pos"}[key]] = val
        save_settings()
    else:
        drafts[scope].setdefault("sigcfg", {})[key] = val
        drafts[scope].pop("nosig", None)
        save()


def sig_enabled(d=None):
    return bool(sig_cfg(d)["on"])


def add_sig(text, ents, limit, cfg=None):
    """Add the signature block (text + optional emoji line, optionally a channel link)."""
    cfg = cfg or sig_cfg()
    name = cfg["text"]
    block = name + ("\n" + cfg["emojis"] if cfg["emojis"] else "")
    if cfg.get("pos") == "top":
        head = block + "\n\n"
        new = head + text if text else block
        shift = u16(head) if text else 0
        sig_off = 0
    else:
        prefix = (text + "\n\n") if text else ""
        new = prefix + block
        shift = 0
        sig_off = u16(prefix)
    if u16(new) > limit:
        return None
    out = [dict(e, offset=e["offset"] + shift) for e in ents]
    if cfg.get("link", True) and sig_link():
        out.append({"type": "text_link", "offset": sig_off, "length": u16(name), "url": sig_link()})
    out.sort(key=lambda e: e["offset"])
    return new, out


def has_link(ents):
    return any(e.get("type") in ("url", "text_link") for e in ents)


def compose(d):
    """Final text/caption of a draft (with signature when enabled)."""
    text, ents = d.get("text", ""), d.get("ents", [])
    plain = {"mode": "plain", "text": text, "ents": ents, "note": "", "no_preview": False}
    if d.get("existing") or "is_text" not in d or not sig_enabled(d):
        return plain
    res = add_sig(text, ents, 4096 if d["is_text"] else 1024, sig_cfg(d))
    if not res:
        plain["note"] = "⚠️ متن برای امضا زیادی طولانیه" if d["is_text"] else \
            "⚠️ کپشن برای امضا زیادی طولانیه (حداکثر ۱۰۲۴ کاراکتر)"
        return plain
    return {"mode": "text" if d["is_text"] else "caption", "text": res[0], "ents": res[1],
            "note": "", "no_preview": not has_link(ents)}


def deliver(did, chat):
    """Send the draft to `chat` (preview or channel). Returns (response, note)."""
    d = drafts[did]
    base = {"chat_id": chat}
    mk = build_markup(did)
    if mk["inline_keyboard"]:
        base["reply_markup"] = mk
    if d.get("existing"):
        return call("copyMessage", from_chat_id=d.get("chan") or chan(), message_id=d["cmid"], **base), ""

    def plain():
        return call("copyMessage", from_chat_id=dchat(d), message_id=d["mid"], **base)

    comp = compose(d)
    if comp["mode"] == "text":
        args = dict(base, text=comp["text"], entities=comp["ents"])
        if comp["no_preview"]:
            args["link_preview_options"] = {"is_disabled": True}
        r = call("sendMessage", **args)
    elif comp["mode"] == "caption":
        r = call("copyMessage", from_chat_id=dchat(d), message_id=d["mid"],
                 caption=comp["text"], caption_entities=comp["ents"], **base)
    else:
        return plain(), comp["note"]
    if r.get("ok"):
        return r, ""
    return plain(), "⚠️ امضا اعمال نشد: " + err(r)


def refresh_preview_full(did):
    """Edit the preview message in place (text/caption/buttons). '' = ok, None = cannot edit."""
    d = drafts[did]
    if not d.get("pv"):
        return ""
    if d.get("existing") or "is_text" not in d:
        return None
    comp = compose(d)
    mk = build_markup(did)
    if d["is_text"]:
        args = dict(chat_id=acting(), message_id=d["pv"], text=comp["text"],
                    entities=comp["ents"], reply_markup=mk)
        if comp["mode"] == "text" and comp["no_preview"]:
            args["link_preview_options"] = {"is_disabled": True}
        r = call("editMessageText", **args)
    else:
        r = call("editMessageCaption", chat_id=acting(), message_id=d["pv"], caption=comp["text"],
                 caption_entities=comp["ents"], reply_markup=mk)
    if r.get("ok") or "not modified" in err(r):
        return comp["note"]
    return "⚠️ " + err(r)


def send_preview(did):
    d = drafts[did]
    r, note = deliver(did, acting())
    if r.get("ok"):
        d["pv"] = r["result"]["message_id"]
        save()
    r["_note"] = note
    return r


def refresh_preview(did):
    """Update the buttons of the preview message. Returns error text or ''."""
    d = drafts[did]
    if not d.get("pv"):
        return ""
    r = call("editMessageReplyMarkup", chat_id=acting(), message_id=d["pv"],
             reply_markup=build_markup(did))
    if r.get("ok") or "not modified" in err(r):
        return ""
    return "⚠️ " + err(r)


def push_markups(did):
    """Update the buttons on the preview and on the channel post (used for live vote counts)."""
    d = drafts[did]
    mk = build_markup(did)
    for chat, mid in ((dchat(d), d.get("pv")), (d.get("chan") or chan(), d.get("cmid"))):
        if mid:
            call("editMessageReplyMarkup", chat_id=chat, message_id=mid, reply_markup=mk)


def rx_line(d):
    rx = d.get("rx")
    if not rx:
        return ""
    parts = []
    for r in rx:
        parts.append(f"{r['e']} {r['n']}")
    return "📊 ریکشن‌های کانال: " + " · ".join(parts)


def is_channel(chat):
    c = chan()
    if not c:
        return False
    if c.startswith("@"):
        return chat.get("username", "").lower() == c[1:].lower()
    return str(chat.get("id")) == str(c)


def user_for_chat(chat):
    """Which user (owner or admin) does this channel belong to?"""
    for uid in active_users():
        with ctx(uid):
            if is_channel(chat):
                return uid
    return None


def handle_rx(rc):
    """Reaction counts changed on a channel post (anonymous: counts only, never names)."""
    if not is_channel(rc.get("chat", {})):
        return
    mid = str(rc["message_id"])
    new = []
    for r in rc.get("reactions", []):
        t = r.get("type", {})
        kind = t.get("type")
        e = t.get("emoji") if kind == "emoji" else ("⭐" if kind == "paid" else "✨")
        new.append({"e": e, "n": r.get("total_count", 0)})
    p = posts.setdefault(mid, {"t": f"پست #{mid}", "rx": []})
    old = {r["e"]: r["n"] for r in p.get("rx", [])}
    cur = {r["e"]: r["n"] for r in new}
    changes = []
    for e in dict.fromkeys(list(cur) + list(old)):
        delta = cur.get(e, 0) - old.get(e, 0)
        if delta:
            changes.append(f"{e} {'+' if delta > 0 else '−'}{abs(delta)}")
    p["rx"] = new
    save_posts()
    for d in drafts.values():
        if str(d.get("cmid")) == mid and dchat(d) == acting():
            d["rx"] = new
            save()
    if changes and settings.get("notify", True):
        total = " · ".join(f"{r['e']} {r['n']}" for r in new) or "—"
        text = f"🔔 ریکشن جدید\n{p['t']}\n\n{' · '.join(changes)}\nمجموع: {total}"
        if post_link(mid):
            text += "\n" + post_link(mid)
        call("sendMessage", chat_id=acting(), text=text, disable_notification=False)


seen_groups = set()


def apply_manual_sig(m):
    """Add the signature to a post you made by hand (edits the channel post)."""
    is_text = "text" in m
    body = m.get("text") if is_text else (m.get("caption") or "")
    ents = (m.get("entities") if is_text else m.get("caption_entities")) or []
    if not is_text and not any(k in m for k in ("photo", "video", "audio", "document",
                                                "animation", "voice")):
        return
    cfg = sig_cfg()
    if cfg["text"] in body:
        return
    res = add_sig(body, ents, 4096 if is_text else 1024, cfg)
    if not res:
        return
    args = dict(chat_id=m["chat"]["id"], message_id=m["message_id"])
    if m.get("reply_markup"):
        args["reply_markup"] = m["reply_markup"]
    if is_text:
        if not has_link(ents):
            args["link_preview_options"] = {"is_disabled": True}
        call("editMessageText", text=res[0], entities=res[1], **args)
    else:
        call("editMessageCaption", caption=res[0], caption_entities=res[1], **args)


def handle_channel_post(m):
    """A post made directly in the channel (not through the panel)."""
    if not is_channel(m.get("chat", {})):
        return
    mid = str(m["message_id"])
    posts[mid] = {"t": snippet(m), "rx": []}
    save_posts()
    emoji = settings.get("auto_reaction")
    if emoji:
        call("setMessageReaction", chat_id=m["chat"]["id"], message_id=m["message_id"],
             reaction=[{"type": "emoji", "emoji": emoji}])
    if settings.get("sig_manual") and sig_enabled() and not m.get("media_group_id"):
        apply_manual_sig(m)
    # ask the user what to do with the new post (buttons / template / ignore)
    if not can("manual") or not settings.get("ask_buttons", True) or m.get("reply_markup"):
        return
    gid = m.get("media_group_id")
    if gid:
        if gid in seen_groups:
            return
        seen_groups.add(gid)
    rows = [[B("🎛 دکمه بذار", f"ep:{mid}")]]
    if settings.get("template"):
        rows[0].append(B("⚡ قالب پیش‌فرض", f"tp:{mid}"))
    rows.append([B("⏭ نادیده بگیر", f"ig:{mid}")])
    text = f"📥 پست جدید توی کانال\n{posts[mid]['t']}"
    if post_link(mid):
        text += "\n" + post_link(mid)
    if gid:
        text += "\n(آلبوم: دکمه فقط روی همین یه پیام از آلبوم می‌شینه)"
    call("sendMessage", chat_id=acting(), text=text, reply_markup=kb(*rows))


def existing_draft(mid):
    """Draft attached to a post that already exists in the channel."""
    for k, d in drafts.items():
        if d.get("existing") and d.get("cmid") == int(mid) and dchat(d) == acting():
            return k
    did = str(max([int(k) for k in drafts] + [0]) + 1)
    drafts[did] = {"mid": None, "existing": True, "cmid": int(mid), "rows": [],
                   "owner": acting(), "chan": chan(),
                   "next_bid": 1, "pv": None, "published": False,
                   "snip": posts.get(str(mid), {}).get("t", "پست")}
    save()
    return did


def apply_template(did):
    d = drafts[did]
    d["rows"] = []
    for row in settings.get("template", []):
        new_row = []
        for b in row:
            nb = dict(b)
            nb["id"] = d["next_bid"]
            d["next_bid"] += 1
            if nb["kind"] == "vote":
                nb["votes"] = {}
            new_row.append(nb)
        d["rows"].append(new_row)
    save()


def screen_rx_list():
    items = sorted(posts.items(), key=lambda kv: int(kv[0]), reverse=True)[:10]
    lines = ["📊 آمار ریکشن آخرین پست‌های کانال",
             "(فقط تعداد؛ تلگرام اسم ریکشن‌دهنده‌ها رو توی کانال به هیچ‌کس نمی‌ده)\n"]
    if not items:
        lines.append("هنوز پستی ثبت نشده. بات باید روشن باشه تا پست‌ها و ریکشن‌ها رو ببینه.")
    for mid, p in items:
        rx = " · ".join(f"{r['e']} {r['n']}" for r in p.get("rx", [])) or "بدون ریکشن"
        lines.append(f"• {p['t']}\n  {rx}\n  {post_link(mid)}".rstrip())
    return "\n".join(lines), kb([B("🏠 منو", "m")])


# ---------------------------------------------------------------- screens
def screen_main():
    rows = []
    if can("post"):
        rows.append([B("➕ پست جدید", "new")])
        rows.append([B("📚 پیش‌نویس‌ها", "list")])
    if can("sched"):
        rows.append([B("🗓 صف انتشار", "q")])
    if can("stats"):
        rows.append([B("📊 آمار ریکشن پست‌ها", "rxl")])
    if can("settings"):
        rows.append([B("⚙️ تنظیمات", "st")])
    text = "🎛 پنل مدیریت پست‌ها"
    if is_owner():
        n = sum(1 for r in USERS.values() if r.get("status") == "pending")
        act = sum(1 for r in USERS.values() if r.get("status") == "active")
        rows.append([B(f"👥 ادمین‌ها ({act})" + (f" · {n} درخواست" if n else ""), "am")])
    else:
        text += f"\n📣 کانال: {chan()}"
        if not rows:
            text += "\n\nفعلاً دسترسی‌ای بهت داده نشده؛ با صاحب بات صحبت کن."
    return text, kb(*rows)


def screen_settings():
    cur = settings.get("auto_reaction")
    notify = settings.get("notify", True)
    ask = settings.get("ask_buttons", True)
    tpl = settings.get("template")
    rows = [[B(e, f"ar:{i}") for i, e in enumerate(AR_CHOICES[:4])],
            [B(e, f"ar:{i + 4}") for i, e in enumerate(AR_CHOICES[4:])],
            [B("🚫 خاموش کردن ریکشن خودکار", "ar:off")],
            [B(f"🔔 اعلان ریکشن‌ها: {'روشن ✅' if notify else 'خاموش ⛔'}", "nt")],
            [B(f"📥 پرسیدن برای پست‌های جدید: {'روشن ✅' if ask else 'خاموش ⛔'}", "ak")]]
    if tpl:
        rows.append([B("🗑 حذف قالب پیش‌فرض", "tpd")])
    rows.append([B("✍️ امضای پیش‌فرض (متن، ایموجی، لینک، جایگاه)", "sx:g")])
    rows.append([B(f"✍️ امضا روی پست‌های دستی: {'روشن ✅' if settings.get('sig_manual') else 'خاموش ⛔'}", "sgm")])
    rows.append([B("🏠 منو", "m")])
    return (f"⚡ ریکشن خودکار بات: {cur or 'خاموش'}\n"
            "بات روی همه‌ی پست‌های جدید کانال (چه با پنل، چه خودت دستی) این ریکشن رو می‌ذاره.\n\n"
            f"🔔 اعلان ریکشن: {'روشن' if notify else 'خاموش'}\n"
            "هر بار که ریکشنی روی پست‌های کانال اضافه یا کم بشه، بات توی پیوی خبرت می‌کنه "
            "(با چند دقیقه تأخیر، و فقط تعداد، نه اسم).\n\n"
            f"📥 پرسیدن برای پست‌های جدید: {'روشن' if ask else 'خاموش'}\n"
            "وقتی خودت توی کانال پست می‌ذاری، بات توی پیوی می‌پرسه دکمه بذاره یا نه.\n"
            f"⚡ قالب پیش‌فرض: {(str(sum(len(r) for r in tpl)) + ' دکمه') if tpl else 'ندارد'}\n\n"
            f"✍️ امضا: زیر پست‌های پنل یه خط «{settings.get('sig_text', def_sig())}» "
            "به‌صورت لینک کانال اضافه می‌شه.\n"
            "برای پست‌های دستی خودت، بات باید متن پست رو ویرایش کنه و ممکنه "
            "ایموجی پرمیوم کپشن به معمولی تبدیل بشه؛ برای همین پیش‌فرضش خاموشه.",
            kb(*rows))


def screen_queue(note=""):
    now = now_local()
    q = queue_list()
    ups = upcoming(len(q))
    lines = ["🗓 صف انتشار"]
    if note:
        lines.append(note)
    lines.append(f"\n🕒 الان: {now.strftime('%Y-%m-%d %H:%M')} ({tz_label()})")
    lines.append("⏰ ساعت‌های انتشار: " + " · ".join(slots()))
    if q:
        lines.append(f"\n📥 صف ({len(q)} پست):")
    else:
        lines.append("\n📥 صف خالیه. یه پست بساز و «📥 افزودن به صف» رو بزن.")
    rows = []
    for i, did in enumerate(q[:10]):
        when = ups[i].strftime("%m-%d %H:%M") if i < len(ups) else ""
        rows.append([B(f"{i + 1}. {drafts[did].get('snip', 'پست')[:22]} — {when}", f"o:{did}")])
    if len(q) > 10:
        lines.append(f"... و {len(q) - 10} پست دیگه توی صف")
    sched = sorted((d["at"], k) for k, d in drafts.items()
                   if d.get("at") and not d.get("published") and dchat(d) == acting())
    if sched:
        lines.append("\n⏰ زمان‌بندی دقیق:")
        for at, k in sched:
            lines.append(f"• #{k} {drafts[k].get('snip', '')[:25]} — {fmt_ts(at)}")
    lines.append("\nبات باید توی این ساعت‌ها روشن باشه.")
    rows += [[B("🚀 انتشار فوری اولی صف", "qn")],
             [B("⏰ ساعت‌های انتشار", "qs"), B("🌍 منطقه‌ی زمانی", "qz")],
             [B("🏠 منو", "m")]]
    return "\n".join(lines), kb(*rows)


def screen_tz():
    return (f"🌍 منطقه‌ی زمانی فعلی: {tz_label()}\nالان: {now_local().strftime('%H:%M')}",
            kb([B("🇮🇷 تهران (+3:30)", "tz:210"), B("🇹🇷 استانبول (+3:00)", "tz:180")],
               [B("🌐 UTC", "tz:0"), B("✏️ دستی", "tzc")],
               [B("🔙 بازگشت", "q")]))


def screen_list():
    rows = []
    mine = {k: x for k, x in drafts.items() if dchat(x) == acting()}
    for did in sorted(mine, key=int, reverse=True)[:10]:
        d = drafts[did]
        n = sum(len(r) for r in d["rows"])
        mark = "✅" if d.get("published") else ("📥" if d.get("queued") else ("⏰" if d.get("at") else "📝"))
        rows.append([B(f"{mark} #{did}  ({n} دکمه)", f"o:{did}")])
    rows.append([B("🏠 منو", "m")])
    return ("📚 پیش‌نویس‌ها" if mine else "هنوز پیش‌نویسی نداری.", kb(*rows))


def screen_prompt(text, cancel):
    return text, kb([B("❌ لغو", cancel)])


def count_btns(d):
    return sum(len(r) for r in d["rows"])


def sched_line(did):
    d = drafts[did]
    if d.get("published"):
        return ""
    if d.get("queued") and did in queue_list():
        return f"📥 توی صف انتشار (جایگاه {queue_list().index(did) + 1})"
    if d.get("at"):
        return f"⏰ زمان‌بندی‌شده: {fmt_ts(d['at'])} ({tz_label()})"
    return "انتشار: دستی (هنوز توی صف یا زمان‌بندی نیست)"


def screen_draft(did, note=""):
    d = drafts[did]
    n = count_btns(d)
    if d.get("existing"):
        lines = [f"🔗 دکمه برای پست کانال (#{d['cmid']})" + ("  (اعمال شده ✅)" if d.get("published") else "")]
        if post_link(d["cmid"]):
            lines.append(post_link(d["cmid"]))
    else:
        lines = [f"✏️ پیش‌نویس #{did}" + ("  (منتشر شده ✅)" if d.get("published") else "")]
    if note:
        lines.append("\n" + note)
    lines.append(f"\n🔘 دکمه‌ها: {n}")
    if not d.get("existing"):
        cfg = sig_cfg(d)
        if cfg["on"]:
            lines.append(f"✍️ امضا: «{cfg['text']}»" + (f" + {cfg['emojis']}" if cfg["emojis"] else "")
                         + (" (بالای پست)" if cfg["pos"] == "top" else ""))
        else:
            lines.append("✍️ امضا: خاموش")
        if sched_line(did):
            lines.append(sched_line(did))
    if rx_line(d):
        lines.append(rx_line(d) + "\n(ممکنه چند دقیقه تأخیر داشته باشه)")
    if d.get("existing"):
        rows = []
        if can("btn"):
            rows.append([B(f"🔘 دکمه‌ها ({n})", f"bt:{did}")])
        rows.append([B("✅ اعمال دکمه‌ها روی پست کانال", f"upd:{did}")])
    else:
        first = []
        if can("btn"):
            first.append(B(f"🔘 دکمه‌ها ({n})", f"bt:{did}"))
        if can("sig"):
            first.append(B("✍️ امضا", f"sx:{did}"))
        rows = [first] if first else []
        second = []
        if not d.get("published") and can("sched"):
            second.append(B("⏰ صف و زمان‌بندی", f"sc:{did}"))
        second.append(B("🔄 تغییر محتوا", f"cont:{did}"))
        rows.append(second)
        if d.get("published") and d.get("cmid"):
            rows.append([B("🔄 به‌روزرسانی دکمه‌ها در کانال", f"upd:{did}")])
        rows.append([B("🚀 انتشار در کانال", f"pub:{did}")])
    last = [B("🏠 منو", "m")]
    if not d.get("published"):
        last.append(B("🗑 حذف پیش‌نویس", f"rm:{did}"))
    rows.append(last)
    return "\n".join(lines), kb(*rows)


def screen_btns(did, note=""):
    d = drafts[did]
    n = count_btns(d)
    lines = [f"🔘 دکمه‌های این پست ({n})"]
    if note:
        lines.append("\n" + note)
    icons = {"url": "🔗", "pop": "💬", "vote": "👍"}
    for row in d["rows"]:
        lines.append("• " + "  |  ".join(f"{icons[b['kind']]} {b['text']}" for b in row))
    if not n:
        lines.append("\nهنوز دکمه‌ای نداری.")
    rows = [[B("➕ افزودن دکمه", f"add:{did}")]]
    if n:
        rows.append([B("✏️ ویرایش دکمه‌ها", f"sel:{did}")])
        rows.append([B("💾 ذخیره به‌عنوان قالب", f"tpl:{did}")])
    if settings.get("template"):
        rows.append([B("⚡ اعمال قالب پیش‌فرض", f"tpa:{did}")])
    if n:
        rows.append([B("🧹 حذف همه‌ی دکمه‌ها", f"bx:{did}")])
    rows.append([B("🔙 بازگشت", f"cx:{did}")])
    return "\n".join(lines), kb(*rows)


def sig_scope_cfg(scope):
    return sig_cfg() if scope == "g" else sig_cfg(drafts[scope])


def screen_sig(scope, note=""):
    cfg = sig_scope_cfg(scope)
    glob = scope == "g"
    lines = ["✍️ امضای پیش‌فرض همه‌ی پست‌ها" if glob else f"✍️ امضای این پست (#{scope})"]
    if note:
        lines.append("\n" + note)
    lines.append(f"\nوضعیت: {'روشن ✅' if cfg['on'] else 'خاموش ⛔'}")
    lines.append(f"متن: {cfg['text']}")
    lines.append(f"لینک به کانال: {'روشن' if cfg['link'] else 'خاموش'}"
                 + ("" if sig_link() else " (کانال username نداره، لینک ساخته نمی‌شه)"))
    lines.append(f"ایموجی زیر امضا: {cfg['emojis'] or 'ندارد'}")
    lines.append(f"جایگاه: {'بالای پست' if cfg['pos'] == 'top' else 'پایین پست'}")
    lines.append("\nپیش‌نمایش امضا:\n" + cfg["text"] + ("\n" + cfg["emojis"] if cfg["emojis"] else ""))
    lines.append("\nایموجی‌ها فقط معمولی هستن (ایموجی پرمیوم توی امضای بات کار نمی‌کنه).")
    if not glob:
        lines.append("این تنظیمات فقط برای همین پسته؛ پیش‌فرض همه از ⚙️ تنظیمات عوض می‌شه.")
    rows = [[B("🔴 خاموش کن" if cfg["on"] else "🟢 روشن کن", f"sxo:{scope}")],
            [B("✏️ متن امضا", f"sxt:{scope}"), B("😀 ایموجی زیر امضا", f"sxe:{scope}")],
            [B(f"🔗 لینک: {'روشن' if cfg['link'] else 'خاموش'}", f"sxl:{scope}"),
             B(f"📍 جایگاه: {'بالا' if cfg['pos'] == 'top' else 'پایین'}", f"sxp:{scope}")]]
    if cfg["emojis"]:
        rows.append([B("🚫 حذف ایموجی‌ها", f"sxc:{scope}")])
    if not glob:
        rows.append([B("♻️ برگشت به پیش‌فرض", f"sxr:{scope}"), B("💾 این رو پیش‌فرض کن", f"sxg:{scope}")])
    rows.append([B("🔙 بازگشت", "st" if glob else f"cx:{scope}")])
    return "\n".join(lines), kb(*rows)


def screen_sched(did, note=""):
    d = drafts[did]
    lines = [f"⏰ صف و زمان‌بندی پست #{did}"]
    if note:
        lines.append("\n" + note)
    lines.append(f"\n🕒 الان: {now_local().strftime('%Y-%m-%d %H:%M')} ({tz_label()})")
    lines.append("ساعت‌های صف: " + " · ".join(slots()))
    lines.append("\n" + (sched_line(did) or "این پست منتشر شده."))
    rows = []
    if not d.get("published"):
        if d.get("queued"):
            rows.append([B("⬆️", f"qm:{did}:up"), B("⬇️", f"qm:{did}:down"), B("❌ خروج از صف", f"qr:{did}")])
        elif d.get("at"):
            rows.append([B("❌ لغو زمان‌بندی", f"atx:{did}")])
        else:
            rows.append([B("📥 افزودن به صف", f"qa:{did}"), B("⏰ زمان‌بندی دقیق", f"at:{did}")])
        rows.append([B("🚀 انتشار همین الان", f"pub:{did}")])
    rows.append([B("🗓 مشاهده‌ی صف", "q")])
    rows.append([B("🔙 بازگشت", f"cx:{did}")])
    return "\n".join(lines), kb(*rows)


def screen_kind(did):
    return ("نوع دکمه چیه؟",
            kb(*(([[B("🔗 لینک", f"k:{did}:url"), B("💬 پاپ‌آپ (نمایش متن)", f"k:{did}:pop")]]
                  if can("buttons") else [])
                 + ([[B("👍 لایک / رأی (با شمارنده)", f"k:{did}:vote")]] if can("vote") else [])
                 + [[B("❌ لغو", f"bt:{did}")]])))


def screen_pos(did):
    return ("دکمه کجا قرار بگیره؟",
            kb([B("⬇️ ردیف جدید", f"pos:{did}:new"), B("➡️ کنار آخرین دکمه", f"pos:{did}:same")],
               [B("❌ لغو", f"bt:{did}")]))


def screen_buttons(did):
    rows = []
    for row in drafts[did]["rows"]:
        rows.append([B({"url": "🔗 ", "pop": "💬 ", "vote": "👍 "}[b["kind"]] + b["text"], f"b:{did}:{b['id']}")
                     for b in row])
    rows.append([B("🔙 بازگشت", f"bt:{did}")])
    return "کدوم دکمه رو ویرایش کنم؟", kb(*rows)


def screen_button(did, bid, note=""):
    b = find(did, bid)
    is_url = b["kind"] == "url"
    is_vote = b["kind"] == "vote"
    if is_vote:
        t = (f"🔘 {b['text']}\n\nنوع: 👍 لایک / رأی\nتعداد رأی: {len(b.get('votes', {}))}\n"
             f"رنگ: {COLORS[b.get('style') or 'none']}\n"
             f"ایموجی پرمیوم: {'دارد' if b.get('emoji') else 'ندارد'}")
    else:
        t = (f"🔘 {b['text']}\n\n"
             f"نوع: {'🔗 لینک' if is_url else '💬 پاپ‌آپ'}\n"
             f"{'لینک' if is_url else 'متن پاپ‌آپ'}: {b['value']}\n"
             f"رنگ: {COLORS[b.get('style') or 'none']}\n"
             f"ایموجی پرمیوم: {'دارد' if b.get('emoji') else 'ندارد'}")
    if note:
        t = note + "\n\n" + t
    if is_vote:
        rows = [[B("✏️ متن دکمه", f"el:{did}:{bid}")],
                [B("🎨 رنگ", f"ec:{did}:{bid}"), B("😀 ایموجی پرمیوم", f"ee:{did}:{bid}")],
                [B("👥 لیست رأی‌دهنده‌ها", f"vl:{did}:{bid}"), B("♻️ ریست رأی‌ها", f"vr:{did}:{bid}")]]
    else:
        rows = [
            [B("✏️ متن دکمه", f"el:{did}:{bid}"),
             B("🔗 تغییر لینک" if is_url else "💬 تغییر متن پاپ‌آپ", f"ev:{did}:{bid}")],
            [B("🎨 رنگ", f"ec:{did}:{bid}"), B("😀 ایموجی پرمیوم", f"ee:{did}:{bid}")],
            [B("🔁 تبدیل به پاپ‌آپ" if is_url else "🔁 تبدیل به لینک", f"ek:{did}:{bid}")],
        ]
    if b.get("emoji"):
        rows.append([B("🚫 حذف ایموجی", f"eem:{did}:{bid}")])
    rows.append([B("🗑 حذف دکمه", f"del:{did}:{bid}"), B("🔙 بازگشت", f"sel:{did}")])
    return t, kb(*rows)


def screen_voters(did, bid):
    b = find(did, bid)
    votes = b.get("votes", {})
    lines = [f"👥 رأی‌دهنده‌های «{b['text']}»  ({len(votes)} نفر)\n"]
    for i, (uid, v) in enumerate(list(votes.items())[:40], 1):
        un = f"  @{v['u']}" if v.get("u") else ""
        lines.append(f"{i}. {v['n']}{un}  [{uid}]")
    if len(votes) > 40:
        lines.append(f"... و {len(votes) - 40} نفر دیگه")
    if not votes:
        lines.append("هنوز کسی رأی نداده.")
    return "\n".join(lines), kb([B("🔙 بازگشت", f"b:{did}:{bid}")])


def screen_color(did, bid):
    return ("رنگ دکمه رو انتخاب کن:",
            kb([B(COLORS["primary"], f"c:{did}:{bid}:primary"),
                B(COLORS["success"], f"c:{did}:{bid}:success")],
               [B(COLORS["danger"], f"c:{did}:{bid}:danger"),
                B(COLORS["none"], f"c:{did}:{bid}:none")],
               [B("🔙 بازگشت", f"b:{did}:{bid}")]))


# ---------------------------------------------------------------- panel io
def show(screen, mid=None):
    text, markup = screen
    mid = mid or ui["panel"]
    if mid:
        r = call("editMessageText", chat_id=acting(), message_id=mid, text=text, reply_markup=markup)
        if r.get("ok") or "not modified" in err(r):
            ui["panel"] = mid
            return
    r = call("sendMessage", chat_id=acting(), text=text, reply_markup=markup)
    if r.get("ok"):
        ui["panel"] = r["result"]["message_id"]


def fresh_panel(screen):
    """Delete the old panel and send a new one at the bottom of the chat."""
    if ui["panel"]:
        call("deleteMessage", chat_id=acting(), message_id=ui["panel"])
        ui["panel"] = None
    show(screen)


def open_editor(did, note=""):
    d = drafts[did]
    if d.get("pv"):
        call("deleteMessage", chat_id=acting(), message_id=d["pv"])
        d["pv"] = None
    r = send_preview(did)
    if not r.get("ok"):
        note = (note + "\n" if note else "") + "⚠️ " + err(r)
    elif r.get("_note"):
        note = (note + "\n" if note else "") + r["_note"]
    fresh_panel(screen_draft(did, note))


# ---------------------------------------------------------------- text/media input
def add_button(did, btn, same_row):
    d = drafts[did]
    btn["id"] = d["next_bid"]
    d["next_bid"] += 1
    if same_row and d["rows"]:
        d["rows"][-1].append(btn)
    else:
        d["rows"].append([btn])
    save()
    return btn["id"]


def finish_add(did, btn):
    if drafts[did]["rows"]:
        PENDING[did] = btn
        state.clear()
        state.update(mode="add_pos", did=did)
        show(screen_pos(did))
    else:
        add_button(did, btn, False)
        state.clear()
        show(screen_btns(did, refresh_preview(did) or "✅ دکمه اضافه شد"))


def handle_input(m):
    mode = state["mode"]
    did = state.get("did")
    text = m.get("text", "")
    mid = m["message_id"]

    if mode in ("content_new", "content_replace"):
        if text.startswith("/"):
            return
        if mode == "content_new":
            did = str(max([int(k) for k in drafts] + [0]) + 1)
            drafts[did] = {"mid": mid, "rows": [], "next_bid": 1, "pv": None,
                           "cmid": None, "published": False, "snip": snippet(m),
                           "owner": acting()}
            log_act(f"پست جدید #{did}: {snippet(m)}")
        else:
            drafts[did]["mid"] = mid
            drafts[did]["snip"] = snippet(m)
        drafts[did].update({"text": m.get("text") or m.get("caption") or "",
                            "ents": m.get("entities") or m.get("caption_entities") or [],
                            "is_text": "text" in m})
        save()
        state.clear()
        open_editor(did)
        return

    # all other modes need plain text; remove the user's message to keep chat clean
    if not text:
        return
    call("deleteMessage", chat_id=acting(), message_id=mid)

    if mode == "add_label" and state["kind"] == "vote":
        finish_add(did, {"text": text, "kind": "vote", "value": "", "style": None,
                         "emoji": None, "votes": {}})

    elif mode == "add_label":
        state.update(mode="add_value", label=text)
        if state["kind"] == "url":
            show(screen_prompt("لینک رو بفرست (باید با https:// شروع بشه):", f"bt:{did}"))
        else:
            show(screen_prompt("متنی که با کلیک نمایش داده بشه رو بفرست (حداکثر ۲۰۰ کاراکتر):", f"bt:{did}"))

    elif mode == "add_value":
        if state["kind"] == "url" and not text.startswith(("http://", "https://", "tg://")):
            show(screen_prompt("⚠️ لینک باید با https:// یا tg:// شروع بشه. دوباره بفرست:", f"bt:{did}"))
            return
        btn = {"text": state["label"], "kind": state["kind"], "value": text[:200] if state["kind"] == "pop" else text,
               "style": None, "emoji": None}
        finish_add(did, btn)

    elif mode in ("psig_text", "psig_emoji"):
        if mode == "psig_text":
            cfg_set(did, "text", text[:60])
        else:
            cfg_set(did, "emojis", text[:30])
        state.clear()
        note = "✅ ذخیره شد"
        if did != "g":
            e = refresh_preview_full(did)
            note = e if e else ("✅ ذخیره شد" if e == "" else "✅ ذخیره شد (پیش‌نمایش آپدیت نشد)")
        show(screen_sig(did, note))

    elif mode == "set_slots":
        sl = parse_slots(text)
        if not sl:
            show(screen_prompt("⚠️ فرمت درست نیست. مثال: 08:00 20:00", "q"))
            return
        settings["slots"] = sl
        save_settings()
        mark_passed_slots()
        state.clear()
        show(screen_queue("✅ ساعت‌ها ذخیره شد"))

    elif mode == "set_tz":
        mins = parse_tz(text)
        if mins is None:
            show(screen_prompt("⚠️ فرمت درست نیست. مثال: +3:30 یا 3.5", "qz"))
            return
        settings["tz"] = mins
        save_settings()
        mark_passed_slots()
        state.clear()
        show(screen_tz())

    elif mode == "set_at":
        ts = parse_at(text)
        if not ts:
            show(screen_prompt("⚠️ فرمت درست نیست یا زمان گذشته. مثال: 21:30 یا 2026-12-25 21:30",
                               f"sc:{did}"))
            return
        drafts[did]["at"] = ts
        drafts[did]["queued"] = False
        save()
        state.clear()
        log_act(f"زمان‌بندی #{did} برای {fmt_ts(ts)}")
        show(screen_sched(did, "⏰ زمان‌بندی شد"))

    elif mode == "set_sig":
        settings["sig_text"] = text[:60]
        save_settings()
        state.clear()
        show(screen_settings())

    elif mode == "edit_label":
        b = find(did, state["bid"])
        b["text"] = text
        save()
        bid = state["bid"]
        state.clear()
        show(screen_button(did, bid, refresh_preview(did) or "✅ ذخیره شد"))

    elif mode == "edit_value":
        b = find(did, state["bid"])
        if b["kind"] == "url" and not text.startswith(("http://", "https://", "tg://")):
            show(screen_prompt("⚠️ لینک باید با https:// یا tg:// شروع بشه. دوباره بفرست:",
                               f"b:{did}:{state['bid']}"))
            return
        b["value"] = text[:200] if b["kind"] == "pop" else text
        save()
        bid = state["bid"]
        state.clear()
        show(screen_button(did, bid, refresh_preview(did) or "✅ ذخیره شد"))

    elif mode == "edit_emoji":
        emoji_id = None
        for e in m.get("entities", []):
            if e.get("type") == "custom_emoji":
                emoji_id = e["custom_emoji_id"]
                break
        if not emoji_id and text.isdigit():
            emoji_id = text
        if not emoji_id:
            show(screen_prompt("⚠️ ایموجی پرمیوم پیدا نشد. یه ایموجی پرمیوم بفرست:",
                               f"b:{did}:{state['bid']}"))
            return
        b = find(did, state["bid"])
        b["emoji"] = emoji_id
        save()
        bid = state["bid"]
        state.clear()
        show(screen_button(did, bid, refresh_preview(did) or "✅ ذخیره شد"))


def handle_message(m):
    text = m.get("text", "")
    if text.startswith("/start") or not state:
        state.clear()
        fresh_panel(screen_main())
        return
    if state.get("mode") == "add_pos":
        return
    handle_input(m)


# ---------------------------------------------------------------- callbacks
def handle_callback(cq):
    qid = cq["id"]
    data = cq.get("data", "")

    # popup buttons on the channel post (anyone can click)
    if data.startswith("p:"):
        try:
            _, did, bid = data.split(":")
            popup = find(did, bid)["value"]
        except Exception:
            call("answerCallbackQuery", callback_query_id=qid)
            return
        call("answerCallbackQuery", callback_query_id=qid, text=popup[:200], show_alert=True)
        return

    # vote buttons (anyone can click)
    if data.startswith("v:"):
        try:
            _, vdid, vbid = data.split(":")
            d = drafts[vdid]
            b = find(vdid, vbid)
            u = cq["from"]
            uid = str(u["id"])
            name = (u.get("first_name", "") + " " + u.get("last_name", "")).strip() or "—"
            prev = None
            for row in d["rows"]:
                for x in row:
                    if x["kind"] == "vote" and uid in x.get("votes", {}):
                        prev = x
            if prev is b:
                del b["votes"][uid]
                msg = "رأیت برداشته شد"
            else:
                if prev:
                    del prev["votes"][uid]
                b.setdefault("votes", {})[uid] = {"n": name, "u": u.get("username", "")}
                msg = "✅ رأی تو ثبت شد"
            save()
            push_markups(vdid)
        except Exception:
            msg = None
        call("answerCallbackQuery", callback_query_id=qid, **({"text": msg} if msg else {}))
        return

    if cq["from"]["id"] != acting():
        call("answerCallbackQuery", callback_query_id=qid)
        return

    p0 = data.split(":")
    if p0[0] in ("ep", "tp") and not can("manual"):
        call("answerCallbackQuery", callback_query_id=qid, text="⛔ دسترسی این بخش رو نداری", show_alert=True)
        return
    if p0[0] in ("ep", "tp", "ig"):
        note_mid = cq["message"]["message_id"]
        call("answerCallbackQuery", callback_query_id=qid) if p0[0] != "tp" else None
        if p0[0] == "ig":
            call("deleteMessage", chat_id=acting(), message_id=note_mid)
            return
        did0 = existing_draft(p0[1])
        if p0[0] == "ep":
            state.clear()
            call("deleteMessage", chat_id=acting(), message_id=note_mid)
            open_editor(did0)
            return
        # tp: apply the saved template right away
        apply_template(did0)
        r = call("editMessageReplyMarkup", chat_id=chan(), message_id=drafts[did0]["cmid"],
                 reply_markup=build_markup(did0))
        if r.get("ok") or "not modified" in err(r):
            drafts[did0]["published"] = True
            save()
            call("answerCallbackQuery", callback_query_id=qid, text="✅ قالب روی پست اعمال شد")
            call("deleteMessage", chat_id=acting(), message_id=note_mid)
        else:
            call("answerCallbackQuery", callback_query_id=qid, text=("⚠️ " + err(r))[:200], show_alert=True)
        return

    if p0[0] in ADMIN_CMDS:
        if not is_owner():
            call("answerCallbackQuery", callback_query_id=qid, text="⛔ فقط صاحب بات", show_alert=True)
            return
        handle_admin_cb(cq, p0)
        return
    need = perm_needed(p0)
    if need and not can(need):
        call("answerCallbackQuery", callback_query_id=qid, text="⛔ دسترسی این بخش رو نداری", show_alert=True)
        return

    if ui.get("view"):
        call("deleteMessage", chat_id=acting(), message_id=ui["view"])
        ui["view"] = None
    ui["panel"] = cq["message"]["message_id"]
    state.clear()
    p = data.split(":")
    cmd = p[0]
    did = p[1] if len(p) > 1 else None
    bid = p[2] if len(p) > 2 else None
    alert = None

    if cmd.startswith("sx"):
        scope = did
        if scope != "g" and (scope not in drafts or dchat(drafts[scope]) != acting()):
            show(screen_main())
            call("answerCallbackQuery", callback_query_id=qid)
            return
        note = ""
        if cmd == "sxo":
            cfg_set(scope, "on", not sig_scope_cfg(scope)["on"])
        elif cmd == "sxl":
            cfg_set(scope, "link", not sig_scope_cfg(scope)["link"])
        elif cmd == "sxp":
            cfg_set(scope, "pos", "top" if sig_scope_cfg(scope)["pos"] != "top" else "bottom")
        elif cmd == "sxc":
            cfg_set(scope, "emojis", "")
        elif cmd == "sxr" and scope != "g":
            drafts[scope].pop("sigcfg", None)
            drafts[scope].pop("nosig", None)
            save()
        elif cmd == "sxg" and scope != "g":
            c = sig_cfg(drafts[scope])
            for k in ("on", "text", "emojis", "link", "pos"):
                cfg_set("g", k, c[k])
            note = "✅ به‌عنوان پیش‌فرض همه‌ی پست‌ها ذخیره شد"
        elif cmd in ("sxt", "sxe"):
            state.update(mode="psig_text" if cmd == "sxt" else "psig_emoji", did=scope)
            prompt = (f"متن امضا رو بفرست (مثلاً {def_sig()}):" if cmd == "sxt" else
                      "ایموجی‌هایی که زیر امضا بیاد رو بفرست (مثلاً 🎧🔥):")
            show(screen_prompt(prompt, f"sx:{scope}"))
            call("answerCallbackQuery", callback_query_id=qid)
            return
        if scope != "g" and cmd != "sx":
            e = refresh_preview_full(scope)
            note = note or ("✅ ذخیره شد" if e == "" else (e or "✅ ذخیره شد (پیش‌نمایش آپدیت نشد)"))
        show(screen_sig(scope, note))
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "q":
        show(screen_queue())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "qn":
        q = queue_list()
        if not q:
            call("answerCallbackQuery", callback_query_id=qid, text="صف خالیه", show_alert=True)
            return
        ok, msg = publish_draft(q[0])
        show(screen_queue("✅ اولی صف منتشر شد" if ok else msg))
        call("answerCallbackQuery", callback_query_id=qid, text=msg[:200])
        return
    if cmd == "qs":
        state.update(mode="set_slots")
        show(screen_prompt("ساعت‌های انتشار رو با فاصله بفرست (به وقت منطقه‌ی زمانی خودت).\n"
                           "مثال: 08:00 20:00\nحداکثر ۸ ساعت.", "q"))
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "qz":
        show(screen_tz())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "tz":
        settings["tz"] = int(did)
        save_settings()
        mark_passed_slots()
        show(screen_tz())
        call("answerCallbackQuery", callback_query_id=qid, text="✅ ذخیره شد")
        return
    if cmd == "tzc":
        state.update(mode="set_tz")
        show(screen_prompt("اختلاف با UTC رو بفرست، مثلاً +3:30 یا 3.5 یا -5", "qz"))
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "sgs":
        settings["sig_on"] = not settings.get("sig_on", True)
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "sgm":
        settings["sig_manual"] = not settings.get("sig_manual", False)
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "sgt":
        state.update(mode="set_sig")
        show(screen_prompt(f"متن امضا رو بفرست (مثلاً {def_sig()}). به‌صورت لینک کانال زیر پست‌ها میاد:", "st"))
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "ak":
        settings["ask_buttons"] = not settings.get("ask_buttons", True)
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "tpd":
        settings.pop("template", None)
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid, text="قالب حذف شد")
        return
    if cmd == "rxl":
        show(screen_rx_list())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "nt":
        settings["notify"] = not settings.get("notify", True)
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "st":
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return
    if cmd == "ar":
        settings["auto_reaction"] = None if did == "off" else AR_CHOICES[int(did)]
        save_settings()
        show(screen_settings())
        call("answerCallbackQuery", callback_query_id=qid)
        return

    if did is not None and did in drafts and dchat(drafts[did]) != acting():
        call("answerCallbackQuery", callback_query_id=qid, text="⛔ این پست مال تو نیست", show_alert=True)
        return
    if did is not None and did not in drafts:
        show(screen_main())
        call("answerCallbackQuery", callback_query_id=qid, text="این پیش‌نویس وجود نداره")
        return

    if cmd == "m":
        show(screen_main())
    elif cmd == "new":
        state.update(mode="content_new")
        show(screen_prompt("📥 محتوای پست رو بفرست (متن، عکس، ویدیو، آهنگ ...).\n"
                           "برای ایموجی پرمیوم، با اکانت پرمیوم خودت بفرست.", "m"))
    elif cmd == "list":
        show(screen_list())
    elif cmd == "o":
        open_editor(did)
    elif cmd == "cx":
        show(screen_draft(did))
    elif cmd == "bt":
        show(screen_btns(did))
    elif cmd == "sc":
        show(screen_sched(did))
    elif cmd == "tpa":
        apply_template(did)
        show(screen_btns(did, refresh_preview(did) or "✅ قالب اعمال شد"))
    elif cmd == "bx":
        drafts[did]["rows"] = []
        save()
        show(screen_btns(did, refresh_preview(did) or "🧹 همه‌ی دکمه‌ها حذف شد"))
    elif cmd == "cont":
        state.update(mode="content_replace", did=did)
        show(screen_prompt("📥 محتوای جدید رو بفرست:", f"cx:{did}"))
    elif cmd == "add":
        show(screen_kind(did))
    elif cmd == "k":
        state.update(mode="add_label", did=did, kind=p[2])
        show(screen_prompt("متن روی دکمه رو بفرست:", f"bt:{did}"))
    elif cmd == "pos":
        btn = PENDING.pop(did, None)
        if btn:
            add_button(did, btn, p[2] == "same")
            note = refresh_preview(did) or "✅ دکمه اضافه شد"
        else:
            note = ""
        show(screen_btns(did, note))
    elif cmd == "sel":
        show(screen_buttons(did))
    elif cmd == "b":
        show(screen_button(did, bid))
    elif cmd == "el":
        state.update(mode="edit_label", did=did, bid=bid)
        show(screen_prompt("متن جدید دکمه رو بفرست:", f"b:{did}:{bid}"))
    elif cmd == "ev":
        state.update(mode="edit_value", did=did, bid=bid)
        show(screen_prompt("مقدار جدید رو بفرست (لینک یا متن پاپ‌آپ):", f"b:{did}:{bid}"))
    elif cmd == "ek":
        b = find(did, bid)
        b["kind"] = "pop" if b["kind"] == "url" else "url"
        b["value"] = ""
        save()
        state.update(mode="edit_value", did=did, bid=bid)
        show(screen_prompt("لینک رو بفرست:" if b["kind"] == "url" else "متن پاپ‌آپ رو بفرست:",
                           f"b:{did}:{bid}"))
    elif cmd == "vl":
        show(screen_voters(did, bid))
    elif cmd == "vr":
        find(did, bid)["votes"] = {}
        save()
        push_markups(did)
        show(screen_button(did, bid, "♻️ رأی‌ها ریست شد"))
    elif cmd == "ec":
        show(screen_color(did, bid))
    elif cmd == "c":
        b = find(did, bid)
        b["style"] = None if p[3] == "none" else p[3]
        save()
        show(screen_button(did, bid, refresh_preview(did) or "✅ رنگ تغییر کرد"))
    elif cmd == "ee":
        state.update(mode="edit_emoji", did=did, bid=bid)
        show(screen_prompt("😀 یه ایموجی پرمیوم بفرست (فقط خود ایموجی):", f"b:{did}:{bid}"))
    elif cmd == "eem":
        find(did, bid)["emoji"] = None
        save()
        show(screen_button(did, bid, refresh_preview(did) or "✅ ایموجی حذف شد"))
    elif cmd == "del":
        d = drafts[did]
        d["rows"] = [[b for b in row if b["id"] != int(bid)] for row in d["rows"]]
        d["rows"] = [row for row in d["rows"] if row]
        save()
        show(screen_btns(did, refresh_preview(did) or "🗑 دکمه حذف شد"))
    elif cmd == "pub":
        ok, alert = publish_draft(did)
        alert = alert[:200]
        if ok:
            show(screen_draft(did, "✅ منتشر شد"))
    elif cmd == "qa":
        d = drafts[did]
        d["queued"] = True
        d.pop("at", None)
        d["q_order"] = max([x.get("q_order", 0) for x in drafts.values()] + [0]) + 1
        save()
        log_act(f"افزودن به صف #{did}")
        show(screen_sched(did, "✅ به صف اضافه شد"))
    elif cmd == "qr":
        drafts[did]["queued"] = False
        save()
        show(screen_sched(did, "از صف خارج شد"))
    elif cmd == "qm":
        q = queue_list()
        if did in q:
            i = q.index(did)
            j = i - 1 if bid == "up" else i + 1
            if 0 <= j < len(q):
                a_, b_ = drafts[q[i]], drafts[q[j]]
                a_["q_order"], b_["q_order"] = b_.get("q_order", 0), a_.get("q_order", 0)
                if a_["q_order"] == b_["q_order"]:
                    a_["q_order"] += 1 if bid == "down" else -1
                save()
        show(screen_sched(did))
    elif cmd == "at":
        state.update(mode="set_at", did=did)
        show(screen_prompt(f"زمان انتشار رو بفرست ({tz_label()}، الان {now_local().strftime('%H:%M')}):\n"
                           "• فقط ساعت: 21:30\n• تاریخ و ساعت میلادی: 2026-12-25 21:30", f"sc:{did}"))
    elif cmd == "atx":
        drafts[did].pop("at", None)
        save()
        show(screen_sched(did, "زمان‌بندی لغو شد"))
    elif cmd == "sg":
        drafts[did]["nosig"] = not drafts[did].get("nosig", False)
        save()
        open_editor(did)
    elif cmd == "tpl":
        tpl = []
        for row in drafts[did]["rows"]:
            tpl.append([{k: v for k, v in b.items() if k not in ("id", "votes")} for b in row])
        settings["template"] = tpl
        save_settings()
        alert = "✅ قالب پیش‌فرض ذخیره شد"
    elif cmd == "upd":
        d = drafts[did]
        r = call("editMessageReplyMarkup", chat_id=chan(), message_id=d["cmid"],
                 reply_markup=build_markup(did))
        if r.get("ok") or "not modified" in err(r):
            alert = "✅ دکمه‌های کانال به‌روز شد"
            log_act(f"دکمه‌ها روی پست کانال اعمال شد (#{did})")
            d["published"] = True
            save()
            show(screen_draft(did, "✅ روی پست کانال اعمال شد"))
        else:
            alert = ("⚠️ " + err(r))[:200]
    elif cmd == "rm":
        show(("مطمئنی این پیش‌نویس حذف بشه؟",
              kb([B("✅ بله، حذف کن", f"rmy:{did}"), B("🔙 نه", f"cx:{did}")])))
    elif cmd == "rmy":
        d = drafts.pop(did)
        log_act(f"حذف پیش‌نویس #{did}")
        if d.get("pv"):
            call("deleteMessage", chat_id=acting(), message_id=d["pv"])
        save()
        show(screen_main())

    call("answerCallbackQuery", callback_query_id=qid, **({"text": alert, "show_alert": True} if alert else {}))


# ================================================================ admins: requests, permissions, docs
BOT = {"id": None, "username": ""}
wiz = {}       # request wizard of people who are not admins yet
gpanel = {}    # their panel message ids
ADMIN_CMDS = ("am", "au", "ay", "an", "pe", "pm", "pa", "pd", "vw", "al", "bn", "ax", "axy", "ntp")
GUEST_CMDS = ("gr", "gr1", "gc", "gw", "gi", "gv", "gh", "gp")
STATUS_ICON = {"active": "🟢", "pending": "⏳", "approved": "✅", "banned": "🚫",
               "rejected": "❌", "removed": "🗑"}
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")

PERM_OF = {}
for _perm, _cmds in {
    "post": "new cont pub rm rmy list",
    "btn": "bt add sel b el ev ek ec c ee eem del tpl tpa bx pos upd",
    "vote": "vl vr",
    "sched": "sc qa qr qm at atx q qn qs qz tz tzc",
    "stats": "rxl",
    "settings": "st ar nt ak sgm sgs sgt tpd",
}.items():
    for _c in _cmds.split():
        PERM_OF[_c] = _perm


def perm_needed(p):
    cmd = p[0]
    if cmd == "k":
        return "vote" if len(p) > 2 and p[2] == "vote" else "buttons"
    if cmd.startswith("sx"):
        return "settings" if len(p) > 1 and p[1] == "g" else "sig"
    return PERM_OF.get(cmd)


def bot_info():
    if BOT["id"] is None:
        r = call("getMe")
        if r.get("ok"):
            BOT["id"] = r["result"]["id"]
            BOT["username"] = r["result"].get("username", "")
    return BOT


def parse_channel(m):
    fo = m.get("forward_origin") or {}
    if fo.get("type") == "channel" and fo.get("chat"):
        return fo["chat"]["id"]
    fc = m.get("forward_from_chat")
    if fc and fc.get("type") == "channel":
        return fc["id"]
    t = (m.get("text") or "").strip()
    mm = re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,})(?:/\d+)?/?", t)
    if mm:
        return "@" + mm.group(1)
    if re.fullmatch(r"-100\d{6,}", t):
        return int(t)
    if re.fullmatch(r"@?[A-Za-z][A-Za-z0-9_]{3,}", t):
        return "@" + t.lstrip("@")
    return None


def channel_store(chat):
    return "@" + chat["username"] if chat.get("username") else str(chat["id"])


def check_channel(ref):
    """('ok'|'notfound'|'notchannel'|'notadmin'|'missing', chat, message)"""
    info = bot_info()
    r = call("getChat", chat_id=ref)
    if not r.get("ok"):
        return "notfound", None, "کانال پیدا نشد. آیدی رو چک کن (کانال خصوصی رو با فوروارد یا آیدی -100... بده)."
    chat = r["result"]
    if chat.get("type") != "channel":
        return "notchannel", chat, "این یه کانال نیست (گروه یا چت دیگه‌ایه)."
    r2 = call("getChatMember", chat_id=chat["id"], user_id=info["id"])
    res = r2.get("result", {}) if r2.get("ok") else {}
    status = res.get("status")
    if status not in ("administrator", "creator"):
        return "notadmin", chat, "بات هنوز توی کانال ادمین نیست."
    missing = []
    if status == "administrator":
        if not res.get("can_post_messages"):
            missing.append("Post messages")
        if not res.get("can_edit_messages"):
            missing.append("Edit messages of others")
    if missing:
        return "missing", chat, "دسترسی‌های ناقص بات: " + "، ".join(missing)
    return "ok", chat, ""


def channel_in_use(store, exclude=None):
    key = store.lower()
    if chan_of_owner().lower() == key:
        return True
    return any(str(r.get("channel", "")).lower() == key for u, r in USERS.items()
               if u != str(exclude) and r.get("status") in ("active", "banned", "approved"))


def chan_of_owner():
    return CHANNEL


# ---------------------------------------------------------------- guest side (not an admin yet)
def guest_show(uid, screen, mid=None):
    text, markup = screen
    key = str(uid)
    mid = mid or gpanel.get(key)
    if mid:
        r = call("editMessageText", chat_id=uid, message_id=mid, text=text, reply_markup=markup)
        if r.get("ok") or "not modified" in err(r):
            gpanel[key] = mid
            return
    r = call("sendMessage", chat_id=uid, text=text, reply_markup=markup)
    if r.get("ok"):
        gpanel[key] = r["result"]["message_id"]


def guest_fresh(uid, screen):
    key = str(uid)
    if gpanel.get(key):
        call("deleteMessage", chat_id=uid, message_id=gpanel[key])
        gpanel[key] = None
    guest_show(uid, screen)


def screen_guest_home(uid):
    rec = USERS.get(str(uid))
    st = rec.get("status") if rec else None
    lines = ["🎛 پنل مدیریت کانال", "\nاین بات برای مدیریت کانال‌هاست. برای استفاده باید ادمین بشی."]
    rows = []
    if st == "banned":
        lines.append("\n🚫 دسترسی تو مسدود شده.")
    elif st == "pending":
        lines.append("\n⏳ درخواستت ارسال شده و منتظر تأیید صاحب بات هست.")
        rows.append([B("❌ لغو درخواست", "gc")])
    elif st == "approved":
        lines.append("\n✅ درخواستت تأیید شده. تنظیمات رو کامل کن.")
        rows.append([B("▶️ ادامه‌ی تنظیمات", "gw")])
    elif st in ("rejected", "removed"):
        lines.append("\n❌ درخواست یا دسترسی قبلی تو بسته شده.")
        rows.append([B("🔁 درخواست دوباره", "gr")])
    else:
        rows.append([B("🙋 درخواست ادمینی", "gr")])
    return "\n".join(lines), kb(*rows)


def screen_guest_agree():
    return ("🙋 درخواست ادمینی\n\n"
            "• اول صاحب بات درخواستت رو تأیید می‌کنه.\n"
            "• بعد آیدی عددی و کانالت رو می‌گیرم و ازت می‌خوام بات رو توی کانالت ادمین کنی.\n"
            "• صاحب بات دسترسی‌هات رو کنترل می‌کنه و می‌تونه پست‌هایی که می‌سازی و گزارش فعالیتت رو ببینه.\n\n"
            "موافقی؟",
            kb([B("✅ موافقم، درخواست بده", "gr1")], [B("❌ انصراف", "gh")]))


def g_prompt(text):
    return text, kb([B("❌ انصراف", "gh")])


def g_id_screen(uid):
    return (f"مرحله ۱ از ۳: آیدی عددی\n\nآیدی عددی اکانتی که الان باهاش چت می‌کنی: {uid}\n"
            "همین رو تأیید کن (یا آیدی عددیت رو بفرست).",
            kb([B(f"✅ آیدی من درسته ({uid})", "gi")], [B("❌ انصراف", "gh")]))


def g_channel_screen():
    return g_prompt("مرحله ۲ از ۳: کانال\n\nیکی از این‌ها رو بفرست:\n• @username کانال\n• لینک t.me/username\n"
                    "• آیدی عددی (شبیه -100123...)\n• یه پست از کانال رو فوروارد کن")


def g_admin_screen(msg):
    u = bot_info().get("username", "")
    return (f"مرحله ۳ از ۳: بات رو ادمین کن\n\n⚠️ {msg}\n\n"
            f"بات @{u} رو توی کانالت ادمین کن با این دسترسی‌ها:\n• Post messages\n• Edit messages of others\n\n"
            "بعدش «بررسی دوباره» رو بزن.",
            kb([B("🔄 بررسی دوباره", "gv")], [B("❌ انصراف", "gh")]))


def g_verify(uid):
    key = str(uid)
    w = wiz[key]
    code, chat, msg = check_channel(w["ref"])
    if code in ("notfound", "notchannel"):
        w["step"] = "channel"
        guest_show(uid, g_prompt(f"⚠️ {msg}\n\nدوباره کانال رو بفرست:"))
        return
    store = channel_store(chat)
    if channel_in_use(store, exclude=uid):
        w["step"] = "channel"
        guest_show(uid, g_prompt("⚠️ این کانال قبلاً برای کس دیگه‌ای ثبت شده.\nکانال دیگه‌ای بفرست:"))
        return
    if code != "ok":
        w["step"] = "notadmin"
        guest_show(uid, g_admin_screen(msg))
        return
    rec = USERS[key]
    rec.update(status="active", channel=store, channel_title=chat.get("title", ""), activated=time.time())
    rec.setdefault("perms", dict(DEFAULT_PERMS))
    save_users()
    wiz.pop(key, None)
    call("sendMessage", chat_id=OWNER,
         text=f"✅ ادمین جدید فعال شد\n\n👤 {rec.get('name')} @{rec.get('username') or '-'} [{uid}]\n"
              f"📣 {chat.get('title', '')} ({store})\n\nدسترسی‌هاش رو تنظیم کن:",
         reply_markup=kb([B("🔐 دسترسی‌ها", f"pe:{uid}")]))
    guest_show(uid, ("🎉 همه‌چیز آماده‌ست! حالا می‌تونی از پنل استفاده کنی.\n"
                     "(دسترسی‌هات رو صاحب بات تنظیم می‌کنه.)", kb([B("🎛 باز کردن پنل", "gp")])))


def guest_message(m):
    uid = m["from"]["id"]
    key = str(uid)
    text = (m.get("text") or "").strip()
    if text.startswith("/start") or key not in wiz:
        wiz.pop(key, None)
        guest_fresh(uid, screen_guest_home(uid))
        return
    w = wiz[key]
    if w["step"] == "id":
        call("deleteMessage", chat_id=uid, message_id=m["message_id"])
        if text.translate(FA_DIGITS) == key:
            w["step"] = "channel"
            guest_show(uid, g_channel_screen())
        else:
            guest_show(uid, (f"⚠️ این آیدی با اکانتی که باهاش چت می‌کنی ({uid}) فرق داره.\n"
                             "باید آیدی همین اکانت باشه.", g_id_screen(uid)[1]))
    elif w["step"] in ("channel", "notadmin"):
        ref = parse_channel(m)
        if ref is None:
            guest_show(uid, g_prompt("⚠️ کانال رو تشخیص ندادم. @username، لینک t.me، آیدی -100... یا یه پست "
                                     "فوروارد‌شده بفرست:"))
            return
        w["ref"] = ref
        g_verify(uid)


def guest_callback(cq):
    qid = cq["id"]
    uid = cq["from"]["id"]
    key = str(uid)
    cmd = cq.get("data", "").split(":")[0]
    mid = cq["message"]["message_id"]
    gpanel[key] = mid
    rec = USERS.get(key)
    st = rec.get("status") if rec else None
    note = None
    try:
        if cmd == "gp":
            if is_active_admin(uid):
                call("deleteMessage", chat_id=uid, message_id=mid)
                gpanel[key] = None
                with ctx(uid):
                    state.clear()
                    fresh_panel(screen_main())
            else:
                guest_show(uid, screen_guest_home(uid))
        elif cmd == "gh":
            wiz.pop(key, None)
            guest_show(uid, screen_guest_home(uid))
        elif cmd == "gr":
            if st == "banned":
                note = "دسترسی تو مسدوده"
            elif st in (None, "rejected", "removed"):
                guest_show(uid, screen_guest_agree())
            else:
                guest_show(uid, screen_guest_home(uid))
        elif cmd == "gr1":
            if st not in (None, "rejected", "removed"):
                guest_show(uid, screen_guest_home(uid))
            else:
                u = cq["from"]
                name = (u.get("first_name", "") + " " + u.get("last_name", "")).strip() or "—"
                r = USERS.setdefault(key, {})
                r.update(name=name, username=u.get("username", ""), status="pending", created=time.time())
                save_users()
                sent = call("sendMessage", chat_id=OWNER,
                            text=f"📥 درخواست ادمینی\n\n👤 {name} @{u.get('username') or '-'}\n🆔 {uid}",
                            reply_markup=kb([B("✅ تأیید", f"ay:{uid}"), B("❌ رد", f"an:{uid}")]))
                guest_show(uid, ("✅ درخواستت ارسال شد. بعد از تأیید بهت خبر می‌دم.", kb()))
                if not sent.get("ok"):
                    note = "⚠️ صاحب بات هنوز بات رو استارت نکرده؛ بهش بگو /start بزنه."
        elif cmd == "gc":
            if st == "pending":
                USERS.pop(key, None) if not (rec or {}).get("log") else rec.update(status="removed")
                save_users()
            guest_show(uid, screen_guest_home(uid))
        elif cmd == "gw":
            if st != "approved":
                guest_show(uid, screen_guest_home(uid))
            else:
                wiz[key] = {"step": "id"}
                guest_show(uid, g_id_screen(uid))
        elif cmd == "gi" and key in wiz and wiz[key]["step"] == "id":
            wiz[key]["step"] = "channel"
            guest_show(uid, g_channel_screen())
        elif cmd == "gv" and key in wiz and wiz[key].get("ref") is not None:
            g_verify(uid)
        else:
            guest_show(uid, screen_guest_home(uid))
    finally:
        call("answerCallbackQuery", callback_query_id=qid, **({"text": note[:200], "show_alert": True} if note else {}))


# ---------------------------------------------------------------- owner side: manage admins
def link_of(chan_s):
    return f"https://t.me/{chan_s[1:]}" if str(chan_s).startswith("@") else ""


def user_drafts(uid):
    return {k: d for k, d in drafts.items() if dchat(d) == int(uid)}


def screen_admins():
    lines = ["👥 ادمین‌ها"]
    rows = []
    shown = [(u, r) for u, r in USERS.items() if r.get("status") in ("active", "pending", "approved", "banned")]
    if not shown:
        lines.append("\nهنوز ادمینی نداری. کسایی که بخوان ادمین بشن توی بات /start می‌زنن و درخواست می‌دن.")
    for u, r in shown[:25]:
        rows.append([B(f"{STATUS_ICON.get(r.get('status'), '')} {r.get('name', '?')} — {r.get('channel') or 'بدون کانال'}"[:60],
                       f"au:{u}")])
    on = settings_owner.get("notify_admin_pub", True)
    rows.append([B(f"🔔 اعلان انتشار ادمین‌ها: {'روشن ✅' if on else 'خاموش ⛔'}", "ntp")])
    rows.append([B("🏠 منو", "m")])
    return "\n".join(lines), kb(*rows)


def screen_admin_card(uid, note=""):
    r = USERS[uid]
    ds = user_drafts(uid)
    pub = sum(1 for d in ds.values() if d.get("published"))
    queued = sum(1 for d in ds.values() if d.get("queued") and not d.get("published"))
    perms = r.get("perms", {})
    lines = [f"👤 {r.get('name')} @{r.get('username') or '-'}", f"🆔 {uid}",
             f"وضعیت: {STATUS_ICON.get(r.get('status'), '')} {r.get('status')}"]
    if note:
        lines.insert(0, note + "\n")
    if r.get("channel"):
        lines.append(f"📣 {r.get('channel_title') or ''} ({r['channel']}) {link_of(r['channel'])}".strip())
    lines.append(f"\n📄 پست‌ها: {len(ds)} (منتشرشده: {pub}، توی صف: {queued})")
    lines.append("🔐 دسترسی‌ها: " + (" ".join(label.split()[0] for k, label in PERMS if perms.get(k)) or "هیچ"))
    rows = [[B("🔐 دسترسی‌ها", f"pe:{uid}"), B("📄 پست‌ها", f"pd:{uid}")],
            [B("🧾 گزارش فعالیت", f"al:{uid}")],
            [B("✅ رفع مسدودی" if r.get("status") == "banned" else "🚫 مسدود کردن", f"bn:{uid}"),
             B("🗑 حذف ادمین", f"ax:{uid}")],
            [B("🔙 بازگشت", "am")]]
    return "\n".join(lines), kb(*rows)


def screen_perms(uid):
    r = USERS[uid]
    perms = r.get("perms", {})
    rows = [[B(f"{'✅' if perms.get(k) else '⛔'} {label}", f"pm:{uid}:{k}")] for k, label in PERMS]
    rows.append([B("✅ همه", f"pa:{uid}:all"), B("⛔ هیچ‌کدوم", f"pa:{uid}:none")])
    rows.append([B("🔙 بازگشت", f"au:{uid}")])
    return (f"🔐 دسترسی‌های {r.get('name')}\n\nبا زدن هر مورد روشن/خاموش می‌شه (همون لحظه اعمال می‌شه).",
            kb(*rows))


def screen_docs(uid):
    ds = user_drafts(uid)
    rows = []
    for did in sorted(ds, key=int, reverse=True)[:15]:
        d = ds[did]
        mark = "✅" if d.get("published") else ("📥" if d.get("queued") else ("⏰" if d.get("at") else "📝"))
        rows.append([B(f"{mark} #{did} {d.get('snip', '')[:25]}", f"vw:{did}")])
    rows.append([B("🔙 بازگشت", f"au:{uid}")])
    return (f"📄 پست‌های {USERS[uid].get('name')}" + ("" if ds else "\n\nهنوز پستی نساخته."), kb(*rows))


def screen_view(did):
    d = drafts[did]
    uid = str(dchat(d))
    r = USERS.get(uid, {})
    lines = [f"👁 پست #{did} از {r.get('name', uid)}", f"محتوا: {d.get('snip', '')}",
             f"دکمه‌ها: {sum(len(x) for x in d['rows'])}"]
    if d.get("published"):
        lines.append("وضعیت: ✅ منتشر شده" + (f"\n{link_of(d['chan'])}/{d['cmid']}" if str(d.get("chan", "")).startswith("@") else ""))
    elif d.get("queued"):
        lines.append("وضعیت: 📥 توی صف")
    elif d.get("at"):
        lines.append(f"وضعیت: ⏰ زمان‌بندی برای {fmt_ts(d['at'])}")
    else:
        lines.append("وضعیت: 📝 پیش‌نویس")
    return "\n".join(lines), kb([B("🔙 بازگشت", f"pd:{uid}")])


def screen_log(uid):
    log = USERS[uid].get("log", [])[-20:]
    lines = [f"🧾 گزارش فعالیت {USERS[uid].get('name')}\n"]
    for ts, text in reversed(log):
        lines.append(f"{fmt_ts(ts)}  {text}")
    if not log:
        lines.append("هنوز فعالیتی ثبت نشده.")
    return "\n".join(lines), kb([B("🔙 بازگشت", f"au:{uid}")])


def handle_admin_cb(cq, p):
    qid = cq["id"]
    mid = cq["message"]["message_id"]
    cmd = p[0]
    a = p[1] if len(p) > 1 else None
    b = p[2] if len(p) > 2 else None
    note = None
    alert = False

    if cmd in ("ay", "an"):
        r = USERS.get(a)
        if not r or r.get("status") != "pending":
            note, alert = "این درخواست دیگه معتبر نیست", True
        elif cmd == "ay":
            r["status"] = "approved"
            r.setdefault("perms", dict(DEFAULT_PERMS))
            save_users()
            call("sendMessage", chat_id=int(a), text="🎉 درخواستت تأیید شد! حالا تنظیمات رو کامل کن.",
                 reply_markup=kb([B("▶️ شروع تنظیمات", "gw")]))
            call("editMessageText", chat_id=OWNER, message_id=mid,
                 text=f"✅ تأیید شد: {r.get('name')} [{a}]\nوقتی کانالش رو وارد کرد بهت خبر می‌دم.",
                 reply_markup=kb([B("🔐 دسترسی‌ها", f"pe:{a}")]))
        else:
            r["status"] = "rejected"
            save_users()
            call("sendMessage", chat_id=int(a), text="❌ متأسفانه درخواستت رد شد.")
            call("editMessageText", chat_id=OWNER, message_id=mid, text=f"❌ رد شد: {r.get('name')} [{a}]")
        call("answerCallbackQuery", callback_query_id=qid,
             **({"text": note, "show_alert": alert} if note else {}))
        return

    if ui.get("view") and cmd != "vw":
        call("deleteMessage", chat_id=OWNER, message_id=ui["view"])
        ui["view"] = None
    ui["panel"] = mid
    state.clear()
    if a is not None and cmd not in ("vw",) and a not in USERS:
        show(screen_admins())
        call("answerCallbackQuery", callback_query_id=qid)
        return

    if cmd == "am":
        show(screen_admins())
    elif cmd == "au":
        show(screen_admin_card(a))
    elif cmd == "pe":
        show(screen_perms(a))
    elif cmd == "pm":
        perms = USERS[a].setdefault("perms", dict(DEFAULT_PERMS))
        perms[b] = not perms.get(b, False)
        save_users()
        show(screen_perms(a))
    elif cmd == "pa":
        USERS[a]["perms"] = {k: (b == "all") for k, _ in PERMS}
        save_users()
        show(screen_perms(a))
    elif cmd == "pd":
        show(screen_docs(a))
    elif cmd == "vw":
        d = drafts.get(a)
        if not d:
            note, alert = "این پست دیگه وجود نداره", True
        else:
            with ctx(dchat(d)):
                r, _ = deliver(a, OWNER)
            if r.get("ok"):
                ui["view"] = r["result"]["message_id"]
            else:
                note, alert = ("⚠️ " + err(r))[:200], True
            show(screen_view(a))
    elif cmd == "al":
        show(screen_log(a))
    elif cmd == "bn":
        r = USERS[a]
        if r.get("status") == "banned":
            r["status"] = "active" if r.get("channel") else "approved"
            call("sendMessage", chat_id=int(a), text="✅ دسترسی تو دوباره فعال شد.")
        else:
            r["status"] = "banned"
            states.pop(int(a), None)
            call("sendMessage", chat_id=int(a), text="🚫 دسترسی تو به بات مسدود شد.")
        save_users()
        show(screen_admin_card(a))
    elif cmd == "ax":
        show((f"مطمئنی دسترسی {USERS[a].get('name')} حذف بشه؟\nپست‌ها و گزارش‌هاش برای تو می‌مونن.",
              kb([B("✅ بله، حذف کن", f"axy:{a}"), B("🔙 نه", f"au:{a}")])))
    elif cmd == "axy":
        USERS[a]["status"] = "removed"
        states.pop(int(a), None)
        save_users()
        call("sendMessage", chat_id=int(a), text="🗑 دسترسی ادمینی تو حذف شد.")
        show(screen_admins())
    elif cmd == "ntp":
        settings_owner["notify_admin_pub"] = not settings_owner.get("notify_admin_pub", True)
        save_settings()
        show(screen_admins())
    call("answerCallbackQuery", callback_query_id=qid,
         **({"text": note, "show_alert": alert} if note else {}))


def route_message(m):
    if m.get("chat", {}).get("type") != "private" or "from" not in m:
        return
    uid = m["from"]["id"]
    if uid == OWNER or is_active_admin(uid):
        with ctx(uid):
            handle_message(m)
    else:
        guest_message(m)


def route_callback(cq):
    data = cq.get("data", "")
    uid = cq["from"]["id"]
    if data.startswith(("p:", "v:")):
        handle_callback(cq)
        return
    cmd = data.split(":")[0]
    if (uid == OWNER or is_active_admin(uid)) and cmd not in GUEST_CMDS:
        with ctx(uid):
            handle_callback(cq)
    else:
        guest_callback(cq)


PENDING = {}


def main():
    if not TOKEN:
        print("ERROR: Bot token is missing. Set TELEGRAM_BOT_TOKEN in the host Environment Variables.", flush=True)
        return
    if OWNER <= 0:
        print("ERROR: OWNER_ID must be your numeric Telegram user ID.", flush=True)
        return

    # Validate the token before starting polling; this makes hosting errors explicit.
    me = call("getMe")
    if not me.get("ok"):
        print("ERROR: Telegram getMe failed: " + err(me), flush=True)
        if "Unauthorized" in err(me):
            print("Check TELEGRAM_BOT_TOKEN. Revoke any token that was exposed and set the new token only in host variables.", flush=True)
        return
    BOT["id"] = me["result"]["id"]
    BOT["username"] = me["result"].get("username", "")
    print(f"Connected to Telegram bot: @{BOT['username']}", flush=True)

    offset = 0
    print("Bot is running... (press Ctrl+C to stop)", flush=True)
    if env("STARTUP_NOTICE"):
        call("sendMessage", chat_id=OWNER, text="✅ بات روشن شد. برای باز کردن پنل /start بزن.")
    while True:
        for uid_ in active_users():
            try:
                with ctx(uid_):
                    run_scheduler()
            except Exception as e:
                print("Scheduler error:", repr(e))
        res = call("getUpdates", offset=offset, timeout=20,
                   allowed_updates=["message", "callback_query", "channel_post",
                                    "message_reaction_count"])
        if not res.get("ok"):
            msg = err(res)
            print("Error:", msg)
            if "Unauthorized" in msg:
                print("-> The bot token is invalid or was revoked. Exiting.", flush=True)
                sys.exit(3)
            if "10060" in msg or "timed out" in msg or "unreachable" in msg.lower():
                print("-> Cannot reach Telegram. Turn on your VPN (full/system mode) "
                      "or set PROXY at the top of bot.py.")
            time.sleep(5)
            continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            try:
                if "message" in u:
                    route_message(u["message"])
                elif "callback_query" in u:
                    route_callback(u["callback_query"])
                elif "channel_post" in u:
                    cp = u["channel_post"]
                    owner_of = user_for_chat(cp.get("chat", {}))
                    if owner_of is not None:
                        with ctx(owner_of):
                            handle_channel_post(cp)
                elif "message_reaction_count" in u:
                    rc = u["message_reaction_count"]
                    owner_of = user_for_chat(rc.get("chat", {}))
                    if owner_of is not None:
                        with ctx(owner_of):
                            handle_rx(rc)
            except Exception as e:
                print("Handler error:", repr(e))


if __name__ == "__main__":
    main()
