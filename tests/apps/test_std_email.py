"""std.email against a mail server of this file on 127.0.0.1 (an imitator: it speaks SMTP with, without and with later TLS, and keeps the letters).  No real mail service was asked.

The letters are read with Python's own `email` package, so what std.email writes is checked by a reader that knows nothing of it.
Run: python3 -m unittest discover -s tests/apps -p test_std_email.py -v"""
import base64
import email
import email.policy
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import appsupport as A

PASSWORD = "fake-pässword-0123"
PROGRAM = '''import std.email as email
import std.json as json
import std.system as system
for step in json.load(system.getenv("STEPS")) {
    let s = step["server"]
    let l = step["letter"]
    try {
        let server = email.server(s["host"], s["user"], s["password"], port = s["port"], sender = s["sender"], tls = s["tls"], timeout = s["timeout"])
        email.send(server, l["to"], l["subject"], l["text"], html = l["html"], files = l["files"], cc = l["cc"], bcc = l["bcc"], reply_to = l["reply_to"])
        print("sent")
    } catch e { print(json.encode(e.message)) }
}
'''
LETTER = {"to": "ann@example.com", "subject": "Hello", "text": "One\nTwo", "html": None, "files": [], "cc": [], "bcc": [], "reply_to": None}


class MailServer:
    """one connection after the other; `rules` change an answer: {"RCPT TO:<bob@example.com>": "550 5.1.1 no such mailbox"}"""

    def __init__(self, tls="none", context=None, rules=None, offers=("SIZE 1000000", "AUTH LOGIN PLAIN"), silent=""):
        self.tls, self.context, self.rules, self.offers, self.silent = tls, context, rules or {}, offers, silent
        self.letters, self.talk, self.sign_ins = [], [], []
        self.ended = False
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def close(self):
        """the thread closes the socket itself: were it closed here, the next server could get the same number, and this thread would answer its client with the rules of this one"""
        self.ended = True
        try:
            self.socket.shutdown(socket.SHUT_RDWR)          # accept() comes back
        except OSError:
            pass

    def serve(self):
        with self.socket:
            self.answer_all()

    def answer_all(self):
        while not self.ended:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            try:
                connection.settimeout(60)
                self.one(connection)
            except (OSError, ssl.SSLError, EOFError):
                pass
            finally:
                connection.close()

    def one(self, c):
        secure = False
        if self.tls == "start":
            c, secure = self.context.wrap_socket(c, server_side=True), True
        with c:
            f = c.makefile("rb")

            def say(text):
                c.sendall(text.encode() + b"\r\n")

            def line():
                data = f.readline()
                if not data:
                    raise EOFError
                assert data.endswith(b"\r\n"), data
                self.talk.append(data.decode()[:-2])
                return self.talk[-1]
            say(self.rules.get("hello", "220 imitator ESMTP"))
            sender, to = None, []
            while True:
                said = line()
                word = said.split(" ")[0].upper()
                if said == self.silent or word == self.silent:
                    threading.Event().wait(5)
                    return
                if said in self.rules or word in self.rules:
                    say(self.rules.get(said) or self.rules[word])
                elif word == "EHLO":
                    offers = [o for o in self.offers if secure or self.tls != "starttls" or not o.startswith("AUTH")] + (["STARTTLS"] if self.tls == "starttls" and not secure else [])
                    c.sendall("".join("250%s%s\r\n" % (" " if i == len(offers) else "-", o) for i, o in enumerate(["imitator greets you", *offers])).encode())
                elif word == "STARTTLS" and self.tls == "starttls":
                    say("220 go on")
                    c = self.context.wrap_socket(c, server_side=True)
                    f, secure, sender, to = c.makefile("rb"), True, None, []
                elif word == "AUTH":
                    if said.startswith("AUTH PLAIN "):
                        _, user, password = base64.b64decode(said[11:]).decode().split("\0")
                    else:
                        say("334 VXNlcm5hbWU6")
                        user = base64.b64decode(line()).decode()
                        say("334 UGFzc3dvcmQ6")
                        password = base64.b64decode(line()).decode()
                    self.sign_ins.append((user, password, secure))
                    say("235 welcome" if password == PASSWORD else "535 5.7.8 not accepted: %s" % password)
                elif word == "MAIL":
                    sender = re.fullmatch(r"MAIL FROM:<(.*)>( SIZE=\d+)?", said).group(1)
                    say("250 ok")
                elif word == "RCPT":
                    to.append(re.fullmatch(r"RCPT TO:<(.*)>", said).group(1))
                    say("250 ok")
                elif word == "DATA":
                    say("354 go on")
                    data = b""
                    while not data.endswith(b"\r\n.\r\n"):
                        data += f.readline()
                    self.letters.append((sender, to, data[:-3], secure))
                    if self.silent == "END":
                        threading.Event().wait(5)
                        return
                    say(self.rules.get("END", "250 queued"))
                elif word == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("500 what?")


class Email(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="std_email_"))
        (cls.dir / "app.yus").write_text(PROGRAM, encoding="utf-8")
        done = subprocess.run(A.compiler_command(cls.dir / "app.yus", cls.dir / "app"), capture_output=True, text=True, cwd=A.ROOT, timeout=900)
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def certificate(self, name):
        """(context of the server, file that a client trusts) for a certificate of `name`"""
        if not shutil.which("openssl"):
            self.skipTest("no openssl: NOT MEASURED")
        key, cert = self.dir / (name + ".key"), self.dir / (name + ".pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=" + name, "-addext", "subjectAltName=" + ("IP:" if name[0].isdigit() else "DNS:") + name],
                       check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        return context, cert

    def helpers(self):
        import syshelpers
        folder, reason = syshelpers.build_dir()
        if folder is None:
            self.skipTest(reason)
        return str(folder)

    def server(self, *args, **more):
        made = MailServer(*args, **more)
        self.addCleanup(made.close)
        return made

    def send(self, server, *letters, env=None, **more):
        """what the program says for every letter"""
        import json
        given = {"host": "127.0.0.1", "port": server if isinstance(server, int) else server.port, "user": None, "password": None, "sender": "Shop <shop@example.com>", "tls": None, "timeout": 20, **more}
        steps = self.dir / "steps.json"
        steps.write_text(json.dumps([{"server": given, "letter": {**LETTER, **letter}} for letter in letters or [{}]]), encoding="utf-8")
        done = subprocess.run([str(self.dir / "app")], capture_output=True, text=True, timeout=200, cwd=self.dir, env={"PATH": "/usr/bin:/bin", "STEPS": str(steps), **(env or {})})
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout[-1000:])
        self.assertNotIn("fake-p", done.stdout, "the password is told")
        return [x if x == "sent" else json.loads(x) for x in done.stdout.splitlines()]

    def read(self, raw):
        for line in raw.split(b"\r\n"):
            self.assertLessEqual(len(line), 998)
            self.assertNotIn(b"\n", line)
            self.assertNotIn(b"\r", line)
        self.assertTrue(raw.isascii())
        letter = email.message_from_bytes(raw, policy=email.policy.default)
        for part in letter.walk():
            self.assertEqual(part.defects, [])
        return letter

    def test_a_short_letter(self):
        server = self.server()
        self.assertEqual(self.send(server), ["sent"])
        sender, to, raw, secure = server.letters[0]
        self.assertEqual((sender, to, secure), ("shop@example.com", ["ann@example.com"], False))
        letter = self.read(raw)
        self.assertEqual([letter[h] for h in ("From", "To", "Subject", "MIME-Version", "Cc", "Reply-To", "Bcc")], ['Shop <shop@example.com>', "ann@example.com", "Hello", "1.0", None, None, None])
        self.assertEqual((letter.get_content_type(), letter.get_content()), ("text/plain", "One\r\nTwo"))
        self.assertRegex(letter["Message-ID"], r"^<[0-9a-f]{32}@example\.com>$")
        import datetime
        self.assertLess(abs((datetime.datetime.now(datetime.timezone.utc) - letter["Date"].datetime).total_seconds()), 120)
        self.assertEqual(server.talk[-1], "QUIT")
        self.assertEqual([x for x in server.talk if x.startswith("AUTH")], [])

    def test_everything_in_one_letter(self):
        server = self.server()
        data = bytes(range(256)) * 1000 + b"end"                        # longer than one piece, and no multiple of 57
        (self.dir / "отчёт 1.bin").write_bytes(data)
        (self.dir / "empty.txt").write_bytes(b"")
        subject = "Ваш заказ № 5 «чай» готов, приходите за ним в любое удобное время 🙂"
        text = "Первая\n.точка в начале\n.\n\nпоследняя " + "x" * 5000
        self.assertEqual(self.send(server, {"to": ["Аня Ли <ann@example.com>", "bob@example.com"], "cc": 'Lee, "Al" <al@example.com>', "bcc": ["hidden@example.com", "bob@example.com"], "subject": subject, "text": text,
                                            "html": "<p>Чай</p>\n", "files": ["отчёт 1.bin", str(self.dir / "empty.txt"), {"name": "a.csv", "data": "x;y\n"}, {"name": 'q"\\.txt', "data": [0, 255, 10], "mime": "application/x-own"}],
                                            "reply_to": ["help@example.com"]}), ["sent"])
        sender, to, raw, _ = server.letters[0]
        self.assertEqual(to, ["ann@example.com", "bob@example.com", "al@example.com", "hidden@example.com"])
        self.assertNotIn(b"hidden", raw)
        self.assertLess(max(len(x) for x in raw.split(b"\r\n\r\n")[0].split(b"\r\n")), 79)
        letter = self.read(raw)
        self.assertEqual(letter["Subject"], subject)
        self.assertEqual([(a.display_name, a.addr_spec) for h in ("To", "Cc", "Reply-To") for a in letter[h].addresses], [("Аня Ли", "ann@example.com"), ("", "bob@example.com"), ('Lee, "Al"', "al@example.com"), ("", "help@example.com")])
        self.assertEqual(letter.get_content_type(), "multipart/mixed")
        first, *files = letter.iter_parts()
        self.assertEqual([p.get_content_type() for p in first.iter_parts()], ["text/plain", "text/html"])
        self.assertEqual([p.get_content() for p in first.iter_parts()], [text.replace("\n", "\r\n"), "<p>Чай</p>\r\n"])
        self.assertEqual([(p.get_filename(), p.get_content_type(), p.get_payload(decode=True)) for p in files],
                         [("отчёт 1.bin", "application/octet-stream", data), ("empty.txt", "text/plain", b""), ("a.csv", "text/csv", b"x;y\n"), ('q"\\.txt', "application/x-own", b"\0\xff\n")])
        size = int(re.search(r"SIZE=(\d+)", "\n".join(server.talk)).group(1))
        self.assertEqual(size, len(raw), "the announced size")

    def test_a_line_break_makes_no_header(self):
        server = self.server()
        bad = [{"subject": "Hi\r\nBcc: eve@example.com"}, {"subject": "Hi\nX: y"}, {"to": "ann@example.com\r\nRCPT TO:<eve@example.com>"}, {"to": "Ann\nX: y <ann@example.com>"}, {"to": "a@b.c> SIZE=1"}, {"to": "<a@b.c>x"}, {"to": "a b@c.d"}, {"to": "ann"},
               {"to": "ann@"}, {"to": "ann@b..c"}, {"to": "a@b.c, d@e.f"}, {"to": "аня@example.com"}, {"to": ["ok@example.com", "x@y@z"]}, {"to": []}, {"reply_to": "a@b.c\n"}, {"files": [{"name": "a\r\nX: y", "data": "1"}]},
               {"files": [{"name": "a", "data": "1", "mime": "text/plain\r\nX: y"}]}, {"files": ["nothing.txt"]}, {"to": ["a%d@b.c" % i for i in range(101)]}]
        said = self.send(server, *bad)
        self.assertEqual([x.startswith("std.email.send: ") for x in said], [True] * len(bad), said)
        self.assertEqual((server.letters, server.talk), ([], []), "nothing was even tried")
        self.assertIn("several addresses are a list", said[10])
        self.assertIn("nothing.txt", said[17])

    def test_the_server_refuses(self):
        for rules, letter, words in (({"RCPT TO:<bob@example.com>": "550 5.1.1 no such mailbox"}, {"to": ["ann@example.com", "bob@example.com"]}, "nothing was sent: the server refused the recipient bob@example.com (550 5.1.1 no such mailbox)"),
                                     ({"MAIL": "553 not yours"}, {}, "the server refused the sender shop@example.com (553 not yours)"), ({"DATA": "451 busy"}, {}, "the server refused the letter (451 busy); this may pass, try it again later"),
                                     ({"END": "554 spam"}, {}, "the server refused the letter (554 spam)"), ({"hello": "554 go away"}, {}, "the server refused the connection (554 go away)"), ({"hello": "HTTP/1.1 400"}, {}, "this server does not speak SMTP"),
                                     ({"EHLO": "502 no"}, {}, "the server refused the greeting (502 no)")):
            server = self.server(rules=rules)
            said = self.send(server, letter)[0]
            self.assertTrue(said.startswith("std.email.send: " + words), said)
            self.assertEqual(len(server.letters), int("END" in rules))
        said = self.send(self.server(offers=("SIZE 300",)), {"text": "x" * 400})[0]
        self.assertRegex(said, r"the letter is \d+ bytes long, the server takes 300")
        said = self.send(self.server(silent="DATA"), timeout=0.5)[0]
        self.assertIn("did not answer within 0.5 seconds", said)
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        self.assertEqual(self.send(port), ["std.email.send: no connection to 127.0.0.1:%d" % port])

    def test_after_the_letter_was_taken_nothing_is_an_error(self):
        server = self.server(silent="QUIT")
        self.assertEqual(self.send(server, timeout=0.5), ["sent"])          # an error here would make the program send the letter twice

    def test_the_end_of_the_letter_is_not_confirmed(self):
        said = self.send(self.server(silent="END"), timeout=0.5)[0]
        self.assertEqual(said, "std.email.send: the server did not answer within 0.5 seconds, after it had got the whole letter: it may have arrived, sending it again can bring it twice")
        self.assertNotIn("twice", self.send(self.server(silent="DATA"), timeout=0.5)[0], "here nothing was sent")

    def test_signing_in(self):
        for offers in (("AUTH LOGIN PLAIN",), ("AUTH LOGIN",)):
            server = self.server(offers=offers)
            self.assertEqual(self.send(server, user="ann@example.com", password=PASSWORD, sender=None), ["sent"])
            self.assertEqual((server.sign_ins, server.letters[0][0]), ([("ann@example.com", PASSWORD, False)], "ann@example.com"))
        said = self.send(self.server(), user="ann", password="fake-pw")[0]          # the server repeats the password, the error does not
        self.assertTrue(said.startswith("std.email.send: the server refused the user or the password (535)"), said)
        self.assertIn("offers no sign-in", self.send(self.server(offers=()), user="ann", password=PASSWORD)[0])
        self.assertIn("CRAM-MD5", self.send(self.server(offers=("AUTH CRAM-MD5",)), user="ann", password=PASSWORD)[0])

    def test_what_a_server_has_to_be(self):
        for more, words in (({"host": "mail.example.com", "tls": "none"}, "without TLS"), ({"user": "ann"}, "a user needs a password"), ({"password": "fake-p"}, "a user needs a password"), ({"port": 0}, "the port"), ({"host": "a b"}, "the server is a name"),
                            ({"tls": "yes"}, "tls is"), ({"timeout": 0}, "the timeout"), ({"sender": "nobody"}, "this is no address")):
            said = self.send(1, **more)[0]
            self.assertTrue(said.startswith("std.email.server: ") and words in said, said)
        self.assertIn("who is the letter from?", self.send(1, sender=None)[0])

    def test_tls(self):
        env = {"YUMI_HELPER_DIR": self.helpers()}
        good, trusted = self.certificate("127.0.0.1")
        other, trusted_other = self.certificate("other.example")
        for tls in ("start", "starttls"):
            server = self.server(tls, good)
            asked = {"tls": tls, "user": "ann@example.com", "password": PASSWORD}
            letter = {"to": ["Rita <rita@example.com>", "quentin@example.com"], "text": "R\nQ\n" * 20000}         # lines that `openssl s_client` could take for its own commands
            self.assertEqual(self.send(server, letter, env={**env, "SSL_CERT_FILE": str(trusted)}, **asked), ["sent"])
            self.assertEqual((server.sign_ins, server.letters[0][1], server.letters[0][3]), ([("ann@example.com", PASSWORD, True)], ["rita@example.com", "quentin@example.com"], True))
            self.assertEqual(self.read(server.letters[0][2]).get_content(), letter["text"].replace("\n", "\r\n"))
            # a certificate that nobody signed, and one of another name: no password, no letter
            for context, file in ((good, None), (other, trusted_other)):
                server = self.server(tls, context)
                said = self.send(server, env={**env, **({"SSL_CERT_FILE": str(file)} if file else {})}, **asked)[0]
                self.assertIn("certificate", said)
                self.assertEqual((server.sign_ins, server.letters), ([], []))

    def test_no_letter_without_the_promised_tls(self):
        """somebody on the way takes STARTTLS out of the offers: the letter and the password stay here"""
        server = self.server()
        said = self.send(server, env={"YUMI_HELPER_DIR": self.helpers()}, tls="starttls", user="ann", password=PASSWORD)[0]
        self.assertTrue(said.startswith("std.email.send: TLS to 127.0.0.1"), said)
        self.assertEqual((server.sign_ins, server.letters), ([], []))


if __name__ == "__main__":
    unittest.main()
