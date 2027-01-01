"""Email by SMTP. A failure is logged and never reaches the caller."""

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from jinja2 import Environment

from app.config import settings

logger = logging.getLogger(__name__)

# autoescape: titles, descriptions, replies and notes come from strangers.
_env = Environment(autoescape=True)

ASSIGNED = _env.from_string("""\
<h2>A ticket was assigned to you</h2>
<div style="border: 1px solid #ddd; padding: 15px;">
  <h3>{% if t.number %}#{{ t.number }} {% endif %}{{ t.title }}</h3>
  <p><strong>Priority:</strong> {{ t.priority }}</p>
  <p><strong>Type:</strong> {{ t.ticket_type or "not set" }}</p>
  <p style="white-space: pre-wrap;">{{ t.description }}</p>
  {% if t.ai_notes %}<p><strong>AI notes:</strong> {{ t.ai_notes }}</p>{% endif %}
</div>
<p><a href="{{ link }}">Open the ticket</a></p>
""")

REPLIED = _env.from_string("""\
<p>{{ author }} replied to <strong>{{ t.title }}</strong>:</p>
<div style="border-left: 3px solid #ddd; padding: 0 15px; white-space: pre-wrap;">{{ body }}</div>
<p><a href="{{ link }}">Open the ticket</a> to answer. Replies to this email are not read.</p>
""")

FINISHED = _env.from_string("""\
<p>Your ticket <strong>{{ t.title }}</strong> is now {{ status }}.</p>
{% if status == "resolved" %}
<p>Not solved? <a href="{{ link }}">Reply on the ticket</a> and it opens again.</p>
{% else %}
<p><a href="{{ link }}">Read the conversation</a></p>
{% endif %}
""")

RESET = _env.from_string("""\
<p>Somebody asked for a new password for your {{ app_name }} account.</p>
<p><a href="{{ link }}">Choose a new password</a>. The link works once, for 30 minutes.</p>
<p>Was it not you? Then ignore this email. Your password stays the same.</p>
""")


def enabled() -> bool:
    # Off in demo mode: anyone can sign up there with a stranger's address.
    return bool(settings.smtp_user and settings.smtp_password) and not settings.demo_mode


def _send(message: EmailMessage) -> None:
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(message)


async def _deliver(to: str, subject: str, template, **context) -> None:
    if not enabled():
        return
    try:
        message = EmailMessage()
        # A newline in the title would otherwise start a new header.
        message["Subject"] = " ".join(subject.split())
        message["From"] = settings.from_email
        message["To"] = to
        message.set_content(template.render(app_name=settings.app_name, **context), subtype="html")
        await asyncio.to_thread(_send, message)
    except Exception as exc:
        # Only the type: SMTP errors carry the recipient address.
        logger.warning("Email failed: %s", type(exc).__name__)


def _ticket_link(ticket: dict) -> str:
    return f"{settings.public_url.rstrip('/')}/tickets/{ticket.get('_id')}"


async def send_assignment(to: str, ticket: dict) -> None:
    await _deliver(to, f"Ticket assigned: {ticket['title']}", ASSIGNED, t=ticket, link=_ticket_link(ticket))


async def send_reply(to: str, ticket: dict, author: str, body: str) -> None:
    link = _ticket_link(ticket)
    await _deliver(to, f"New reply: {ticket['title']}", REPLIED, t=ticket, author=author, body=body, link=link)


async def send_finished(to: str, ticket: dict, status: str) -> None:
    link = _ticket_link(ticket)
    await _deliver(to, f"Ticket {status}: {ticket['title']}", FINISHED, t=ticket, status=status, link=link)


async def send_password_reset(to: str, token: str) -> None:
    link = f"{settings.public_url.rstrip('/')}/reset-password?token={token}"
    await _deliver(to, f"New password for {settings.app_name}", RESET, link=link)
