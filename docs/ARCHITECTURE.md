# Architecture

```mermaid
flowchart LR
    C[Customer] -->|POST /api/tickets| API[FastAPI]
    API -->|one insert: ticket + job| DB[(MongoDB)]
    W[Triage worker] -->|claim with lease| DB
    W --> R[Redaction] --> M{Gemini or<br/>built-in model}
    M --> D{Confidence in a<br/>trusted band?}
    D -->|yes| A[Set fields, assign, email]
    D -->|no| Q[Review queue]
    A -->|1 in 10| Q
    Q -->|agent confirms or corrects| E[Agreement per band and model]
    E -->|moves the threshold| D
```

The worker runs inside the API process. Every process may run one: a claim is atomic, so two workers never hold the same
ticket.

## Decisions

### The ticket is its own queue entry

*Problem:* saving a ticket and then publishing a job are two writes. A crash between them leaves a ticket nobody triages.

*Choice:* a `triage` field inside the ticket holds state, attempts and a lease. `find_one_and_update` claims the oldest due
ticket. Every write after that requires the same attempt number, so a worker that was paused past its lease cannot overwrite
newer work.

*Cost:* workers poll every two seconds when idle (a new ticket in the same process wakes them at once). The queue
has not been load tested. At high volume a real broker would be the better tool.

### Trust is measured per band and per model

*Problem:* a model's own confidence is a claim and not a measurement. Language models often report 0.95 for everything.

*Choice:* completed reviews are grouped into confidence bands. Starting from the top, a band is trusted while the lower end
of its Wilson interval meets the target. The walk stops at the first band that does not, because the threshold is a single
cut. Gemini aliases such as `-latest` can change without notice, so the version the API reports is the key and a new version
starts from zero.

*Why Wilson:* 3 right out of 3 is 100%, but it proves little. The lower bound for it is 44%.

*Cost:* slow start. A band needs at least 16 reviews, and more once it has made a mistake.

### One in ten automatic decisions is audited

If only doubtful tickets were reviewed, nothing would be learned about the confident ones after automation starts. If
corrections alone were counted, the record would hold only mistakes. So a random share of automatic decisions goes to review,
and corrections made outside that sample are stored but not counted.

### Confidence below the line changes nothing

The suggestion is shown, but priority, type and assignee stay as they were until a person decides. A wrong guess that is
already filled in is easy to overlook.

### MongoDB text search for similar tickets

Full-text search finds 20 candidates, and cosine similarity with rare words weighted up (TF-IDF) picks up to three. This needs no second database and no
embedding cost. It misses tickets that say the same thing in other words. When that starts to hurt, embeddings replace one
function, `similar_tickets`.

## Speed

Measured through the web port with 20,000 invented tickets, the whole stack on one laptop with 8 GB of memory (12 requests
each, median):

| Request | Time |
|---|---|
| One ticket | 11 ms |
| Queue, first page | 60 ms |
| Text search | 60 ms |
| Overview | 118 ms |
| Similar tickets | 202 ms |
| 20 people loading the queue at once | 301 ms, 64 requests per second |

## Security

| Risk | What is done |
|---|---|
| Ticket text instructs the model | Instructions and ticket data are separate, output is limited to a fixed schema, suspicious text always goes to a person. The pattern list is short and English only: it caught 4 of 20 attacks in the test set |
| Personal data sent to the AI provider | Emails, phones, cards, Aadhaar, PAN and secrets are replaced first. **Names and postal addresses are not** |
| One customer's data in another's reply | Past answers are redacted, and a person sends every reply |
| Forged sessions | The API does not start with a missing, short or known `SECRET_KEY` |
| Guessing ticket ids | Another customer's ticket answers 404, the same as one that does not exist |
| HTML in tickets | Escaped in emails and in the web app |
| Password guessing | Five failures per email in five minutes |
| Stolen session | Changing or resetting the password ends every older session. So does deactivating the account |
| Password reset links | Signed with a key that contains the current password hash, so a link works once and nothing is stored. The answer is the same for unknown addresses |
| Demo login on real data | Demo mode refuses a database with real users |

## Known limits

- **One organisation per install.** There is no multi-tenancy.
- **Reviewers see the suggestion first**, which makes agreeing easy. Agreement is probably a little too high. A blind sample
  would fix this.
- **Email addresses are not verified at sign-up.** Somebody can register with an address that is not theirs.
- **Email goes out, it does not come in.** Customers answer in the web app.
- **Rate limits are kept per process.** With several API processes, move them to MongoDB.
- **Ticket search reads every ticket the user may see.** At 20,000 tickets it takes 60 ms, and the time grows with the
  number of tickets.
- **The audit trail is written after the change**, not in the same transaction. A crash in between can lose an entry, never
  the change.
- **Gemini has not been scored yet** on the test set in this repository. Run `python -m evals.run --provider gemini` before
  trusting it, especially against injection: the built-in model cannot follow instructions, a language model can.
