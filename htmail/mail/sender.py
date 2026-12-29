"""SMTP transport, isolated behind an interface so tests never open a socket.

The translated messages are carried over from the original send-email.py:
"use an app-specific password from appleid.apple.com" is worth considerably
more to a stranger than "535 5.7.8".
"""
import smtplib
import ssl

from htmail.mail.accounts import security_of
from htmail.mail.message import envelope, needs_smtputf8, wire_bytes

TIMEOUT = 30
# The ports whose usual mode is known well enough to name a mismatch.
USUAL_MODE = {465: "tls", 587: "starttls", 25: "starttls"}


MAYBE_DELIVERED = (
    "The connection failed after the message was handed to the server, so "
    "it may already have been delivered. Check your Sent folder, or ask a "
    "recipient, before sending it again.")


class SendError(RuntimeError):
    def __init__(self, message: str, *, maybe_delivered: bool = False):
        super().__init__(message)
        # True when the server may have the message even though this failed:
        # sending again could deliver it twice.
        self.maybe_delivered = maybe_delivered


class _DeliveryUnknown(Exception):
    """The message was handed over and then the connection failed."""

    def __init__(self, cause: Exception):
        super().__init__(str(cause))
        self.cause = cause


def _watch_handover(server) -> list[bool]:
    """A flag that goes up once the server has asked for the message.

    smtplib.sendmail runs MAIL and RCPT, then data(), which sends DATA and
    waits for a 354 before it sends a byte of the message. A failure before
    that 354 means the server never had the message, and saying so lets
    the user simply try again. After it the server may have all of it, and
    saying "could not reach the server" then invites a duplicate.

    It reads the reply to DATA through the server's own getreply(), so if
    a future smtplib stopped going through data() the flag would stay
    down: a drop would be reported as a plain failure, as before.
    """
    handed_over = [False]
    original_data = getattr(server, "data", None)
    original_getreply = getattr(server, "getreply", None)
    if original_data is None or original_getreply is None:
        return handed_over
    awaiting = [False]   # True between DATA and the server's reply to it

    def getreply():
        reply = original_getreply()
        if awaiting[0]:
            awaiting[0] = False
            handed_over[0] = reply[0] == 354
        return reply

    def data(msg):
        awaiting[0] = True
        try:
            return original_data(msg)
        finally:
            awaiting[0] = False

    server.getreply = getreply
    server.data = data
    return handed_over


def _hang_up(server) -> None:
    """QUIT and close, ignoring failures: by now the message's fate is
    settled, and a server that answers QUIT badly has still taken it."""
    try:
        server.__exit__(None, None, None)
    except Exception:  # noqa: BLE001, S110 - nothing left to decide
        pass


class SMTPTransport:
    def _connect(self, account, password):
        context = ssl.create_default_context()
        mode = security_of(account)
        if mode == "tls":
            server = smtplib.SMTP_SSL(account["host"], account["port"],
                                      timeout=TIMEOUT, context=context)
            server.ehlo()
        else:
            server = smtplib.SMTP(account["host"], account["port"],
                                  timeout=TIMEOUT)
            server.ehlo()
            if mode == "starttls":
                server.starttls(context=context)
                server.ehlo()
        server.login(account["user"], password)
        return server

    def send(self, account, password, msg):
        """Send, and return the recipients the server refused (smtplib's
        {address: (code, reply)}); an empty dict means every one took it.

        Not a `with` block: its exit sends QUIT and raises if the reply is
        not 221, which turned a delivered message into a reported failure.
        """
        # sendmail with our own serialisation rather than send_message, so the
        # bytes on the socket are the bytes message details reported.
        sender, recipients = envelope(msg)
        options = ("SMTPUTF8", "BODY=8BITMIME") if needs_smtputf8(msg) else ()
        server = self._connect(account, password)
        handed_over = _watch_handover(server)
        try:
            return server.sendmail(sender, recipients, wire_bytes(msg),
                                   options) or {}
        except smtplib.SMTPResponseException as exc:
            # 421 is the server closing the connection. After the message
            # that is a drop like any other: it may already have it.
            if handed_over[0] and exc.smtp_code == 421:
                raise _DeliveryUnknown(exc) from exc
            raise   # the server answered, and the answer was no
        except Exception as exc:
            if handed_over[0]:
                raise _DeliveryUnknown(exc) from exc
            raise
        finally:
            _hang_up(server)

    def check(self, account, password):
        with self._connect(account, password) as server:
            server.noop()


def _port_hint(account: dict) -> str:
    """A STARTTLS client on 465 and an SSL client on 587 both fail as a hang
    or a garbled handshake, which reads like a network problem. Name it."""
    usual = USUAL_MODE.get(account.get("port"))
    mode = security_of(account)
    if usual is None or mode == "none" or mode == usual:
        return ""
    return (" The security setting may not suit the port: 465 normally uses "
            "SSL/TLS and 587 uses STARTTLS.")


def _is_zoho(host: str) -> bool:
    """smtp.zoho.com, smtppro.zoho.eu, smtp.zohocloud.ca and the rest."""
    return any(label in ("zoho", "zohocloud")
               for label in host.lower().split("."))


def translate(exc: Exception, account: dict) -> str:
    host = account.get("host", "")
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        if "me.com" in host or "icloud" in host:
            return (
                "Authentication was rejected. iCloud needs an app-specific "
                "password from appleid.apple.com (Sign-In and Security -> "
                "App-Specific Passwords), and you must sign in with your "
                "primary Apple ID rather than an alias."
            )
        if _is_zoho(host):
            # A Zoho account signs in only on its own region's server, and
            # paid custom-domain accounts use smtppro: the wrong one fails
            # as a bad password, not as an unreachable host.
            return (
                "Authentication was rejected. Zoho needs an app-specific "
                "password when two-factor authentication is on: create one "
                "in Zoho Accounts under Security -> App Passwords. Check the "
                "server too: paid custom-domain accounts use smtppro instead "
                "of smtp, and accounts outside the US use their region's "
                "server, such as smtp.zoho.eu. Zoho Mail lists the right one "
                "for your account in its settings, under Server "
                "Configuration Details."
            )
        return (
            "Authentication was rejected. If this account has two-factor "
            "authentication enabled, you need an app password rather than "
            "your normal one."
        )
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return (
            f'{account.get("from_addr", "the from address")} was refused as a '
            "sender. It has to be an address this account is verified to send "
            "from."
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        addresses = ", ".join(exc.recipients)
        return f"The server refused these recipients: {addresses}"
    if isinstance(exc, smtplib.SMTPException):
        return f"The mail server rejected the message: {exc}"
    if isinstance(exc, (OSError, ssl.SSLError)):
        return (
            f'Could not reach {host}:{account.get("port")}. Check the host, '
            f"the port, and whether this machine is online. ({exc})"
            + _port_hint(account)
        )
    return str(exc)


def _run(operation, account, password, transport):
    if not password:
        raise SendError(
            "No password is stored for this account. Add one in the account "
            "settings before sending."
        )
    transport = transport or SMTPTransport()
    try:
        return operation(transport)
    except _DeliveryUnknown as exc:
        raise SendError(f"{MAYBE_DELIVERED} ({translate(exc.cause, account)})",
                        maybe_delivered=True) from exc.cause
    except Exception as exc:
        raise SendError(translate(exc, account)) from exc


def _refused(refused) -> list[str]:
    out = []
    for address, reply in (refused or {}).items():
        code, text = reply
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        out.append(f"{address} ({code} {text})")
    return out


def deliver(msg, account, password, transport=None) -> tuple[int, list[str]]:
    """Send `msg`. Returns its size on the wire and the recipients the
    server refused, each with the server's reason. The message went to
    everyone else, so a partial refusal is a send, not a failure."""
    refused = _run(lambda t: t.send(account, password, msg), account,
                   password, transport)
    return len(wire_bytes(msg)), _refused(refused)


def send_message(msg, account, password, transport=None) -> int:
    return deliver(msg, account, password, transport)[0]


# Named check_ rather than test_ so pytest does not collect it as a test
# wherever it is imported.
def check_connection(account, password, transport=None) -> None:
    _run(lambda t: t.check(account, password), account, password, transport)
