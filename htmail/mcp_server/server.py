"""htmail as an MCP server, over stdio.

Run it as `htmail-mcp`. It uses the same presets, accounts and keychain as
the web app, and the same validation: nothing here builds HTML or headers
its own way.

Sending keeps the app's promise that nothing goes out unseen. send_email
asks the user through the client's own confirmation form (MCP elicitation)
and sends only on an explicit yes. A client that cannot show that form
cannot send; the tool says so and points at the app. Accounts and passwords
are not managed here at all, so no password ever passes through a model.
"""
import functools
from typing import Annotated

from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.resolve import Elicit, Resolve
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from htmail import config, store
from htmail import search as preset_search
from htmail import tags as preset_tags
from htmail.mail import accounts, draft_ids, sender
from htmail.mail.message import message_details as _message_details
from htmail.mcp_server import drafts, replay
from htmail.mcp_server.elements import catalogue
from htmail.render.document import DocumentError
from htmail.render.text import render_text

TRANSPORT = None  # tests substitute a fake; None means real SMTP

_SPENT = replay.SpentRounds()

NO_FORMS = (
    "This MCP client cannot show a confirmation form, and htmail sends "
    "nothing the user has not confirmed. Open the htmail app (run `htmail`) "
    "to send this message; save it with save_preset first to carry it over.")

INSTRUCTIONS = """\
htmail composes HTML email from presets and sends it from the user's own \
SMTP accounts.

Typical flow: list_presets, then get_preset to start from one (or build a \
document from list_elements). Edit the document, check it with \
preview_email, then send_email. The user is asked to confirm every send in \
a form that shows the recipients, account, links, images and text. Only \
the user may answer it; respect a decline, and never send again after an \
error that says the message may already have been delivered without \
asking the user first.

Accounts and passwords are set up in the htmail app, never here. Images \
must be https: URLs; attachments are not supported through this server."""

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                       open_world_hint=False)

PRESETS_HELP = """\
The presets installed: built in, downloaded, and the user's own. Load one \
with get_preset. With no arguments this returns all of them.

search: words that must all be in the name, description or tags. Capitals \
and accents make no difference.
tags: any of these tags of one kind, and at least one of each kind. For \
example ["invitation", "red", "orange"] finds invitations that are red or \
orange. The user's own tags work too.
favorites_only: only the presets the user has starred.

""" + "\n".join(f"{facet['label']}: "
                + ", ".join(tag["tag"] for tag in facet["tags"])
                for facet in preset_tags.vocabulary())

DOCUMENT_HELP = ("An htmail document: {version: 1, subject, theme, header, "
                 "body, footer}. See list_elements for every field.")


class Confirm(BaseModel):
    send: bool = Field(default=False,
                       description="Tick to send this email now")


def _domain_errors(fn):
    """Turn htmail's own errors into tool errors that name the bad field.

    A DocumentError carries the path of the offending field separately
    from its message; without it a model cannot tell which block to fix.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DocumentError as exc:
            where = f"{exc.path}: " if exc.path else ""
            raise ToolError(f"{where}{exc}") from exc
        except (ValueError, sender.SendError) as exc:
            raise ToolError(str(exc)) from exc
    return wrapper


def _options(to, cc, bcc, reply_to, in_reply_to, references,
             message_id) -> dict:
    return {"to": to, "cc": cc, "bcc": bcc, "reply_to": reply_to,
            "in_reply_to": in_reply_to, "references": references or [],
            "message_id": message_id or None}


def _question(account: dict, password: str | None, document: dict,
              options: dict) -> str:
    msg = drafts.build(account, document, options)
    return drafts.confirmation(account, msg,
                               preview_path=drafts.write_preview(document),
                               password=password)


@_domain_errors
def _draft(account_id: str, document: dict, to: str, ctx: Context,
           cc: str = "", bcc: str = "", reply_to: str = "",
           in_reply_to: str = "",
           references: list[str] | None = None,
           message_id: str = "") -> str:
    """The question to put to the user, or a refusal before asking.

    Everything that can be checked without the user is checked first, so
    nobody is asked to confirm a message that would only fail afterwards.
    """
    capabilities = ctx.client_capabilities
    if capabilities is None or capabilities.elicitation is None:
        raise ToolError(NO_FORMS)
    account, password = accounts.get_credentials(account_id)
    if not password:
        raise ToolError(
            "No password is stored for this account. Add one in the htmail "
            "app's account settings before sending.")
    return _question(account, password, document, _options(
        to, cc, bcc, reply_to, in_reply_to, references, message_id))


def _ask(question: Annotated[str, Resolve(_draft)]):
    return Elicit(question, Confirm)


_ALREADY = {
    replay.SENDING: ("This confirmation is already sending this email, so it "
                     "was not sent a second time."),
    replay.SENT: ("This confirmation already sent this email {ago} seconds "
                  "ago, so it was not sent again. One confirmation sends one "
                  "email; call send_email again to ask the user anew."),
    replay.MAYBE_DELIVERED: (
        "This confirmation was used {ago} seconds ago, and that send may "
        "already have been delivered, so it was not sent again. Ask the user "
        "before sending it again."),
}


def _claim_round(ctx: Context) -> str | None:
    """Claim the resumed round for one delivery; None on older protocols.

    On those the question is a live request to the client inside this
    call, so there is no answer to replay.
    """
    if ctx.request_state is None:
        return None
    key = replay.round_key()
    if key is None:
        # The state reached the tool without passing keep_sealed_state.
        raise ToolError("This confirmation cannot be checked against "
                        "replay, so nothing was sent.")
    held = _SPENT.claim(key)
    if held is not None:
        status, ago = held
        raise ToolError(_ALREADY[status].format(ago=round(ago)))
    return key


def _refusal(answer) -> str | None:
    if isinstance(answer, AcceptedElicitation):
        return None if answer.data.send else (
            "The user did not tick the box to send.")
    if answer.action == "decline":
        return "The user declined to send this email."
    return "The user dismissed the confirmation without answering."


def create_server() -> MCPServer:
    server = MCPServer("htmail", version=config.VERSION,
                       instructions=INSTRUCTIONS)
    replay.install(server)

    @server.tool(annotations=READ, description=PRESETS_HELP)
    @_domain_errors
    def list_presets(search: str = "", tags: list[str] | None = None,
                     favorites_only: bool = False) -> dict:
        return {"presets": preset_search.select(
            store.list_presets(), search=search, tags=tags or [],
            favorites_only=favorites_only)}

    @server.tool(annotations=READ)
    @_domain_errors
    def get_preset(preset_id: str) -> dict:
        """A preset as an editable document. preset_id looks like
        builtin:newsletter or user:my-note, as list_presets gives it."""
        return {"document": store.load_preset(preset_id)}

    @server.tool(annotations=READ)
    def list_elements() -> dict:
        """Every element a document may contain, with its fields, defaults
        and accepted values, plus the theme and an example document."""
        return catalogue()

    @server.tool(annotations=READ)
    def list_accounts() -> dict:
        """The sending accounts set up in the htmail app. Passwords are
        never included; accounts are added and edited in the app."""
        # No keychain migration from here: the tool is marked read-only.
        return {"accounts": accounts.list_accounts(migrate=False)}

    # It writes the preview file, a cache named by its content: a write,
    # but the same document always writes the same bytes to the same path.
    @server.tool(annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False,
        idempotent_hint=True, open_world_hint=False))
    @_domain_errors
    def preview_email(
            document: Annotated[dict, Field(description=DOCUMENT_HELP)],
            include_html: bool = False) -> dict:
        """Validate a document and render it. Returns the plain-text
        version and the path of an HTML file the user can open in a
        browser. include_html adds the HTML itself, which is long."""
        doc = drafts.validate(document)
        path = drafts.write_preview(doc)
        out = {"subject": doc["subject"], "text": render_text(doc),
               "html_path": str(path), "html_url": path.as_uri()}
        if include_html:
            out["html"] = path.read_text(encoding="utf-8")
        return out

    # Not read-only: it records the Message-ID it returns, so a send may
    # reuse it (see draft_ids).
    @server.tool(annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False,
        idempotent_hint=False, open_world_hint=False))
    @_domain_errors
    def message_details(
            account_id: str,
            document: Annotated[dict, Field(description=DOCUMENT_HELP)],
            to: str, cc: str = "", bcc: str = "", reply_to: str = "",
            in_reply_to: str = "",
            references: list[str] | None = None,
            message_id: str = "") -> dict:
        """The message exactly as it would go over the wire from this
        account: every header, the MIME structure, the recipients and the
        size. Pass the message_id it returns to send_email to send it under
        that same Message-ID; otherwise send_email mints a new one."""
        account = accounts.get_account(account_id)
        msg = drafts.build(account, document, _options(
            to, cc, bcc, reply_to, in_reply_to, references, message_id))
        details = _message_details(msg)
        # Handed to the caller to send under, so it is recorded as this
        # account's. The builds behind a confirmation question are not.
        draft_ids.remember(details["message_id"], account)
        return details

    # Destructive because replace=true overwrites the user's own preset.
    @server.tool(annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=True,
        idempotent_hint=True, open_world_hint=False))
    @_domain_errors
    def save_preset(
            name: str,
            document: Annotated[dict, Field(description=DOCUMENT_HELP)],
            replace: bool = False) -> dict:
        """Save a document as one of the user's own presets, so it shows
        up in the htmail app. An existing preset of the same name is kept
        unless replace is true."""
        doc = drafts.validate(document)
        return {"preset": store.save_preset(name, doc, replace=replace)}

    @server.tool(annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=True,
        idempotent_hint=False, open_world_hint=True))
    @_domain_errors
    def send_email(
            account_id: str,
            document: Annotated[dict, Field(description=DOCUMENT_HELP)],
            to: str,
            question: Annotated[str, Resolve(_draft)],
            confirmation: Annotated[ElicitationResult[Confirm], Resolve(_ask)],
            ctx: Context,
            cc: str = "", bcc: str = "", reply_to: str = "",
            in_reply_to: str = "",
            references: list[str] | None = None,
            message_id: str = "") -> dict:
        """Send a document as an email from one of the user's accounts.
        The user first sees a confirmation form with the recipients,
        subject, account, every link and image address, and the text.
        Nothing is sent unless they confirm; do not answer the form for
        them. To reply into a thread, give the parent's Message-ID as
        in_reply_to. The result lists any recipients the server refused.
        After an error that says the message may already have been
        delivered, ask the user before sending again, and reuse the
        message_id it names."""
        refused = _refusal(confirmation)
        if refused:
            return {"sent": False, "reason": refused}
        # Read again, with the password, after the user answered. An account
        # edited in the app while the form was open would otherwise send
        # from a sender or server other than the one the user approved.
        account, password = accounts.get_credentials(account_id)
        options = _options(to, cc, bcc, reply_to, in_reply_to, references,
                           message_id)
        if _question(account, password, document, options) != question:
            raise ToolError(
                "The account or message changed since you were asked, so "
                "nothing was sent. Call send_email again to confirm it as it "
                "is now.")
        msg = drafts.build(account, document, options)
        message_id = str(msg["Message-ID"])
        # Before delivery: if it may have arrived, the error names this id
        # for a resend, and the resend must find it recorded.
        draft_ids.remember(message_id, account)
        key = _claim_round(ctx)
        outcome = replay.MAYBE_DELIVERED   # unless shown otherwise below
        try:
            size, refused = sender.deliver(msg, account, password,
                                           transport=TRANSPORT)
            outcome = replay.SENT
        except sender.SendError as exc:
            if not exc.maybe_delivered:
                outcome = None   # nothing went out; the yes still stands
                raise
            # A resend under the same id lets a recipient's mail system
            # recognise the copy instead of showing it twice.
            raise ToolError(
                f"{exc} If it is sent again, pass message_id {message_id} "
                "so both copies share one Message-ID.") from exc
        finally:
            if key is not None:
                _SPENT.settle(key, outcome)
        # The server turned the refused recipients away; everyone else has
        # the message, so a resend would duplicate it for them.
        return {"sent": True, "to": str(msg["To"]), "size": size,
                "message_id": message_id, "refused": refused}

    return server


def main():
    create_server().run()


if __name__ == "__main__":
    main()
