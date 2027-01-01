# Security

## Report a vulnerability

Use [a private security advisory](https://github.com/dubeyrudra-1808/AI-Ticketing-System/security/advisories/new).
Please do not open a public issue. Only the `main` branch gets fixes.

Include the request or ticket text that triggers the problem, the role you were signed in as, and what you got that
you should not have. Use invented data: no real tickets, names or keys.

Most useful to us:

- a customer who can see another customer's ticket, an internal note or AI data
- a role that can do more than it should
- ticket text that makes the AI route a ticket by itself when it should have gone to a person
- personal data that reaches Google although `app/services/redaction.py` should mask it

## Known limits, not vulnerabilities

- `DEMO_MODE=true` lets anyone sign in as admin without a password. That is its purpose. The API refuses to start in
  demo mode on a database that holds real users.
- Masking finds emails, phone and card numbers, Aadhaar and PAN numbers, and keys. It does not find names or postal
  addresses. Without `GEMINI_API_KEY`, no ticket text leaves the server.
- The check for instructions aimed at the AI is a pattern list. It lowers the risk and does not remove it. The AI can
  only set priority, type, skills, notes and the assignee. It cannot reply to a customer or close a ticket.
- Login limits are counted per API process. A login token stays valid until it expires (30 minutes by default), unless
  the account is deactivated.

## Before other people use your installation

1. Set your own `SECRET_KEY` and `DEMO_MODE=false`. See `.env.example`.
2. Put a reverse proxy with TLS in front of port 8080. Compose opens that port on the local machine only.
3. Back up the `mongo-data` volume. It holds everything.
