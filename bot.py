#!/usr/bin/env python3
"""
FUNKY SHOP — Telegram shop bot (standard library only, no pip installs needed).

Features
  • Commands: /start /shop /support /reviews /help
  • Opens the Mini App (funky colorful shop)
  • Receives the cart from the Mini App and sends a USDT payment message
    (product list, price, USDT address, "✅ I've Paid" button)
  • Inline buying:  @yourbot <search>  -> pick a product -> get a pay message
  • Long-polling, so no public webhook/server is required

Run
  export BOT_TOKEN="123456:YOUR_BOT_TOKEN_HERE"         # your @BotFather token
  export MINIAPP_URL="https://tomtg.vercel.app"   # the hosted index.html (HTTPS)
  export USDT_ADDRESS="TXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"  # TRC-20 address
  export ADMIN_ID="8421736410"              # (optional) your numeric Telegram id for order alerts
  export SUPPORT_HANDLE="@your_support"    # (optional) support contact
  python3 bot.py

Requires Python 3.7+. Nothing else.
"""

import os
import json
import time
import uuid
import urllib.parse
import urllib.request

# ----------------------------------------------------------------------------
# Load a local .env file (if present) so hosting needs no manual `export`.
# Format: KEY=value per line. Lines starting with # are ignored.
# ----------------------------------------------------------------------------
def _load_dotenv():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            # Don't override a variable already set in the real environment.
            os.environ.setdefault(key, val)

_load_dotenv()

# ----------------------------------------------------------------------------
# Config (from environment / .env — never hard-code your token in a shared file)
# ----------------------------------------------------------------------------
BOT_TOKEN      = os.environ.get("BOT_TOKEN", "").strip()
MINIAPP_URL    = "https://tgggt.vercel.app/"  # pinned to the live Vercel shop (ignores .env)
USDT_ADDRESS   = os.environ.get("USDT_ADDRESS", "YOUR_USDT_TRC20_ADDRESS_HERE").strip()
USDT_NETWORK   = os.environ.get("USDT_NETWORK", "TRC-20 (Tron)").strip()
ADMIN_ID       = os.environ.get("ADMIN_ID", "").strip()
SUPPORT_HANDLE = os.environ.get("SUPPORT_HANDLE", "").strip()

# Extra admins added here (besides ADMIN_ID from .env). Numeric Telegram ids.
EXTRA_ADMIN_IDS = ["9004621957"]
ADMIN_IDS = set()
for _a in [ADMIN_ID] + EXTRA_ADMIN_IDS:
    _a = str(_a).strip()
    if _a:
        ADMIN_IDS.add(_a)

# Customer-support contact shown in the Support section.
if not SUPPORT_HANDLE or SUPPORT_HANDLE == "@your_support":
    SUPPORT_HANDLE = "@RichNovenkiy"

if not BOT_TOKEN:
    raise SystemExit("ERROR: set BOT_TOKEN env var (get it from @BotFather).")

API = "https://api.telegram.org/bot%s/" % BOT_TOKEN

# ----------------------------------------------------------------------------
# Product catalog — loaded from miniapp/products.json (ONE source of truth that
# the website reads too). Edit that file by hand, or use the admin chat commands
# /list /add /del /setprice /rename /addcat /delcat /reload  (see /dbhelp).
# ----------------------------------------------------------------------------
PRODUCTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "miniapp", "products.json")

CATALOG = {"currency": "USDT", "categories": [], "products": [], "reviews": []}
CURRENCY = "USDT"
CATEGORIES = []
PRODUCTS = []
PRODUCT_BY_ID = {}
REVIEWS = []


def load_products():
    """(Re)load the catalog from products.json into the module globals."""
    global CATALOG, CURRENCY, CATEGORIES, PRODUCTS, PRODUCT_BY_ID, REVIEWS
    try:
        with open(PRODUCTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print("Could not read %s: %s" % (PRODUCTS_FILE, e))
        return False
    CATALOG = data
    CURRENCY = data.get("currency", "USDT")
    CATEGORIES = data.get("categories", [])
    PRODUCTS = data.get("products", [])
    PRODUCT_BY_ID = {p["id"]: p for p in PRODUCTS}
    REVIEWS = [(r.get("name", ""), r.get("text", "")) for r in data.get("reviews", [])]
    return True


def save_products():
    """Write the current catalog back to products.json (atomic)."""
    CATALOG["currency"] = CURRENCY
    CATALOG["categories"] = CATEGORIES
    CATALOG["products"] = PRODUCTS
    tmp = PRODUCTS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(CATALOG, f, ensure_ascii=False, indent=2)
        os.replace(tmp, PRODUCTS_FILE)
        return True
    except Exception as e:
        print("Could not write products.json: %s" % e)
        return False


load_products()

# ----------------------------------------------------------------------------
# User accounts — persisted to accounts.json (kept OUT of the miniapp folder so
# balances are never served on the public website). Each account:
#   { id, username, name, balance, created, orders, spent }
# ----------------------------------------------------------------------------
ACCOUNTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "accounts.json")
ACCOUNTS = {}


def load_accounts():
    global ACCOUNTS
    try:
        with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            ACCOUNTS = json.load(f)
    except Exception:
        ACCOUNTS = {}


def save_accounts():
    tmp = ACCOUNTS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ACCOUNTS, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ACCOUNTS_FILE)
    except Exception as e:
        print("Could not write accounts.json: %s" % e)


def get_account(user):
    """Return (creating if needed) the account for a Telegram user object."""
    if not user:
        return None
    uid = str(user.get("id"))
    acc = ACCOUNTS.get(uid)
    name = ((user.get("first_name") or "") + " " + (user.get("last_name") or "")).strip()
    if not acc:
        acc = {"id": uid, "username": user.get("username") or "", "name": name,
               "balance": 0, "created": int(time.time()), "orders": 0, "spent": 0}
        ACCOUNTS[uid] = acc
        save_accounts()
    else:
        if user.get("username"):
            acc["username"] = user.get("username")
        if name:
            acc["name"] = name
    return acc


def account_text(acc):
    since = time.strftime("%Y-%m-%d", time.gmtime(acc.get("created", 0)))
    uname = ("@" + acc["username"]) if acc.get("username") else "—"
    return ("💳 <b>Your account</b>\n\n"
            "ID: <code>%s</code>\n"
            "User: %s\n"
            "Name: %s\n"
            "━━━━━━━━━━━━━━\n"
            "💰 Balance: <b>%s %s</b>\n"
            "📦 Orders: %d · Spent: %s %s\n"
            "📅 Member since: %s" % (
                acc["id"], esc(uname), esc(acc.get("name") or "—"),
                acc.get("balance", 0), esc(CURRENCY),
                acc.get("orders", 0), acc.get("spent", 0), esc(CURRENCY), since))


load_accounts()

# ----------------------------------------------------------------------------
# Tiny Telegram API client (stdlib only)
# ----------------------------------------------------------------------------
def api(method, **params):
    data = {}
    for k, v in params.items():
        if v is None:
            continue
        data[k] = v if isinstance(v, str) else json.dumps(v)
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(API + method, data=body)
    try:
        with urllib.request.urlopen(req, timeout=65) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print("API error on %s: %s" % (method, e))
        return {"ok": False, "error": str(e)}


def send(chat_id, text, reply_markup=None, parse_mode="HTML", **kw):
    return api("sendMessage", chat_id=str(chat_id), text=text,
               parse_mode=parse_mode, reply_markup=reply_markup,
               disable_web_page_preview=True, **kw)


def notify_admins(text):
    """Send an alert to every admin."""
    for aid in ADMIN_IDS:
        send(aid, text)

# ----------------------------------------------------------------------------
# Keyboards
# ----------------------------------------------------------------------------
def main_reply_keyboard():
    # A reply-keyboard web_app button is what lets the Mini App send the cart
    # back to the bot via Telegram.WebApp.sendData().
    return {
        "keyboard": [
            [{"text": "🛍️ Open Shop", "web_app": {"url": MINIAPP_URL}}, {"text": "📜 Catalog"}],
            [{"text": "💳 Account"}, {"text": "✍️ Leave a review"}],
            [{"text": "⭐ Reviews"}, {"text": "🆘 Support"}, {"text": "❓ Help"}],
        ],
        "resize_keyboard": True,
    }


def inline_menu():
    return {"inline_keyboard": [
        [{"text": "🛍️ Open the Shop", "web_app": {"url": MINIAPP_URL}}],
        [{"text": "📜 View Catalog", "callback_data": "catalog"},
         {"text": "💳 Account", "callback_data": "account"}],
        [{"text": "⭐ Reviews", "callback_data": "reviews"},
         {"text": "✍️ Leave a review", "callback_data": "review"}],
        [{"text": "🆘 Support", "callback_data": "support"}],
        [{"text": "🔎 Buy inline (any chat)", "switch_inline_query": ""}],
    ]}


def pay_keyboard(order_id):
    return {"inline_keyboard": [
        [{"text": "💳 Pay with balance", "callback_data": "bal:" + order_id}],
        [{"text": "📋 Copy address", "callback_data": "copy:" + order_id}],
        [{"text": "✅ I've Paid", "callback_data": "paid:" + order_id}],
        [{"text": "❌ Cancel", "callback_data": "cancel:" + order_id}],
    ]}

# ----------------------------------------------------------------------------
# Message builders
# ----------------------------------------------------------------------------
def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


WELCOME = (
    "✦ <b>Welcome to FUNKY SHOP</b> ✦\n\n"
    "The brightest little shop on Telegram. Tap <b>🛍️ Open Shop</b> to browse, "
    "stack your cart, and pay in {cur} — quick and clean.\n\n"
    "Commands:\n"
    "/shop — open the mini app\n"
    "/reviews — what buyers say\n"
    "/support — reach a human\n"
    "/help — how it all works\n\n"
    "💡 You can also buy inline anywhere: type <code>@{bot} cap</code> in any chat."
)

HELP = (
    "❓ <b>How FUNKY SHOP works</b>\n\n"
    "1️⃣ Tap <b>🛍️ Open Shop</b> (or /shop) to launch the mini app.\n"
    "2️⃣ Browse categories: <b>CCC</b>, <b>Kein</b>, <b>BO Stuff</b>. Hit ➕ to add.\n"
    "3️⃣ Open your cart and press <b>⚡ PAY WITH USDT ⚡</b>.\n"
    "4️⃣ I'll send you an order with the <b>{net}</b> USDT address and amount.\n"
    "5️⃣ Send the USDT, then tap <b>✅ I've Paid</b>. We confirm & ship. 🎉\n\n"
    "🔎 <b>Inline buying:</b> type <code>@{bot} socks</code> in any chat to send a product card instantly.\n\n"
    "Need a hand? /support"
)


def order_text(items, total, order_id):
    lines = ["🧾 <b>Your Order</b>  <code>#%s</code>\n" % order_id]
    for it in items:
        lines.append("• %s %s ×%d — <b>%d %s</b>" % (
            it.get("emoji", "🛒"), esc(it["name"]), it["qty"],
            it["price"] * it["qty"], CURRENCY))
    lines.append("\n💰 <b>Total: %d %s</b>" % (total, CURRENCY))
    lines.append("🌐 Network: <b>%s</b>" % esc(USDT_NETWORK))
    lines.append("📬 Send exactly <b>%d %s</b> to:" % (total, CURRENCY))
    lines.append("<code>%s</code>" % esc(USDT_ADDRESS))
    lines.append("\n⚠️ Send only USDT on %s. After paying, tap <b>✅ I've Paid</b>." % esc(USDT_NETWORK))
    return "\n".join(lines)

# ----------------------------------------------------------------------------
# In-memory order store (swap for a DB if you want persistence)
# ----------------------------------------------------------------------------
ORDERS = {}  # order_id -> {items,total,chat_id,status}
REVIEW_WAIT = {}  # chat_id -> star rating, while we wait for the review text

# Reply-keyboard / menu labels that should NOT be captured as review text.
NAV_LABELS = {"🛍️ Open Shop", "📜 Catalog", "⭐ Reviews", "🆘 Support",
              "❓ Help", "✍️ Leave a review", "💳 Account"}


def stars_keyboard():
    return {"inline_keyboard": [[{"text": "⭐" * n, "callback_data": "rate:%d" % n}]
                                for n in (5, 4, 3, 2, 1)]}


def add_review(handle, stars, text):
    """Append a review to products.json. Reviews are ANONYMOUS — the buyer's
    username/name is never stored or shown, only the star rating."""
    stars = max(1, min(int(stars), 5))
    name = "Anonymous %s" % ("⭐" * stars)
    CATALOG.setdefault("reviews", []).append({"name": name, "text": text[:500]})
    REVIEWS.append((name, text[:500]))
    save_products()


def new_order_id():
    return uuid.uuid4().hex[:6].upper()


def user_label(u):
    """A readable buyer handle from a Telegram user object: '@name (Full Name)'."""
    if not u:
        return "unknown"
    name = ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip()
    uname = u.get("username")
    if uname and name:
        return "@%s (%s)" % (uname, name)
    if uname:
        return "@%s" % uname
    return name or ("id %s" % u.get("id", "?"))

# ----------------------------------------------------------------------------
# Handlers
# ----------------------------------------------------------------------------
def parse_start_cart(payload):
    """Decode a website deep-link cart: '<id>q<qty>' items joined by '-'."""
    items = []
    for chunk in payload.split("-"):
        if "q" not in chunk:
            continue
        pid, _, q = chunk.partition("q")
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            continue
        try:
            qty = int(q)
        except ValueError:
            qty = 1
        qty = max(1, min(qty, 999))
        items.append({"id": p["id"], "name": p["name"], "price": p["price"],
                      "qty": qty, "emoji": p["emoji"]})
    return items


def send_order(chat_id, items, buyer=None):
    total = sum(i["price"] * i["qty"] for i in items)
    order_id = new_order_id()
    ORDERS[order_id] = {"items": items, "total": total, "chat_id": chat_id,
                        "status": "pending", "buyer": buyer or "unknown"}
    send(chat_id, order_text(items, total, order_id), reply_markup=pay_keyboard(order_id))
    summary = ", ".join("%dx %s" % (i["qty"], i["name"]) for i in items)
    notify_admins("🆕 <b>New order</b> #%s\n%s\n<b>%d %s</b>\nfrom %s · chat <code>%s</code>\n↩️ reply: <code>/reply %s your message</code>" %
                  (order_id, esc(summary), total, CURRENCY, esc(buyer or "unknown"), chat_id, order_id))


def send_catalog(chat_id):
    """Show the catalog in chat — each product is a tap-to-order button."""
    if not PRODUCTS:
        send(chat_id, "🗂️ The catalog is empty right now.")
        return
    send(chat_id, "📜 <b>Catalog</b> — tap an item to order (pay in %s):" % esc(CURRENCY))
    for c in CATEGORIES:
        prods = [p for p in PRODUCTS if p["cat"] == c["id"]]
        if not prods:
            continue
        kb = {"inline_keyboard": [
            [{"text": "%s %s — %d %s" % (p.get("emoji", "🛒"), p["name"], p["price"], CURRENCY),
              "callback_data": "buy:" + p["id"]}]
            for p in prods
        ]}
        send(chat_id, "%s <b>%s</b>" % (c.get("emoji", ""), esc(c["name"])), reply_markup=kb)


ADMIN_CMDS = ("list", "add", "del", "setprice", "rename", "addcat", "delcat", "reload",
              "publish", "orders", "reply", "credit", "debit", "setbalance", "users", "dbhelp")


def is_admin(chat_id):
    return str(chat_id) in ADMIN_IDS


def handle_admin(chat_id, cmd, arg):
    """Admin-only product-database editing from chat. Writes products.json."""
    if cmd == "reload":
        ok = load_products()
        send(chat_id, "🔄 Reloaded — %d products." % len(PRODUCTS) if ok else "⚠️ Reload failed.")
        return
    if cmd in ("credit", "debit", "setbalance"):
        parts = arg.split()
        if len(parts) != 2:
            send(chat_id, "Usage: <code>/%s &lt;user_id&gt; &lt;amount&gt;</code>" % cmd)
            return
        uid, amt_s = parts[0].strip(), parts[1]
        try:
            amt = int(amt_s)
        except ValueError:
            send(chat_id, "Amount must be a whole number."); return
        acc = ACCOUNTS.get(uid)
        if not acc:
            acc = {"id": uid, "username": "", "name": "", "balance": 0,
                   "created": int(time.time()), "orders": 0, "spent": 0}
            ACCOUNTS[uid] = acc
        if cmd == "credit":
            acc["balance"] += amt
        elif cmd == "debit":
            acc["balance"] = max(0, acc["balance"] - amt)
        else:
            acc["balance"] = amt
        save_accounts()
        send(chat_id, "✅ %s — user <code>%s</code> balance is now <b>%s %s</b>." %
             (cmd, esc(uid), acc["balance"], esc(CURRENCY)))
        # Let the user know
        send(uid, "💳 Your balance was updated: <b>%s %s</b>." % (acc["balance"], esc(CURRENCY)))
        return
    if cmd == "users":
        if not ACCOUNTS:
            send(chat_id, "👥 No users yet.")
            return
        rows = list(ACCOUNTS.values())[-25:]
        lines = ["👥 <b>Users</b> — %d total\n" % len(ACCOUNTS)]
        for a in rows:
            who = ("@" + a["username"]) if a.get("username") else (a.get("name") or "—")
            lines.append("<code>%s</code> %s — 💰 <b>%s %s</b> · %d orders" %
                         (a["id"], esc(who), a.get("balance", 0), esc(CURRENCY), a.get("orders", 0)))
        lines.append("\nAdjust: /credit /debit /setbalance &lt;id&gt; &lt;amount&gt;")
        send(chat_id, "\n".join(lines))
        return
    if cmd == "reply":
        parts = arg.split(maxsplit=1)
        if len(parts) < 2:
            send(chat_id, "Usage: <code>/reply &lt;order_id&gt; &lt;message&gt;</code>\n"
                          "e.g. <code>/reply 5B67EE Your order is on the way 📦</code>")
            return
        oid = parts[0].lstrip("#").upper()
        text = parts[1]
        order = ORDERS.get(oid)
        if not order:
            send(chat_id, "No order <code>#%s</code> (orders reset when the bot restarts). Use /orders to see current ones." % esc(oid))
            return
        send(order["chat_id"],
             "💬 <b>Message from %s</b> · order <code>#%s</code>\n\n%s" % (esc(SUPPORT_HANDLE), oid, esc(text)))
        send(chat_id, "✅ Sent to %s (order #%s)." % (esc(order.get("buyer", "buyer")), oid))
        return
    if cmd == "orders":
        if not ORDERS:
            send(chat_id, "🧾 No orders yet.")
            return
        marks = {"pending": "🕓 pending", "claimed_paid": "💸 paid (verify)", "cancelled": "❌ cancelled"}
        recent = list(ORDERS.items())[-15:]
        lines = ["🧾 <b>Recent orders</b> (newest last)\n"]
        for oid, o in recent:
            summ = ", ".join("%dx %s" % (i["qty"], i["name"]) for i in o["items"])
            lines.append("<code>#%s</code> · %s\n   %s — <b>%d %s</b>\n   %s" % (
                oid, marks.get(o.get("status"), o.get("status", "?")),
                esc(summ), o["total"], esc(CURRENCY), esc(o.get("buyer", "?"))))
        send(chat_id, "\n".join(lines))
        return
    if cmd == "publish":
        send(chat_id, "🚀 Publishing the catalog to the website… (20–60s)")

        def _deploy():
            import subprocess
            miniapp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "miniapp")
            try:
                r = subprocess.run("npx vercel --prod --yes", cwd=miniapp, shell=True,
                                   capture_output=True, text=True, timeout=300)
                lines = (r.stdout + "\n" + r.stderr).strip().splitlines()
                url = next((ln.strip() for ln in reversed(lines) if "vercel.app" in ln), "")
                if r.returncode == 0:
                    send(chat_id, "✅ Website updated." + ("\n" + esc(url) if url else ""))
                else:
                    tail = esc("\n".join(lines[-6:])[:600])
                    send(chat_id, "⚠️ Deploy failed:\n<code>%s</code>" % tail)
            except Exception as e:
                send(chat_id, "⚠️ Could not publish: %s" % esc(str(e)))

        import threading
        threading.Thread(target=_deploy, daemon=True).start()
        return
    if cmd == "dbhelp":
        send(chat_id,
             "🛠️ <b>Manage products</b> (admin)\n"
             "/list — show the catalog\n"
             "/add &lt;cat&gt; &lt;id&gt; &lt;price&gt; &lt;name&gt;\n"
             "/setprice &lt;id&gt; &lt;price&gt;\n"
             "/rename &lt;id&gt; &lt;name&gt;\n"
             "/del &lt;id&gt;\n"
             "/addcat &lt;id&gt; &lt;Name&gt;  ·  /delcat &lt;id&gt;\n"
             "/reload — re-read products.json\n"
             "/publish — push the current catalog live to the website\n"
             "/orders — recent orders and their status\n"
             "/reply &lt;order_id&gt; &lt;message&gt; — message a customer in chat\n\n"
             "👥 <b>Accounts &amp; balances</b>\n"
             "/users — list users and balances\n"
             "/account &lt;user_id&gt; — view a user's account\n"
             "/credit &lt;user_id&gt; &lt;amount&gt; — add balance\n"
             "/debit &lt;user_id&gt; &lt;amount&gt; — subtract balance\n"
             "/setbalance &lt;user_id&gt; &lt;amount&gt; — set balance\n\n"
             "Chat edits take effect in the bot immediately; run /publish to update the web.")
        return
    if cmd == "list":
        lines = ["📦 <b>Catalog</b> — currency <b>%s</b>\n" % esc(CURRENCY)]
        for c in CATEGORIES:
            lines.append("%s <b>%s</b> <code>%s</code>" % (c.get("emoji", ""), esc(c["name"]), esc(c["id"])))
            for p in PRODUCTS:
                if p["cat"] == c["id"]:
                    lines.append("   <code>%s</code> %s — <b>%s %s</b>" %
                                 (esc(p["id"]), esc(p["name"]), p["price"], esc(CURRENCY)))
        lines.append("\n/dbhelp for editing commands.")
        send(chat_id, "\n".join(lines))
        return
    if cmd == "add":
        parts = arg.split(maxsplit=3)
        if len(parts) < 4:
            send(chat_id, "Usage: <code>/add &lt;cat&gt; &lt;id&gt; &lt;price&gt; &lt;name&gt;</code>\n"
                          "e.g. <code>/add bo bo500 2800 Bo Peeps 500g</code>")
            return
        cat, pid, price_s, name = parts
        if not any(c["id"] == cat for c in CATEGORIES):
            send(chat_id, "No category <code>%s</code>. Create it: <code>/addcat %s Name</code>" %
                 (esc(cat), esc(cat)))
            return
        try:
            price = int(price_s)
        except ValueError:
            send(chat_id, "Price must be a whole number.")
            return
        emoji = next((c.get("emoji", "🛒") for c in CATEGORIES if c["id"] == cat), "🛒")
        existing = PRODUCT_BY_ID.get(pid)
        if existing:
            existing.update({"cat": cat, "name": name, "price": price})
        else:
            p = {"id": pid, "cat": cat, "name": name, "desc": "", "price": price, "emoji": emoji}
            PRODUCTS.append(p)
            PRODUCT_BY_ID[pid] = p
        save_products()
        send(chat_id, "✅ Saved <code>%s</code> — %s %s. Redeploy the site to update the web." %
             (esc(pid), price, esc(CURRENCY)))
        return
    if cmd == "del":
        pid = arg.strip()
        if pid in PRODUCT_BY_ID:
            PRODUCTS[:] = [p for p in PRODUCTS if p["id"] != pid]
            PRODUCT_BY_ID.pop(pid, None)
            save_products()
            send(chat_id, "🗑️ Removed <code>%s</code>." % esc(pid))
        else:
            send(chat_id, "No product <code>%s</code>." % esc(pid))
        return
    if cmd == "setprice":
        parts = arg.split()
        if len(parts) != 2:
            send(chat_id, "Usage: <code>/setprice &lt;id&gt; &lt;price&gt;</code>")
            return
        pid, price_s = parts
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            send(chat_id, "No product <code>%s</code>." % esc(pid)); return
        try:
            p["price"] = int(price_s)
        except ValueError:
            send(chat_id, "Price must be a whole number."); return
        save_products()
        send(chat_id, "✅ <code>%s</code> → <b>%s %s</b>." % (esc(pid), p["price"], esc(CURRENCY)))
        return
    if cmd == "rename":
        parts = arg.split(maxsplit=1)
        if len(parts) < 2:
            send(chat_id, "Usage: <code>/rename &lt;id&gt; &lt;new name&gt;</code>"); return
        pid, name = parts
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            send(chat_id, "No product <code>%s</code>." % esc(pid)); return
        p["name"] = name
        save_products()
        send(chat_id, "✅ Renamed <code>%s</code> → %s." % (esc(pid), esc(name)))
        return
    if cmd == "addcat":
        parts = arg.split(maxsplit=1)
        if len(parts) < 2:
            send(chat_id, "Usage: <code>/addcat &lt;id&gt; &lt;Name&gt;</code>"); return
        cid, name = parts
        if any(c["id"] == cid for c in CATEGORIES):
            send(chat_id, "Category <code>%s</code> already exists." % esc(cid)); return
        CATEGORIES.append({"id": cid, "name": name, "emoji": "🛒"})
        save_products()
        send(chat_id, "✅ Added category <code>%s</code> — %s." % (esc(cid), esc(name)))
        return
    if cmd == "delcat":
        cid = arg.strip()
        if any(c["id"] == cid for c in CATEGORIES):
            CATEGORIES[:] = [c for c in CATEGORIES if c["id"] != cid]
            PRODUCTS[:] = [p for p in PRODUCTS if p["cat"] != cid]
            PRODUCT_BY_ID.clear()
            PRODUCT_BY_ID.update({p["id"]: p for p in PRODUCTS})
            save_products()
            send(chat_id, "🗑️ Removed category <code>%s</code> and its products." % esc(cid))
        else:
            send(chat_id, "No category <code>%s</code>." % esc(cid))
        return


def handle_command(chat_id, text, bot_username, user=None):
    t = text.strip()

    # If we're waiting for this user's review text, capture it (unless they
    # navigated away with a command or a menu button).
    if chat_id in REVIEW_WAIT:
        if not t.startswith("/") and t not in NAV_LABELS:
            stars = REVIEW_WAIT.pop(chat_id)
            add_review(user_label(user), stars, t)
            send(chat_id, "🙏 <b>Thanks for your review!</b> It's now live.",
                 reply_markup=main_reply_keyboard())
            return
        REVIEW_WAIT.pop(chat_id, None)  # they navigated away — cancel the review

    parts = t.split(maxsplit=1)
    cmd = parts[0].lstrip("/").split("@")[0].lower()  # strip /cmd@botname
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "start":
        if arg:  # deep link from the website carries a cart
            items = parse_start_cart(arg)
            if items:
                send(chat_id, "🛒 <b>Order received from the shop!</b> Payment details below 👇",
                     reply_markup=main_reply_keyboard())
                send_order(chat_id, items, buyer=user_label(user))
                return
        send(chat_id, WELCOME.format(cur=CURRENCY, bot=bot_username),
             reply_markup=main_reply_keyboard())
        send(chat_id, "👇 Jump in:", reply_markup=inline_menu())
    elif cmd in ADMIN_CMDS:
        if is_admin(chat_id):
            handle_admin(chat_id, cmd, arg)
        else:
            send(chat_id, "🔒 That's an admin command.")
    elif cmd in ("shop", "🛍️") or "open shop" in text.lower():
        send(chat_id, "🛍️ Tap below to open the shop — add items, then pay in %s." % CURRENCY,
             reply_markup=inline_menu())
    elif cmd == "catalog" or t == "📜 Catalog":
        send_catalog(chat_id)
    elif cmd == "review" or t == "✍️ Leave a review":
        send(chat_id, "✍️ <b>Leave a review</b>\nHow many stars?", reply_markup=stars_keyboard())
    elif cmd in ("account", "balance") or t == "💳 Account":
        # Admins can view another user's account: /account <user_id>
        if arg and is_admin(chat_id):
            tgt = ACCOUNTS.get(arg.strip())
            send(chat_id, account_text(tgt) if tgt else "No account for <code>%s</code>." % esc(arg.strip()))
        else:
            send(chat_id, account_text(get_account(user)))
    elif cmd in ("help",) or text.strip() == "❓ Help":
        send(chat_id, HELP.format(bot=bot_username, net=USDT_NETWORK))
    elif cmd in ("support",) or text.strip() == "🆘 Support":
        send(chat_id,
             "🆘 <b>Support</b>\n\nMessage %s and we'll help you out — orders, payments, shipping, anything.\n\n⏱️ Typical reply: under an hour." % esc(SUPPORT_HANDLE))
    elif cmd in ("reviews",) or text.strip() == "⭐ Reviews":
        body = "⭐ <b>What buyers say</b>\n\n" + "\n\n".join(
            "<b>%s</b>\n%s" % (esc(n), esc(t)) for n, t in REVIEWS)
        send(chat_id, body)
    else:
        send(chat_id, "🤖 Not sure what that means. Try /shop or /help.",
             reply_markup=inline_menu())


def handle_web_app_data(chat_id, raw, user=None):
    """Cart sent from the Mini App via Telegram.WebApp.sendData()."""
    try:
        payload = json.loads(raw)
        items = payload.get("items", [])
        total = int(payload.get("total", 0))
    except Exception:
        send(chat_id, "⚠️ Couldn't read that order. Please try again from the shop.")
        return
    if not items:
        send(chat_id, "🫙 Your cart was empty.")
        return

    order_id = new_order_id()
    buyer = user_label(user)
    ORDERS[order_id] = {"items": items, "total": total, "chat_id": chat_id,
                        "status": "pending", "buyer": buyer}
    send(chat_id, order_text(items, total, order_id), reply_markup=pay_keyboard(order_id))

    summary = ", ".join("%dx %s" % (i["qty"], i["name"]) for i in items)
    notify_admins("🆕 <b>New order</b> #%s\n%s\n<b>%d %s</b>\nfrom %s · chat <code>%s</code>\n↩️ reply: <code>/reply %s your message</code>" %
                  (order_id, esc(summary), total, CURRENCY, esc(buyer), chat_id, order_id))


def handle_callback(cq):
    data = cq.get("data", "")
    cq_id = cq["id"]
    msg = cq.get("message", {})
    chat_id = msg.get("chat", {}).get("id")

    if data == "catalog":
        api("answerCallbackQuery", callback_query_id=cq_id)
        send_catalog(chat_id); return
    if data == "review":
        api("answerCallbackQuery", callback_query_id=cq_id)
        send(chat_id, "✍️ <b>Leave a review</b>\nHow many stars?", reply_markup=stars_keyboard()); return
    if data == "account":
        api("answerCallbackQuery", callback_query_id=cq_id)
        send(chat_id, account_text(get_account(cq.get("from")))); return
    if data == "reviews":
        api("answerCallbackQuery", callback_query_id=cq_id)
        body = "⭐ <b>What buyers say</b>\n\n" + "\n\n".join(
            "<b>%s</b>\n%s" % (esc(n), esc(t)) for n, t in REVIEWS)
        send(chat_id, body); return
    if data == "support":
        api("answerCallbackQuery", callback_query_id=cq_id)
        send(chat_id, "🆘 Message %s for help." % esc(SUPPORT_HANDLE)); return

    if ":" in data:
        action, oid = data.split(":", 1)
        order = ORDERS.get(oid)
        if action == "rate":
            try:
                stars = int(oid)
            except ValueError:
                stars = 5
            REVIEW_WAIT[chat_id] = max(1, min(stars, 5))
            api("answerCallbackQuery", callback_query_id=cq_id, text="Now type your review ✍️")
            send(chat_id, "✍️ You picked %s — now send your review as a message." %
                 ("⭐" * REVIEW_WAIT[chat_id]))
            return
        if action == "bal":
            if not order:
                api("answerCallbackQuery", callback_query_id=cq_id, text="Order expired")
                send(chat_id, "⚠️ That order is no longer active. Open the shop to start again."); return
            acc = get_account(cq.get("from"))
            total = order["total"]
            if acc and acc.get("balance", 0) >= total:
                acc["balance"] -= total
                acc["orders"] = acc.get("orders", 0) + 1
                acc["spent"] = acc.get("spent", 0) + total
                order["status"] = "paid_balance"
                save_accounts()
                api("answerCallbackQuery", callback_query_id=cq_id, text="Paid from balance ✅")
                send(chat_id, "✅ <b>Paid %s %s from your balance.</b>\nNew balance: <b>%s %s</b>\nOrder <code>#%s</code> is confirmed — thank you!" %
                     (total, esc(CURRENCY), acc["balance"], esc(CURRENCY), oid),
                     reply_markup={"inline_keyboard": [[{"text": "✍️ Leave a review", "callback_data": "review"}]]})
                notify_admins("💳 Order #%s <b>PAID FROM BALANCE</b> by %s. New balance %s %s.\n↩️ reply: <code>/reply %s your message</code>" %
                              (oid, esc(order.get("buyer") or user_label(cq.get("from"))), acc["balance"], esc(CURRENCY), oid))
            else:
                bal = acc.get("balance", 0) if acc else 0
                api("answerCallbackQuery", callback_query_id=cq_id, text="Not enough balance", show_alert=True)
                send(chat_id, "⚠️ Not enough balance: you have <b>%s %s</b>, order is <b>%s %s</b>.\nPay with USDT above, or top up via %s." %
                     (bal, esc(CURRENCY), total, esc(CURRENCY), esc(SUPPORT_HANDLE)))
            return
        if action == "copy":
            api("answerCallbackQuery", callback_query_id=cq_id,
                text="Address sent below 👇", show_alert=False)
            send(chat_id, "<code>%s</code>" % esc(USDT_ADDRESS)); return
        if action == "paid":
            api("answerCallbackQuery", callback_query_id=cq_id, text="Thanks! Verifying… ⏳")
            if order:
                order["status"] = "claimed_paid"
                acc = get_account(cq.get("from"))
                if acc:
                    acc["orders"] = acc.get("orders", 0) + 1
                    acc["spent"] = acc.get("spent", 0) + order.get("total", 0)
                    save_accounts()
            send(chat_id,
                 "🙌 <b>Thanks!</b> We're checking the %s network for your payment.\n"
                 "You'll get a confirmation shortly. Questions? %s" % (esc(USDT_NETWORK), esc(SUPPORT_HANDLE)),
                 reply_markup={"inline_keyboard": [[{"text": "✍️ Leave a review", "callback_data": "review"}]]})
            if order:
                who = order.get("buyer") or user_label(cq.get("from"))
                notify_admins("💸 Order #%s marked <b>PAID</b> by %s (chat <code>%s</code>). Verify on-chain.\n↩️ reply to them: <code>/reply %s your message</code>" %
                              (oid, esc(who), order["chat_id"], oid))
            return
        if action == "cancel":
            api("answerCallbackQuery", callback_query_id=cq_id, text="Order cancelled.")
            if order:
                order["status"] = "cancelled"
            send(chat_id, "❌ Order <code>#%s</code> cancelled. Open the shop anytime to start again." % oid)
            return
        if action == "buy":  # inline-selected product -> make an order
            api("answerCallbackQuery", callback_query_id=cq_id)
            p = PRODUCT_BY_ID.get(oid)
            if not p:
                send(chat_id, "⚠️ Product not found."); return
            order_id = new_order_id()
            item = {"id": p["id"], "name": p["name"], "price": p["price"], "qty": 1, "emoji": p["emoji"]}
            buyer = user_label(cq.get("from"))
            ORDERS[order_id] = {"items": [item], "total": p["price"], "chat_id": chat_id,
                                "status": "pending", "buyer": buyer}
            send(chat_id, order_text([item], p["price"], order_id), reply_markup=pay_keyboard(order_id))
            notify_admins("🆕 <b>New order</b> #%s\n1x %s\n<b>%d %s</b>\nfrom %s · chat <code>%s</code>\n↩️ reply: <code>/reply %s your message</code>" %
                          (order_id, esc(p["name"]), p["price"], CURRENCY, esc(buyer), chat_id, order_id))
            return

    api("answerCallbackQuery", callback_query_id=cq_id)


def handle_inline_query(iq):
    q = (iq.get("query") or "").strip().lower()
    results = []
    for p in PRODUCTS:
        if q and q not in p["name"].lower() and q not in p["desc"].lower() and q not in p["cat"]:
            continue
        results.append({
            "type": "article",
            "id": p["id"],
            "title": "%s %s — %d %s" % (p["emoji"], p["name"], p["price"], CURRENCY),
            "description": p["desc"],
            "input_message_content": {
                "message_text": "%s <b>%s</b> — %d %s\n%s\n\nTap below to order 👇" % (
                    p["emoji"], esc(p["name"]), p["price"], CURRENCY, esc(p["desc"])),
                "parse_mode": "HTML",
            },
            "reply_markup": {"inline_keyboard": [[
                {"text": "🛒 Order %s" % p["name"], "callback_data": "buy:" + p["id"]}
            ]]},
        })
        if len(results) >= 48:
            break
    api("answerInlineQuery", inline_query_id=iq["id"], results=results, cache_time=5)

# ----------------------------------------------------------------------------
# Main long-poll loop
# ----------------------------------------------------------------------------
def main():
    me = api("getMe")
    bot_username = me.get("result", {}).get("username", "your_bot") if me.get("ok") else "your_bot"
    print("FUNKY SHOP bot online as @%s" % bot_username)
    print("Mini App URL:", MINIAPP_URL)
    print("USDT address:", USDT_ADDRESS, "(", USDT_NETWORK, ")")

    # Public slash commands (everyone sees these in the Telegram "/" menu)
    public_cmds = [
        {"command": "start",   "description": "Start / main menu"},
        {"command": "shop",    "description": "Open the shop (mini app)"},
        {"command": "catalog", "description": "Browse products in chat"},
        {"command": "reviews", "description": "See buyer reviews"},
        {"command": "review",  "description": "Leave a review"},
        {"command": "account", "description": "Your account & balance"},
        {"command": "support", "description": "Contact support"},
        {"command": "help",    "description": "How it works"},
    ]
    api("setMyCommands", commands=public_cmds)

    # Admin-only commands: scoped to each admin's chat, so only admins see them.
    admin_cmds = public_cmds + [
        {"command": "list",     "description": "Show the catalog"},
        {"command": "add",      "description": "Add / update a product"},
        {"command": "setprice", "description": "Change a product price"},
        {"command": "rename",   "description": "Rename a product"},
        {"command": "del",      "description": "Remove a product"},
        {"command": "addcat",   "description": "Add a category"},
        {"command": "delcat",   "description": "Remove a category"},
        {"command": "reload",   "description": "Reload products.json"},
        {"command": "publish",  "description": "Publish catalog to the website"},
        {"command": "orders",   "description": "Recent orders"},
        {"command": "reply",    "description": "Message a customer in chat"},
        {"command": "users",    "description": "Users & balances"},
        {"command": "credit",   "description": "Add balance to a user"},
        {"command": "debit",    "description": "Subtract balance from a user"},
        {"command": "setbalance","description": "Set a user's balance"},
        {"command": "dbhelp",   "description": "Admin command help"},
    ]
    for aid in ADMIN_IDS:
        try:
            api("setMyCommands", commands=admin_cmds,
                scope={"type": "chat", "chat_id": int(aid)})
            print("Admin commands registered for chat", aid)
        except Exception as e:
            print("Could not set admin commands for", aid, ":", e)

    # Point the chat menu button at the Vercel shop (overrides any old URL,
    # e.g. a Claude artifact link set earlier in BotFather).
    api("setChatMenuButton", menu_button={
        "type": "web_app",
        "text": "🛍️ Shop",
        "web_app": {"url": MINIAPP_URL},
    })
    print("Menu button set to:", MINIAPP_URL)

    offset = None
    fails = 0
    while True:
        resp = api("getUpdates", offset=offset, timeout=50)
        if not resp.get("ok"):
            err = str(resp.get("error", ""))
            if "401" in err:
                print("\nFATAL: Telegram rejected the bot token (401 Unauthorized).\n"
                      "The BOT_TOKEN in .env is wrong or has been revoked.\n"
                      "Get a fresh token from @BotFather, update BOT_TOKEN in .env, then restart.")
                return
            fails += 1
            if fails <= 3 or fails % 20 == 0:
                print("getUpdates failed (%d): %s — retrying…" % (fails, err))
            time.sleep(min(3 + fails, 30))
            continue
        fails = 0
        for upd in resp.get("result", []):
            offset = upd["update_id"] + 1
            try:
                if "message" in upd:
                    m = upd["message"]
                    chat_id = m["chat"]["id"]
                    user = m.get("from")
                    if user:
                        get_account(user)  # ensure an account exists / keep it fresh
                    if "web_app_data" in m:
                        handle_web_app_data(chat_id, m["web_app_data"]["data"], user)
                    elif "text" in m:
                        handle_command(chat_id, m["text"], bot_username, user)
                elif "callback_query" in upd:
                    if upd["callback_query"].get("from"):
                        get_account(upd["callback_query"]["from"])
                    handle_callback(upd["callback_query"])
                elif "inline_query" in upd:
                    handle_inline_query(upd["inline_query"])
            except Exception as e:
                print("handler error:", e)


if __name__ == "__main__":
    main()
