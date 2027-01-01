# AI Ticketing System

**A support desk where the AI has to earn the right to act.**

Most AI ticketing tools send a ticket to a model and trust the answer. This one measures the answer. Human reviews show
how often the model is right at each confidence level, and the system routes tickets on its own only where that record is
good enough. A new install, or a new model version, starts with no trust at all.

[![CI](https://github.com/dubeyrudra-1808/AI-Ticketing-System/actions/workflows/ci.yml/badge.svg)](https://github.com/dubeyrudra-1808/AI-Ticketing-System/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

![Autonomy page: measured agreement per confidence band against the target](docs/images/autonomy.png)

## Try it in one command

You need Docker (Engine 25 or newer). No account, no API key.

```bash
git clone https://github.com/dubeyrudra-1808/AI-Ticketing-System.git
cd AI-Ticketing-System
docker compose up --build
```

Open http://localhost:8080 and sign in as customer, agent or admin with one click. The demo is filled with 120 invented
tickets. A small built-in classifier does the triage until you add a Gemini key.

## Why confidence matters more than accuracy

The built-in model on a blind test set of 160 tickets, written without sight of the training data:

| Tickets the model may decide | Share of tickets | Type **and** priority both right |
|---|---|---|
| All of them | 100% | 54% |
| Confidence 0.6 or more | 34% | 78% |
| Confidence 0.7 or more | 24% | 85% |
| Confidence 0.8 or more | 14% | 96% |

Used everywhere, this model would misfile almost half of all tickets. Used only where it is sure, it is right 22 times out
of 23. The hard part is knowing where that line is, and that is what this project does.

What the same test shows it is bad at: tickets whose tone contradicts their impact (30%), typos and pasted logs (35%),
languages other than English (10%). The tickets are invented and were labelled by one author, so treat the numbers as a
comparison between models and not as a promise for your desk. Full results: [`evals/results`](evals/results).

Measure it yourself, or measure Gemini with your own key:

```bash
python -m evals.run --provider local
python -m evals.run --provider gemini
```

CI runs the first command on every change and fails when triage gets worse.

## How trust is earned

1. Every triage gives a type, a priority and a confidence.
2. Without evidence, every ticket goes to a person, who confirms or corrects it.
3. Agreement is counted per confidence band and per model version. A band is trusted when the lower end of its 95% Wilson
   interval reaches the target (default 80%) with at least 15 reviews. A perfect record needs 16.
4. In trusted bands the AI sets priority and type and assigns the best-matching agent with the fewest open tickets.
5. One in ten automatic decisions still goes to review. Without this sample, errors would only be counted when somebody
   complains, and the numbers would slowly stop being true.

With the demo data no band has reached 80% yet, and the Autonomy page says so. That is the intended behaviour.

## What is in it

**For customers:** tickets with a conversation thread and status, an email for every answer, and replies that reopen a
solved ticket.

**For agents:** a review queue with the most urgent first, deadlines per priority, internal notes, similar solved tickets,
draft replies that cite their sources and are never sent without a person, and an activity trail.

**For admins:** users, roles and skills, a 14-day overview, and the Autonomy page, which also warns when the AI provider
stops answering.

![Ticket with conversation and AI panel](docs/images/ticket.png)

## Engineering notes

- **No job can be lost.** The ticket document is also the queue entry, so both are saved in one write. Workers claim with
  a lease and every later write is fenced. There is no Redis and no Celery to run.
- **People win.** When an agent edits a ticket while the AI is still reading it, the AI result is dropped.
- **The AI can fail.** Short outages are retried with backoff. A refused key or missing billing is not: the built-in model
  takes over at once and staff see why.
- **Ticket text is untrusted.** Emails, phone and card numbers, ID numbers and secrets are removed before text reaches the
  model. Text that tries to instruct the model always goes to a person.
- **Tests use a real MongoDB**, including 20 workers racing for 50 tickets and a worker that wakes up after losing its lease.

The reasons, trade-offs and known limits are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Stack:** Python 3.12, FastAPI, PyMongo async, MongoDB 7, Gemini, React 18, Vite, Tailwind, Docker, GitHub Actions.

## Use it for real

```bash
cp .env.example .env      # set DEMO_MODE=false and SECRET_KEY, add GEMINI_API_KEY and SMTP if you want them
docker compose down -v    # deletes the demo database
docker compose up --build -d
docker compose exec api python -m app.cli create-admin --email you@example.com --username you
```

Put a reverse proxy with TLS in front before other people use it, and set `PUBLIC_URL` to its address so that links in
emails work. The web port listens on this machine only.

| Task | Command |
|---|---|
| Back up | `docker compose exec -T mongo mongodump --db ai_ticket_system --archive --gzip > backup.gz` |
| Restore | `docker compose exec -T mongo mongorestore --drop --archive --gzip < backup.gz` |
| Upgrade | Back up, then `git pull && docker compose up --build -d` |
| Forgotten admin password | `docker compose exec api python -m app.cli reset-password --email you@example.com` |

To host the parts separately, deploy the root `Dockerfile` with `MONGODB_URL` (MongoDB 7.0 or newer) and `SECRET_KEY`, and
`Frontend/frontend` as a static site with `VITE_API_BASE_URL` set to the API address. Set `CORS_ORIGINS` to the address of
the site. For a public demo use a separate, empty database: demo mode refuses to start on one that has real users.

All settings are explained in [`.env.example`](.env.example).

## Development

```bash
docker run -d -p 127.0.0.1:27018:27017 mongo:7
pip install -r requirements-dev.txt
pytest                                    # never touches the database in your .env

cd Frontend/frontend
npm ci
npm run lint && npm test && npm run build
npx playwright install chromium
npx playwright test                       # needs the demo running on port 8080
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2025 Rudra Dubey
