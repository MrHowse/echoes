"""Turn notifications for slow games, sent by the server (standard library only).

Channels
- email: through an SMTP account the server operator configures (smtplib).
- ntfy:  an HTTP POST to <ntfy server>/<topic>; the player subscribes to that topic in the
         ntfy app (https://ntfy.sh, or a self-hosted ntfy server).
A third channel, a browser alert while the game tab is open, lives in the page (web/app.html).

Policy (see Game.check_notify): a player is notified once when it has been their turn for
`delay` seconds and they have not had the game open for `delay` seconds; one reminder follows
after `remind` seconds if it is still their turn. Players set their own contact details on
their seat page; nobody else's page ever receives them.
"""

from __future__ import annotations

import queue
import re
import smtplib
import ssl
import threading
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage

EMAIL_RE = re.compile(r"^[^@\s<>\"',;:()\[\]\\]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{12,64}$")
SECURITY = ("starttls", "ssl", "none")


@dataclass
class NotifySettings:
    delay: float = 180.0              # seconds into a turn before an absent player is notified
    remind: float = 86_400.0          # seconds into a turn for the one reminder (0 = no reminder)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_security: str = "starttls"   # starttls (port 587), ssl (port 465) or none (local relay)
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    ntfy_server: str | None = "https://ntfy.sh"
    timeout: float = 20.0

    def __post_init__(self):
        if self.smtp_security not in SECURITY:
            raise ValueError(f"smtp_security must be one of {SECURITY}")
        if self.ntfy_server:
            self.ntfy_server = self.ntfy_server.rstrip("/")

    @property
    def email_ok(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def ntfy_ok(self) -> bool:
        return bool(self.ntfy_server)

    def public(self) -> dict:
        """What a seat page may know about the server's set-up (no hosts or accounts)."""
        return dict(emailOn=self.email_ok, ntfyOn=self.ntfy_ok, ntfyServer=self.ntfy_server or "",
                    delayMinutes=round(self.delay / 60, 1), remindHours=round(self.remind / 3600, 1))


def clean_contact(email, topic, settings: NotifySettings) -> dict | str:
    """Validate a player's contact details. Returns the cleaned dict or an error message."""
    if not isinstance(email, (str, type(None))) or not isinstance(topic, (str, type(None))):
        return "Bad request."
    email = (email or "").strip()
    topic = (topic or "").strip()
    out = {}
    if email:
        if not settings.email_ok:
            return "This server does not send email."
        if len(email) > 254 or not EMAIL_RE.match(email):
            return "That does not look like an email address."
        out["email"] = email
    if topic:
        if not settings.ntfy_ok:
            return "This server does not send ntfy notifications."
        if not TOPIC_RE.match(topic):
            return "An ntfy topic needs 12 to 64 letters, digits, - or _ (long, so nobody can guess it)."
        out["ntfy"] = topic
    return out


class Notifier:
    """Sends messages on a background thread so a slow mail server never holds up a game."""

    def __init__(self, settings: NotifySettings, log=print):
        self.settings, self.log = settings, log
        self.q: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()

    def send(self, contact: dict, subject: str, text: str, link: str | None, label: str) -> list[str]:
        """Queue one message to every channel in `contact`. Returns the channels used."""
        used = []
        if contact.get("email") and self.settings.email_ok:
            used.append("email")
        if contact.get("ntfy") and self.settings.ntfy_ok:
            used.append("ntfy")
        for ch in used:
            self.q.put((ch, dict(contact), subject, text, link, label))
        if used:
            with self._lock:
                if self._worker is None or not self._worker.is_alive():
                    self._worker = threading.Thread(target=self._run, daemon=True)
                    self._worker.start()
        return used

    def _run(self) -> None:
        while True:
            try:
                item = self.q.get(timeout=30)
            except queue.Empty:
                return
            ch, contact, subject, text, link, label = item
            try:
                self.deliver(ch, contact, subject, text, link)
                self.log(f"notify: {ch} sent for {label}")
            except Exception as e:   # never log the address or topic
                self.log(f"notify: {ch} for {label} failed: {type(e).__name__}: {str(e)[:120]}")
            finally:
                self.q.task_done()

    def deliver(self, channel: str, contact: dict, subject: str, text: str, link: str | None) -> None:
        if channel == "email":
            self._email(contact["email"], subject, text + (f"\n\nOpen your seat: {link}" if link else ""))
        elif channel == "ntfy":
            self._ntfy(contact["ntfy"], subject, text, link)

    def _email(self, to: str, subject: str, body: str) -> None:
        s = self.settings
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
        msg.set_content(body)
        ctx = ssl.create_default_context()
        if s.smtp_security == "ssl":
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.timeout, context=ctx)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.timeout)
        with server:
            if s.smtp_security == "starttls":
                server.starttls(context=ctx)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password or "")
            server.send_message(msg)

    def _ntfy(self, topic: str, title: str, text: str, link: str | None) -> None:
        headers = {"Title": title.encode("ascii", "replace").decode(), "Tags": "computer"}
        if link:
            headers["Click"] = link
        req = urllib.request.Request(f"{self.settings.ntfy_server}/{topic}", data=text.encode("utf-8"),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.settings.timeout) as r:
            r.read()
