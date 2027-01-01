# Contributing

You need Python 3.12, Node 22 and Docker.

## Set up

```bash
docker run -d --name ticketing-test-mongo -p 127.0.0.1:27018:27017 mongo:7

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

cd Frontend/frontend && npm ci
```

Run the API with demo data, and the web app with live reload in a second terminal:

```bash
MONGODB_URL=mongodb://localhost:27018/ticketing_dev DEMO_MODE=true uvicorn app.main:app --reload
cd Frontend/frontend && npm run dev
```

## Before you open a pull request

CI runs the same commands:

```bash
ruff check . && ruff format --check . && pytest
python -m evals.run --provider local

cd Frontend/frontend
npm run lint && npm test && npm run build

docker compose up -d --build --wait     # browser tests run against the real containers
npx playwright install chromium
npx playwright test
```

The tests use the MongoDB on port 27018 and refuse any server that is not local.

## Rules

- **Only invented data** in tests, fixtures, screenshots and issues: `example.com` addresses, `555-01xx` phone numbers.
- **A change to triage** (prompt, local model, training data, masking) needs the output of `evals.run` before and after
  in the pull request. Do not copy tickets from `evals/triage_eval.jsonl` into the training data: it would make the
  score meaningless.
- **Old data must still load.** People upgrade with a full database, so give every new document field a default.
- **A bug fix** comes with a test that fails without it.
