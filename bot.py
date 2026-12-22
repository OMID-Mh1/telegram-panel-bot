import json
import os
import time
import urllib.request
import urllib.error

# ====== SETTINGS ======
TOKEN = "8283522134:AAHyaL9kwGUUG1U2WbbuqbgCuDcJKOmXR6Y"
OWNER = 1360855756
CHANNEL = "@omidaw"
# Proxy (only if Telegram is blocked and your VPN is a proxy-type app).
# Leave empty "" if your VPN works for the whole system.
# Example: PROXY = "http://127.0.0.1:10809"
PROXY = ""
# ======================

API = f"https://api.telegram.org/bot{TOKEN}"
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel_drafts.json")
drafts = json.load(open(DB, encoding="utf-8")) if os.path.exists(DB) else {}
SETTINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel_settings.json")
settings = json.load(open(SETTINGS, encoding="utf-8")) if os.path.exists(SETTINGS) else {}
POSTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channel_posts.json")
posts = json.load(open(POSTS, encoding="utf-8")) if os.path.exists(POSTS) else {}
AR_CHOICES = ["👍", "🔥", "🎉", "💯", "😍", "🤩", "👏", "🏆"]
state = {}            # current text-input step of the owner
ui = {"panel": None}  # message id of the control panel

COLORS = {"primary": "🔵 آبی", "success": "🟢 سبز", "danger": "🔴 قرمز", "none": "⚪ بدون رنگ"}


# ---------------------------------------------------------------- helpers
def save():
    with open(DB, "w", encoding="utf-8") as f:
        json.dump(drafts, f, ensure_ascii=False)


if PROXY:
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
else:
    opener = urllib.request.build_opener()   # uses the Windows system proxy if one is set


def save_settings():
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False)


def save_posts():
    for k in sorted(posts, key=int)[:-300]:   # keep only the last 300 posts
        del posts[k]
    with open(POSTS, "w", encoding="utf-8") as f:
        json.dump(posts, f, ensure_ascii=False)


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
    if CHANNEL.startswith("@"):
        return f"https://t.me/{CHANNEL[1:]}/{mid}"
    return ""


def call(method, **data):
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
def send_preview(did):
    d = drafts[did]
    if d.get("existing"):
        args = dict(chat_id=OWNER, from_chat_id=CHANNEL, message_id=d["cmid"])
    else:
        args = dict(chat_id=OWNER, from_chat_id=OWNER, message_id=d["mid"])
    mk = build_markup(did)
    if mk["inline_keyboard"]:
        args["reply_markup"] = mk
    r = call("copyMessage", **args)
    if r.get("ok"):
        d["pv"] = r["result"]["message_id"]
        save()
    return r


def refresh_preview(did):
    """Update the buttons of the preview message. Returns error text or ''."""
    d = drafts[did]
    if not d.get("pv"):
        return ""
    r = call("editMessageReplyMarkup", chat_id=OWNER, message_id=d["pv"],
             reply_markup=build_markup(did))
    if r.get("ok") or "not modified" in err(r):
        return ""
    return "⚠️ " + err(r)


def push_markups(did):
    """Update the buttons on the preview and on the channel post (used for live vote counts)."""
    d = drafts[did]
    mk = build_markup(did)
    for chat, mid in ((OWNER, d.get("pv")), (CHANNEL, d.get("cmid"))):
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
    if CHANNEL.startswith("@"):
        return chat.get("username", "").lower() == CHANNEL[1:].lower()
    return str(chat.get("id")) == str(CHANNEL)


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
        if str(d.get("cmid")) == mid:
            d["rx"] = new
            save()
    if changes and settings.get("notify", True):
        total = " · ".join(f"{r['e']} {r['n']}" for r in new) or "—"
        text = f"🔔 ریکشن جدید\n{p['t']}\n\n{' · '.join(changes)}\nمجموع: {total}"
        if post_link(mid):
            text += "\n" + post_link(mid)
        call("sendMessage", chat_id=OWNER, text=text, disable_notification=False)


seen_groups = set()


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
    # ask the owner what to do with the new post (buttons / template / ignore)
    if not settings.get("ask_buttons", True) or m.get("reply_markup"):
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
    call("sendMessage", chat_id=OWNER, text=text, reply_markup=kb(*rows))


def existing_draft(mid):
    """Draft attached to a post that already exists in the channel."""
    for k, d in drafts.items():
        if d.get("existing") and d.get("cmid") == int(mid):
            return k
    did = str(max([int(k) for k in drafts] + [0]) + 1)
    drafts[did] = {"mid": None, "existing": True, "cmid": int(mid), "rows": [],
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
    return ("🎛 پنل مدیریت پست‌ها",
            kb([B("➕ پست جدید", "new")], [B("📚 پیش‌نویس‌ها", "list")],
               [B("📊 آمار ریکشن پست‌ها", "rxl")],
               [B("⚙️ تنظیمات", "st")]))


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
    rows.append([B("🏠 منو", "m")])
    return (f"⚡ ریکشن خودکار بات: {cur or 'خاموش'}\n"
            "بات روی همه‌ی پست‌های جدید کانال (چه با پنل، چه خودت دستی) این ریکشن رو می‌ذاره.\n\n"
            f"🔔 اعلان ریکشن: {'روشن' if notify else 'خاموش'}\n"
            "هر بار که ریکشنی روی پست‌های کانال اضافه یا کم بشه، بات توی پیوی خبرت می‌کنه "
            "(با چند دقیقه تأخیر، و فقط تعداد، نه اسم).\n\n"
            f"📥 پرسیدن برای پست‌های جدید: {'روشن' if ask else 'خاموش'}\n"
            "وقتی خودت توی کانال پست می‌ذاری، بات توی پیوی می‌پرسه دکمه بذاره یا نه.\n"
            f"⚡ قالب پیش‌فرض: {(str(sum(len(r) for r in tpl)) + ' دکمه') if tpl else 'ندارد'}", kb(*rows))


def screen_list():
    rows = []
    for did in sorted(drafts, key=int, reverse=True)[:10]:
        d = drafts[did]
        n = sum(len(r) for r in d["rows"])
        mark = "✅" if d.get("published") else "📝"
        rows.append([B(f"{mark} #{did}  ({n} دکمه)", f"o:{did}")])
    rows.append([B("🏠 منو", "m")])
    return ("📚 پیش‌نویس‌ها" if drafts else "هنوز پیش‌نویسی نداری.", kb(*rows))


def screen_prompt(text, cancel):
    return text, kb([B("❌ لغو", cancel)])


def screen_draft(did, note=""):
    d = drafts[did]
    if d.get("existing"):
        lines = [f"🔗 دکمه برای پست کانال (#{d['cmid']})" + ("  (اعمال شده ✅)" if d.get("published") else "")]
        if post_link(d["cmid"]):
            lines.append(post_link(d["cmid"]))
    else:
        lines = [f"✏️ پیش‌نویس #{did}" + ("  (منتشر شده ✅)" if d.get("published") else "")]
    if note:
        lines.append("\n" + note)
    n = 0
    for row in d["rows"]:
        for b in row:
            n += 1
    lines.append(f"\nتعداد دکمه‌ها: {n}")
    if rx_line(d):
        lines.append(rx_line(d) + "\n(ممکنه چند دقیقه تأخیر داشته باشه)")
    rows = [[B("➕ افزودن دکمه", f"add:{did}")]]
    if n:
        rows.append([B("✏️ ویرایش دکمه‌ها", f"sel:{did}")])
    if n:
        rows.append([B("💾 ذخیره به‌عنوان قالب پیش‌فرض", f"tpl:{did}")])
    if d.get("existing"):
        rows.append([B("✅ اعمال دکمه‌ها روی پست کانال", f"upd:{did}")])
    else:
        rows.append([B("🔄 تغییر محتوای پست", f"cont:{did}")])
        if d.get("published") and d.get("cmid"):
            rows.append([B("🔄 به‌روزرسانی دکمه‌ها در کانال", f"upd:{did}")])
        rows.append([B("🚀 انتشار در کانال", f"pub:{did}")])
    last = [B("🏠 منو", "m")]
    if not d.get("published"):
        last.append(B("🗑 حذف پیش‌نویس", f"rm:{did}"))
    rows.append(last)
    return "\n".join(lines), kb(*rows)


def screen_kind(did):
    return ("نوع دکمه چیه؟",
            kb([B("🔗 لینک", f"k:{did}:url"), B("💬 پاپ‌آپ (نمایش متن)", f"k:{did}:pop")],
               [B("👍 لایک / رأی (با شمارنده)", f"k:{did}:vote")],
               [B("❌ لغو", f"cx:{did}")]))


def screen_pos(did):
    return ("دکمه کجا قرار بگیره؟",
            kb([B("⬇️ ردیف جدید", f"pos:{did}:new"), B("➡️ کنار آخرین دکمه", f"pos:{did}:same")],
               [B("❌ لغو", f"cx:{did}")]))


def screen_buttons(did):
    rows = []
    for row in drafts[did]["rows"]:
        rows.append([B({"url": "🔗 ", "pop": "💬 ", "vote": "👍 "}[b["kind"]] + b["text"], f"b:{did}:{b['id']}")
                     for b in row])
    rows.append([B("🔙 بازگشت", f"cx:{did}")])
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
        r = call("editMessageText", chat_id=OWNER, message_id=mid, text=text, reply_markup=markup)
        if r.get("ok") or "not modified" in err(r):
            ui["panel"] = mid
            return
    r = call("sendMessage", chat_id=OWNER, text=text, reply_markup=markup)
    if r.get("ok"):
        ui["panel"] = r["result"]["message_id"]


def fresh_panel(screen):
    """Delete the old panel and send a new one at the bottom of the chat."""
    if ui["panel"]:
        call("deleteMessage", chat_id=OWNER, message_id=ui["panel"])
        ui["panel"] = None
    show(screen)


def open_editor(did, note=""):
    d = drafts[did]
    if d.get("pv"):
        call("deleteMessage", chat_id=OWNER, message_id=d["pv"])
        d["pv"] = None
    r = send_preview(did)
    if not r.get("ok"):
        note = (note + "\n" if note else "") + "⚠️ " + err(r)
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
        show(screen_draft(did, refresh_preview(did) or "✅ دکمه اضافه شد"))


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
                           "cmid": None, "published": False, "snip": snippet(m)}
        else:
            drafts[did]["mid"] = mid
            drafts[did]["snip"] = snippet(m)
        save()
        state.clear()
        open_editor(did)
        return

    # all other modes need plain text; remove the user's message to keep chat clean
    if not text:
        return
    call("deleteMessage", chat_id=OWNER, message_id=mid)

    if mode == "add_label" and state["kind"] == "vote":
        finish_add(did, {"text": text, "kind": "vote", "value": "", "style": None,
                         "emoji": None, "votes": {}})

    elif mode == "add_label":
        state.update(mode="add_value", label=text)
        if state["kind"] == "url":
            show(screen_prompt("لینک رو بفرست (باید با https:// شروع بشه):", f"cx:{did}"))
        else:
            show(screen_prompt("متنی که با کلیک نمایش داده بشه رو بفرست (حداکثر ۲۰۰ کاراکتر):", f"cx:{did}"))

    elif mode == "add_value":
        if state["kind"] == "url" and not text.startswith(("http://", "https://", "tg://")):
            show(screen_prompt("⚠️ لینک باید با https:// یا tg:// شروع بشه. دوباره بفرست:", f"cx:{did}"))
            return
        btn = {"text": state["label"], "kind": state["kind"], "value": text[:200] if state["kind"] == "pop" else text,
               "style": None, "emoji": None}
        finish_add(did, btn)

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

    if cq["from"]["id"] != OWNER:
        call("answerCallbackQuery", callback_query_id=qid)
        return

    p0 = data.split(":")
    if p0[0] in ("ep", "tp", "ig"):
        note_mid = cq["message"]["message_id"]
        call("answerCallbackQuery", callback_query_id=qid) if p0[0] != "tp" else None
        if p0[0] == "ig":
            call("deleteMessage", chat_id=OWNER, message_id=note_mid)
            return
        did0 = existing_draft(p0[1])
        if p0[0] == "ep":
            state.clear()
            call("deleteMessage", chat_id=OWNER, message_id=note_mid)
            open_editor(did0)
            return
        # tp: apply the saved template right away
        apply_template(did0)
        r = call("editMessageReplyMarkup", chat_id=CHANNEL, message_id=drafts[did0]["cmid"],
                 reply_markup=build_markup(did0))
        if r.get("ok") or "not modified" in err(r):
            drafts[did0]["published"] = True
            save()
            call("answerCallbackQuery", callback_query_id=qid, text="✅ قالب روی پست اعمال شد")
            call("deleteMessage", chat_id=OWNER, message_id=note_mid)
        else:
            call("answerCallbackQuery", callback_query_id=qid, text=("⚠️ " + err(r))[:200], show_alert=True)
        return

    ui["panel"] = cq["message"]["message_id"]
    state.clear()
    p = data.split(":")
    cmd = p[0]
    did = p[1] if len(p) > 1 else None
    bid = p[2] if len(p) > 2 else None
    alert = None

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
    elif cmd == "cont":
        state.update(mode="content_replace", did=did)
        show(screen_prompt("📥 محتوای جدید رو بفرست:", f"cx:{did}"))
    elif cmd == "add":
        show(screen_kind(did))
    elif cmd == "k":
        state.update(mode="add_label", did=did, kind=p[2])
        show(screen_prompt("متن روی دکمه رو بفرست:", f"cx:{did}"))
    elif cmd == "pos":
        btn = PENDING.pop(did, None)
        if btn:
            add_button(did, btn, p[2] == "same")
            note = refresh_preview(did) or "✅ دکمه اضافه شد"
        else:
            note = ""
        show(screen_draft(did, note))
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
        show(screen_draft(did, refresh_preview(did) or "🗑 دکمه حذف شد"))
    elif cmd == "pub":
        d = drafts[did]
        args = dict(chat_id=CHANNEL, from_chat_id=OWNER, message_id=d["mid"])
        mk = build_markup(did)
        if mk["inline_keyboard"]:
            args["reply_markup"] = mk
        r = call("copyMessage", **args)
        if r.get("ok"):
            d["cmid"] = r["result"]["message_id"]
            d["published"] = True
            save()
            posts[str(d["cmid"])] = {"t": d.get("snip", f"پست #{did}"), "rx": []}
            save_posts()
            alert = "✅ در کانال منتشر شد"
            emoji = settings.get("auto_reaction")
            if emoji:
                r2 = call("setMessageReaction", chat_id=CHANNEL, message_id=d["cmid"],
                          reaction=[{"type": "emoji", "emoji": emoji}])
                if not r2.get("ok"):
                    alert += "\n⚠️ ریکشن خودکار: " + err(r2)
            show(screen_draft(did, "✅ منتشر شد"))
        else:
            alert = ("⚠️ " + err(r))[:200]
    elif cmd == "tpl":
        tpl = []
        for row in drafts[did]["rows"]:
            tpl.append([{k: v for k, v in b.items() if k not in ("id", "votes")} for b in row])
        settings["template"] = tpl
        save_settings()
        alert = "✅ قالب پیش‌فرض ذخیره شد"
    elif cmd == "upd":
        d = drafts[did]
        r = call("editMessageReplyMarkup", chat_id=CHANNEL, message_id=d["cmid"],
                 reply_markup=build_markup(did))
        if r.get("ok") or "not modified" in err(r):
            alert = "✅ دکمه‌های کانال به‌روز شد"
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
        if d.get("pv"):
            call("deleteMessage", chat_id=OWNER, message_id=d["pv"])
        save()
        show(screen_main())

    call("answerCallbackQuery", callback_query_id=qid, **({"text": alert, "show_alert": True} if alert else {}))


PENDING = {}


def main():
    offset = 0
    print("Bot is running... (press Ctrl+C to stop)")
    while True:
        res = call("getUpdates", offset=offset, timeout=60,
                   allowed_updates=["message", "callback_query", "channel_post",
                                    "message_reaction_count"])
        if not res.get("ok"):
            msg = err(res)
            print("Error:", msg)
            if "10060" in msg or "timed out" in msg or "unreachable" in msg.lower():
                print("-> Cannot reach Telegram. Turn on your VPN (full/system mode) "
                      "or set PROXY at the top of bot.py.")
            time.sleep(5)
            continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            try:
                if "message" in u and u["message"]["from"]["id"] == OWNER \
                        and u["message"]["chat"]["type"] == "private":
                    handle_message(u["message"])
                elif "callback_query" in u:
                    handle_callback(u["callback_query"])
                elif "channel_post" in u:
                    handle_channel_post(u["channel_post"])
                elif "message_reaction_count" in u:
                    handle_rx(u["message_reaction_count"])
            except Exception as e:
                print("Handler error:", repr(e))


if __name__ == "__main__":
    main()
