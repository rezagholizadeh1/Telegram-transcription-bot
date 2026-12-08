# Telegram Transcription Bot

[![tests](https://github.com/rezagholizadeh1/telegram-transcription-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/rezagholizadeh1/telegram-transcription-bot/actions)

A bilingual (English / Persian) Telegram bot that turns voice messages, audio files and videos into text, run as a small **freemium subscription business**: new users get free transcriptions, then buy 1-, 3-, 6- or 12-month plans paid by card transfer or USDT and activated by the admin. It also includes a Telegram Mini App for recording and transcribing inside the chat, and a unit-economics model of the funnel.

![Maximum affordable acquisition cost](figures/affordable_acquisition_cost.png)

## Status

The chat bot is **working and has been tested end to end by its author** on real Telegram. It is not deployed on a hosted server: a bot using long polling needs a machine that stays on around the clock, which can be any always-on computer or a small rented server. The **Mini App is a prototype** (code and tests are included, but it has not been deployed, because it needs HTTPS web hosting).

## Why this project

It combines three things in one small system: a **method** (speech recognition behind a swappable back end), a **product** (freemium credits, subscriptions with expiry, a paywall that never charges for failures) and the **business reasoning** around it (what a signup is worth, what you can afford to pay to get one, where manual payment stops scaling).

## Features

| Area | What it does |
|---|---|
| Transcription | Voice, audio, video and document uploads up to 20 MB; English and Persian; back end selectable: free Google recogniser, local Whisper, or a demo mode |
| Freemium | 5 free files per user (configurable); one atomic credit spent per file; **credits are refunded on failure or when no speech is found** |
| Subscriptions | 1 / 3 / 6 / 12-month plans, expiry tracked, early renewal extends rather than wastes time, automatic downgrade at expiry |
| Payments | Card-to-card and USDT instructions shown in the chat; the user sends a receipt to the admin, who activates the account with `/upgrade <user_id> <months>` and the user is notified |
| Admin tools | `/upgrade`, `/stats` (free-to-paid funnel), automatic CSV backup of the user table every 6 hours |
| Long results | Transcripts over Telegram's message limit are sent as a `.txt` file instead of being truncated |
| Mini App (prototype, not deployed) | Record in the chat, send to `/api/transcribe`; requests are authenticated by verifying Telegram's signature on `initData` |
| Economics | Break-even conversion, maximum affordable acquisition cost, Monte Carlo of cohort profit, sensitivity analysis (`notebooks/01_unit_economics.ipynb`) |

## Structure

```
voicebot/
  config.py      settings from environment variables (no secrets in code)
  store.py       SQLite users, credits, subscriptions, usage events, funnel statistics
  billing.py     plan prices and labels (reproduces the published price list)
  service.py     business rules: who may transcribe, what it costs, what is refunded
  backends.py    google | whisper | demo transcription back ends
  handlers.py    Telegram handlers (thin: translate between Telegram and the logic above)
  i18n.py        English and Persian texts
  economics.py   unit-economics model
  webapp/        Mini App prototype: index.html, FastAPI server, initData verification
tests/           55 tests, all offline (Telegram and recognisers are mocked)
notebooks/01_unit_economics.ipynb
```

## Setup

You need **your own** bot. The code ships with no token, no payment details and no user data.

1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. It gives you a **bot token**. Treat it like a password.
2. Find your numeric Telegram ID (for example by messaging **@userinfobot**). This is your `ADMIN_ID`.
3. Install and configure:

```bash
git clone https://github.com/rezagholizadeh1/telegram-transcription-bot.git
cd telegram-transcription-bot
pip install -r requirements.txt
cp .env.example .env            # then edit .env: BOT_TOKEN, ADMIN_ID, payment details
python -m voicebot              # starts the bot (demo mode until you pick a back end)
```

Choose a real transcription back end in `.env` via `TRANSCRIPTION_BACKEND`:

* `google`: `pip install -r requirements-google.txt` (installs the companion [free-transcribing-text](https://github.com/rezagholizadeh1/free-transcribing-text) package; ffmpeg must be on your system).
* `whisper`: `pip install -r requirements-whisper.txt`. Local model, more CPU and memory, no per-minute fee. Not benchmarked in this repository.
* `demo`: placeholder text, to try the flows.

Behind a network that blocks Telegram, set `PROXY_URL` (e.g. `socks5://127.0.0.1:1080`). It is applied to Telegram traffic only, so the recogniser is reached directly.

To try the Mini App prototype (optional, needs HTTPS hosting): serve `voicebot.webapp.server.create_app(...)` with uvicorn behind HTTPS and register the URL with @BotFather as the bot's Mini App.

## Design decisions

| Decision | Reason |
|---|---|
| Secrets only in environment variables; `.env`, `*.db` and backups are git-ignored | A bot token in a public repository is taken over within minutes |
| Spend the credit atomically *before* the work, refund on failure | Two simultaneous uploads cannot both use the last credit, and users never pay for the service's failures (tested with 25 concurrent requests) |
| Business rules in `service.py`, Telegram only in `handlers.py` | The rules can be tested without Telegram, and another front end (the Mini App) reuses them unchanged |
| Subscription time is added to the current expiry if still valid | Paying early never loses days; expired users restart from now |
| Schema inspected and upgraded on start | Works on an empty database and on one from an older version |
| Mini App verifies Telegram's HMAC signature | Otherwise anyone who finds the URL could impersonate users or use the service for free |
| Long transcripts sent as a file | Truncating at 4,000 characters silently loses the end of a recording |
| Manual payment verification | Cheapest to build and fits audiences without card gateways; the notebook shows where it stops scaling |

## Results from the economics notebook

All costs, conversion and renewal figures are **illustrative assumptions** (only the plan prices are real); replace them in `Assumptions(...)` with measured numbers.

* A signup is worth roughly `conversion x net value of a payer`; with the assumed 4% conversion that is about 1.07 dollars, so paid acquisition above that loses money. Plan mix matters: the same signup supports about 0.33 dollars of acquisition spend if everyone buys monthly and about 2.06 dollars if long plans dominate.
* The free tier is almost free to serve, so it only matters through acquisition cost: at 1 dollar per signup about 3.7% of signups must pay to break even.
* The sensitivity analysis ranks conversion, acquisition cost and renewal as the levers that matter; compute cost, admin time and the number of free credits barely do.
* Manual payment costs the same share of revenue at any volume, but the hours add up: about five admin hours a month at 100 payments, the point at which a payment gateway is worth building.

![Sensitivity](figures/sensitivity.png)

## Limitations

* **Needs an always-on host.** The bot only answers while the process is running.
* **The Mini App has not been deployed**; it is tested with a mocked recogniser only.
* **Payments are verified by hand.** There is no payment gateway and no automatic check of receipts or crypto transactions.
* **Transcription quality depends on the back end.** The free recogniser is unofficial and may be rate limited or withdrawn; recordings are sent to Google. Whisper runs locally but has not been benchmarked here.
* **A crash can lose a credit.** A credit is spent before the work starts and refunded on handled errors; if the process is killed in between, that one credit is not returned.
* **Privacy.** The user table (usernames, first names) is sent to the admin as a CSV backup, and recordings pass through temporary files that are deleted afterwards. Tell users how their audio is handled before running this publicly.
* **Refunds, taxes and local regulation** around selling subscriptions are not handled.

## License

MIT. See `LICENSE`.
