"""Turn notifications: who gets told, when, and that real email/ntfy messages go out."""

import json
import socketserver
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from echoes.engine import legal_actions
from echoes.notify import Notifier, NotifySettings, clean_contact
from echoes.server import Lobby, serve

MAIL = dict(smtp_host="mail.invalid", smtp_from="Race Condition <rc@example.test>")


class FakeNotifier(Notifier):
    def __init__(self, settings):
        super().__init__(settings)
        self.sent = []

    def send(self, contact, subject, text, link, label):
        self.sent.append(dict(contact=contact, subject=subject, text=text, link=link, label=label))
        return list(contact)


def wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def lobby_with(delay=60, remind=3600, **kw):
    n = FakeNotifier(NotifySettings(delay=delay, remind=remind, **MAIL, **kw))
    return Lobby(None, bot_delay=0, notifier=n, public_url="https://race.example", tick=None), n


def test_contact_details_are_checked():
    on = NotifySettings(**MAIL)
    assert clean_contact("ann@example.com", "", on) == {"email": "ann@example.com"}
    assert clean_contact("", "rc-AbCdEf123456", on) == {"ntfy": "rc-AbCdEf123456"}
    assert clean_contact("", "", on) == {}
    assert "email address" in clean_contact("not an email", "", on)
    assert "email address" in clean_contact("a@b.com\r\nBcc: x@y.com", "", on)
    assert "12 to 64" in clean_contact("", "short", on)
    assert "12 to 64" in clean_contact("", "../../admin/topic", on)
    assert "does not send email" in clean_contact("ann@example.com", "", NotifySettings())
    assert "does not send ntfy" in clean_contact("", "rc-AbCdEf123456", NotifySettings(ntfy_server=None))
    assert clean_contact(5, None, on) == "Bad request."


def test_absent_player_hears_once_then_one_reminder():
    lobby, n = lobby_with()
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    cur = g.state.current
    assert g.set_contact(cur, "ann@example.com", "") is None
    t0 = g.turn["since"]
    lobby.tick(t0 + 30)
    assert n.sent == []                                  # not yet
    lobby.tick(t0 + 61)
    assert len(n.sent) == 1 and n.sent[0]["subject"].startswith("Your move")
    assert n.sent[0]["link"] == f"https://race.example/play/{g.seats[cur]['token']}"
    lobby.tick(t0 + 600)
    assert len(n.sent) == 1                              # only once per turn
    lobby.tick(t0 + 3601)
    assert len(n.sent) == 2 and n.sent[1]["subject"].startswith("Still your move")
    lobby.tick(t0 + 99999)
    assert len(n.sent) == 2                              # one reminder only


def test_no_message_while_the_page_is_open_or_just_closed():
    lobby, n = lobby_with()
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    cur = g.state.current
    g.set_contact(cur, "", "rc-AbCdEf123456")
    t0 = g.turn["since"]
    g.watch(cur, True)                                   # tab open
    lobby.tick(t0 + 500)
    assert n.sent == []
    g.watch(cur, False)                                  # closed just now
    lobby.tick(time.time() + 30)
    assert n.sent == []
    lobby.tick(time.time() + 61)                         # gone long enough
    assert len(n.sent) == 1


def test_new_turn_restarts_the_clock_and_game_over_tells_everyone():
    lobby, n = lobby_with()
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    for i in range(2):
        g.set_contact(i, f"p{i}@example.com", "")
    first = g.state.current
    a = legal_actions(g.state)[0]
    assert g.move(first, a.kind, a.card, list(a.targets)) is None
    assert g.turn["seat"] == g.state.current != first and not g.turn["sent"]
    while not g.state.game_over:
        a = legal_actions(g.state)[0]
        assert g.move(g.state.current, a.kind, a.card, list(a.targets)) is None
    over = [m for m in n.sent if m["subject"].startswith("Game over")]
    assert len(over) == 2
    assert "wins" in over[0]["text"] or "Shared win" in over[0]["text"]
    assert g.turn is None
    lobby.tick(time.time() + 10**6)
    assert len(n.sent) == len(over)                      # nothing after the end


def test_bots_and_players_without_details_are_never_messaged():
    lobby, n = lobby_with(delay=0)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    lobby.tick(time.time() + 10**5)
    assert n.sent == []


def test_a_seat_never_sees_another_seats_contact():
    lobby, n = lobby_with()
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    g.set_contact(0, "ann@example.com", "rc-AbCdEf123456")
    assert g.view(0)["notify"]["email"] == "ann@example.com"
    other = json.dumps(g.view(1))
    assert "ann@example.com" not in other and "rc-AbCdEf123456" not in other


def test_settings_survive_a_restart(tmp_path):
    n = FakeNotifier(NotifySettings(**MAIL))
    lobby = Lobby(tmp_path, bot_delay=0, notifier=n, tick=None)
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    g.set_contact(1, "bo@example.com", "")
    g.turn["sent"] = True
    g.save()
    again = Lobby(tmp_path, bot_delay=0, notifier=n, tick=None).games[g.id]
    assert again.seats[1]["notify"] == {"email": "bo@example.com"}
    assert again.turn["sent"] is True                    # no repeat message after a restart


# ---- end to end: real smtplib / urllib against local fake servers ------------------

class FakeSMTP(socketserver.StreamRequestHandler):
    mails: list = []

    def handle(self):
        w = lambda s: (self.wfile.write((s + "\r\n").encode()), self.wfile.flush())
        w("220 fake ESMTP")
        data, buf = False, []
        for raw in self.rfile:
            line = raw.decode().rstrip("\r\n")
            if data:
                if line == ".":
                    data = False
                    FakeSMTP.mails.append("\n".join(buf))
                    buf = []
                    w("250 queued")
                else:
                    buf.append(line)
                continue
            cmd = line[:4].upper()
            if cmd == "DATA":
                data = True
                w("354 go ahead")
            elif cmd == "QUIT":
                w("221 bye")
                return
            else:
                w("250 ok")


class FakeNtfy(BaseHTTPRequestHandler):
    posts: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        FakeNtfy.posts.append(dict(path=self.path, title=self.headers["Title"], click=self.headers.get("Click"), body=body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


@pytest.fixture
def servers(tmp_path):
    FakeSMTP.mails, FakeNtfy.posts = [], []
    smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeSMTP)
    ntfy = ThreadingHTTPServer(("127.0.0.1", 0), FakeNtfy)
    for s in (smtp, ntfy):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    cfg = NotifySettings(delay=60, smtp_host="127.0.0.1", smtp_port=smtp.server_address[1], smtp_security="none",
                         smtp_from="rc@example.test", ntfy_server=f"http://127.0.0.1:{ntfy.server_address[1]}")
    httpd = serve("127.0.0.1", 0, tmp_path, None, "https://race.example", 0.0, cfg)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd, f"http://127.0.0.1:{httpd.server_address[1]}"
    for s in (httpd, smtp, ntfy):
        s.shutdown()


def post(url, obj):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(req))


def test_end_to_end_email_and_ntfy(servers):
    httpd, base = servers
    lobby = httpd.RequestHandlerClass.lobby
    g = lobby.create("race", [("human", "Ann"), ("human", "Bo")], seed=4)
    tok = g.seats[g.state.current]["token"]
    with pytest.raises(urllib.error.HTTPError) as e:
        post(f"{base}/api/{tok}/notify", {"email": "nope", "ntfy": ""})
    assert e.value.code == 409
    v = post(f"{base}/api/{tok}/notify", {"email": "ann@example.com", "ntfy": "rc-AbCdEf123456"})
    assert v["notify"]["email"] == "ann@example.com" and v["notify"]["ntfy"] == "rc-AbCdEf123456"
    assert sorted(post(f"{base}/api/{tok}/notify-test", {})["sent"]) == ["email", "ntfy"]
    with pytest.raises(urllib.error.HTTPError) as e:     # one test a minute
        post(f"{base}/api/{tok}/notify-test", {})
    assert e.value.code == 409
    assert wait_for(lambda: FakeSMTP.mails and FakeNtfy.posts)
    lobby.tick(g.turn["since"] + 61)
    assert wait_for(lambda: len(FakeSMTP.mails) == 2 and len(FakeNtfy.posts) == 2)
    mail = FakeSMTP.mails[1]
    assert "To: ann@example.com" in mail and "Subject: Your move in Race Condition" in mail
    assert f"https://race.example/play/{tok}" in mail
    push = FakeNtfy.posts[1]
    assert push["path"] == "/rc-AbCdEf123456" and push["title"].startswith("Your move")
    assert push["click"] == f"https://race.example/play/{tok}"
