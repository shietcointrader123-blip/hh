# ✦ FUNKY SHOP — Telegram shop bot + Mini App

A bright, colorful Telegram shop. Buyers browse a Mini App, stack a cart, and pay in
**USDT**. The bot sends an order message with the amount + wallet address and an
**✅ I've Paid** button. Also supports **inline buying** from any chat.

```
telegram-shop/
├── bot.py               # the bot (Python 3, standard library only — no pip installs)
├── .env.example         # copy to .env and fill in your token/wallet/etc.
├── Dockerfile           # for one-command Docker hosting
├── docker-compose.yml   # docker compose up -d  → runs 24/7, auto-restarts
├── funkyshop.service    # systemd unit for a plain Linux VPS
├── run.sh               # quick local launcher
├── miniapp/
│   └── index.html       # the Mini App (host this at an HTTPS URL)
└── README.md
```

---

## 🔐 Do this first (security)

You shared your bot token in a chat. Treat it as compromised:

1. Open **@BotFather → `/revoke`** and generate a fresh token.
2. Keep the new token in an **environment variable**, never in a file you share.

`bot.py` reads the token from the environment and never stores it.

---

## 1) Host the Mini App (get an HTTPS URL)

Telegram Mini Apps must be served over **HTTPS**. Pick any option:

- **Already hosted for you:** I published `index.html` as a live page — use that URL
  directly (see my chat message for the link). Great for testing.
- **GitHub Pages / Netlify / Vercel / Cloudflare Pages:** drop `miniapp/index.html` in
  and deploy. Free and permanent.
- **Your own server:** serve the file over HTTPS.

Copy the final URL — you'll need it as `MINIAPP_URL`.

---

## 2) Configure BotFather

In **@BotFather**:

- `/setcommands` → paste:
  ```
  start - Start / main menu
  shop - Open the shop (mini app)
  reviews - See buyer reviews
  support - Contact support
  help - How it works
  ```
  (The bot also sets these automatically on startup.)
- `/mybots → your bot → Bot Settings → Menu Button → Configure` → set the Mini App URL
  (optional — the bot already shows an **Open Shop** button).
- `/setinline` → enable inline mode (so `@yourbot socks` works). Give it a placeholder
  like `Search products…`.

---

## 3) Set your config once

Copy the template and fill it in — the bot loads it automatically, no `export` needed:

```bash
cp .env.example .env
# then open .env and set BOT_TOKEN, MINIAPP_URL, USDT_ADDRESS, (ADMIN_ID, SUPPORT_HANDLE)
```

To find your numeric `ADMIN_ID`, message **@userinfobot**.

## 4) Run it — pick one

Requires **Python 3.7+**. No packages to install. All three auto-restart options read `.env`.

**A. Quickest (any computer, runs while the terminal is open)**
```bash
./run.sh          # or:  python3 bot.py
```

**B. Docker — recommended for 24/7 (any server with Docker)**
```bash
docker compose up -d        # starts in background, restarts on crash/reboot
docker compose logs -f      # watch it
docker compose down         # stop
```

**C. systemd — 24/7 on a plain Linux VPS (no Docker)**
Edit the paths and `User` in `funkyshop.service`, then:
```bash
sudo cp funkyshop.service /etc/systemd/system/funkyshop.service
sudo systemctl daemon-reload
sudo systemctl enable --now funkyshop
journalctl -u funkyshop -f   # logs
```

Either way you should see `FUNKY SHOP bot online as @yourbot`. Open your bot in Telegram
and send `/start`. With Docker or systemd it survives crashes and reboots; with `run.sh`
it stops when you close the terminal.

> **Where to host B/C:** any cheap Linux VPS ($4–5/mo) works — DigitalOcean, Hetzner,
> Linode, Vultr, etc. Install Docker (or just Python 3), copy this folder up, create
> `.env`, and run one of the commands above.

---

## 🛒 How the buying flow works

**Mini App checkout**
1. `/shop` → **🛍️ Open Shop** → browse **CCC / Kein / BO Stuff** → ➕ add items.
2. **⚡ PAY WITH USDT ⚡** sends the cart to the bot.
3. Bot replies with the order: items, total, network, **USDT address**, and buttons
   **📋 Copy address · ✅ I've Paid · ❌ Cancel**.
4. Buyer sends USDT, taps **✅ I've Paid**. You (ADMIN) get an alert to verify on-chain,
   then confirm/ship.

**Inline buying** — in any chat type `@yourbot cap`, pick a product, and a card with an
**Order** button is posted; tapping it starts the same payment flow.

> Payment is **manual USDT** (buyer sends, then confirms). The bot does **not**
> auto-verify the blockchain — you confirm receipt in your wallet. If you want automatic
> verification, wire in a TRON API check inside `handle_callback` where orders are marked
> `claimed_paid` (left as a clear extension point).

---

## ✏️ Customizing products

Edit the catalog in **two places so they match**:

- `bot.py` → the `PRODUCTS` and `CATEGORIES` lists (top of file).
- `miniapp/index.html` → the `PRODUCTS` and `CATEGORIES` arrays (in the `<script>`).

Each product: `id` (unique), `cat`, `name`, `desc`, `price` (whole USDT), `emoji`, and an
optional `badge` (mini app only). Change category names, add/remove items, adjust prices —
no other code changes needed. Reviews live in the `REVIEWS` list in `bot.py`.

---

## Notes & limits

- Orders are kept **in memory**; a restart clears them. Swap the `ORDERS` dict for a small
  database (e.g. `sqlite3`, also stdlib) if you need history.
- The Mini App sends data back only when opened from the bot's **reply-keyboard** button
  (that's how `Telegram.WebApp.sendData` works) — the bot sets that up on `/start`.
- Product images are emoji by design (fast, no asset hosting). Swap the `.thumb` block in
  `index.html` for `<img>` tags if you want real photos.
