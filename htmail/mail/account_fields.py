"""What an account record holds, and the checks a save runs on it.

Settings only: where the password goes, and how saves are kept apart, is
accounts.py.
"""
import uuid

from htmail.mail.message import MessageError, check_sender


class AccountError(ValueError):
    pass


# How the connection is secured. "tls" is implicit TLS from the first byte
# (SMTP_SSL, usually port 465); "starttls" upgrades a plain connection
# (usually 587); "none" sends the password in the clear and is only accepted
# for a server on this machine, such as a local test inbox.
SECURITY_MODES = ("starttls", "tls", "none")
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


PROVIDERS = {
    "icloud": {"label": "iCloud", "host": "smtp.mail.me.com", "port": 587,
               "security": "starttls"},
    "gmail": {"label": "Gmail", "host": "smtp.gmail.com", "port": 587,
              "security": "starttls"},
    "fastmail": {"label": "Fastmail", "host": "smtp.fastmail.com",
                 "port": 587, "security": "starttls"},
    "outlook": {"label": "Outlook", "host": "smtp-mail.outlook.com",
                "port": 587, "security": "starttls"},
    "resend": {"label": "Resend", "host": "smtp.resend.com", "port": 587,
               "security": "starttls"},
    # Zoho splits personal and free accounts from paid custom-domain ones,
    # and both from regions outside the US (smtp.zoho.eu and so on). The
    # sign-in hint in sender.translate says how to find the right one.
    "zoho": {"label": "Zoho", "host": "smtp.zoho.com", "port": 587,
             "security": "starttls"},
    "zoho-domain": {"label": "Zoho (custom domain)",
                    "host": "smtppro.zoho.com", "port": 587,
                    "security": "starttls"},
    "custom": {"label": "Custom", "host": "", "port": 587,
               "security": "starttls"},
}


def security_of(account: dict) -> str:
    """The connection mode, reading records saved before the field existed:
    those carried only use_starttls, where false meant no encryption."""
    mode = account.get("security")
    if mode:
        return mode
    return "starttls" if account.get("use_starttls", True) else "none"


def validated(data: dict) -> dict:
    """The record to save, before any password: settings only."""
    label = str(data.get("label") or "").strip()
    host = str(data.get("host") or "").strip()
    if host.startswith("[") and host.endswith("]"):
        # A bracketed IPv6 literal, as written in a URL. smtplib wants it
        # bare and cannot connect to "[::1]".
        host = host[1:-1].strip()
    user = str(data.get("user") or "").strip()
    from_addr = str(data.get("from_addr") or "").strip()
    display_name = str(data.get("display_name") or "").strip()

    if not host:
        raise AccountError("host is required")
    if not user:
        raise AccountError("user is required")
    if "." not in from_addr.rpartition("@")[2]:
        raise AccountError(
            f"from_addr must be an email address, got {from_addr!r}")
    try:
        # The same check send runs, so a saved account can always send. A
        # regex here once refused quoted addresses send accepts and passed
        # ones that crashed it.
        check_sender(from_addr, display_name)
    except MessageError as exc:
        raise AccountError(f"from_addr cannot be sent from: {exc}") from None

    port = data.get("port")
    if (not isinstance(port, int) or isinstance(port, bool)
            or not 1 <= port <= 65535):
        raise AccountError(
            f"port must be an integer from 1 to 65535, got {port!r}")

    security = security_of(data)
    if security not in SECURITY_MODES:
        raise AccountError(
            f"security must be one of {', '.join(SECURITY_MODES)}, "
            f"got {security!r}")
    if security == "none" and host.lower() not in LOOPBACK_HOSTS:
        raise AccountError(
            "an unencrypted connection sends the password in the clear, so "
            "it is only allowed to a server on this machine (localhost). "
            "Choose STARTTLS or SSL/TLS for this server.")

    return {
        "id": data.get("id") or uuid.uuid4().hex[:12],
        "label": label or host,
        "host": host,
        "port": port,
        "user": user,
        "from_addr": from_addr,
        "display_name": display_name,
        "security": security,
    }
