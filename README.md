# Flight Scanner

Checks flight prices twice a day and messages you when there's a good deal.
It runs on GitHub's computers for free, so nothing needs to stay switched on.

## What it does

- **Once a day** (about 5am UK time) it looks up every trip in
  [`watches.yaml`](watches.yaml) on Google Flights, using SerpApi.
- **Deal alert, straight away**, when the cheapest flight you'd actually take (your
  `take` rule, e.g. direct only) is at or below your target price, or 20% under its
  30-day average. It won't repeat the same deal;
  you only hear again if the price drops further.
- **Morning summary** with each route's cheapest fare, the change since yesterday,
  the lowest seen, your target, and what Google thinks is a normal price.
- Every price is saved in `data/history.sqlite`, and the dashboard page is rebuilt
  after each check and published at
  https://willfoster86-hash.github.io/flight-scanner/

This project is public, so anyone can see the routes and prices it watches.
Keys and passwords stay hidden in GitHub's secrets store.

## Changing what it watches

Open [`watches.yaml`](watches.yaml) on GitHub, tap the pencil icon, change the
dates, airports or target price, then tap **Commit changes**. That's it.

Each trip uses one SerpApi search per check, so about 31 a month. The free
SerpApi plan has 250 a month, so up to about 6 trips fit. The scanner stops searching
for the month at 200 (you can change `monthly_search_limit`).

## One-time setup (secrets)

Keys and passwords live in GitHub's locked secrets store, never in the files.
On GitHub: **Settings → Secrets and variables → Actions → New repository secret**.

| Name | What it is | Needed? |
|---|---|---|
| `SERPAPI_KEY` | Your key from serpapi.com → Dashboard → Your Private API Key | Yes |
| `RESEND_API_KEY` | From resend.com → API Keys (for email alerts) | For email |
| `EMAIL_TO` | The email address you signed up to Resend with | For email |
| `TELEGRAM_BOT_TOKEN` | The token @BotFather gives you when you make a bot | For Telegram alerts |
| `TELEGRAM_CHAT_ID` | Your chat number. The first Telegram message tells you what to put here | After the first message |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` | Instead of Resend: your own mail account's sending details (use an app password). `SMTP_PORT` defaults to 465 | No |

### Email (about 3 minutes)

Emails are sent through Resend, a free email service (3,000 emails a month), so
your own email password is never needed.

1. Sign up at resend.com with the email address you want alerts sent to.
2. Go to **API Keys** → **Create API Key**, give it any name, and copy the key
   (it starts with `re_`).
3. Add it as the `RESEND_API_KEY` secret, and add your email address as the
   `EMAIL_TO` secret.

Alerts come from `onboarding@resend.dev`. The first one may land in junk; mark it
"not junk" so later ones arrive in your inbox.

### Telegram bot (about 5 minutes)

1. In Telegram, open a chat with **@BotFather** and send `/newbot`.
2. Pick a name and a username ending in `bot`. BotFather replies with a token.
3. Add the token as the `TELEGRAM_BOT_TOKEN` secret.
4. Open your new bot and send it any message (e.g. "hi"), so it can reply to you.
   The scanner finds your chat on its next run, and its first message tells you
   a number to save as the `TELEGRAM_CHAT_ID` secret.

## Running a check now

**Actions** tab → **Check flight prices** → **Run workflow**. Results arrive in
Telegram/email within a minute or two, and the run log shows what it found.

## For developers

```
scanner/main.py          runs one check from start to finish
scanner/config.py        reads watches.yaml
scanner/sources/         price sources (serpapi = main, fast_flights = backup)
scanner/history.py       SQLite price history
scanner/deals.py         deal rules
scanner/alerts.py        Telegram and email (Resend or SMTP)
dashboard/               builds site/index.html from the history (template.html is the page)
```

Preview the dashboard with made-up prices:
`python -m dashboard.sample_history /tmp/s.sqlite && python -m dashboard.build --db /tmp/s.sqlite --out /tmp/site/index.html --sample-note`

Try it without any keys: `python -m scanner.main --sample tests/fixtures/serpapi_lhr_tyo.json --summary always --dry-run`.
Tests: `pip install -r requirements-dev.txt && pytest`.
