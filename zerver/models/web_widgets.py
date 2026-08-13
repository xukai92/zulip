import secrets

from django.db import models
from django.db.models import CASCADE
from typing_extensions import override

from zerver.models.messages import Message
from zerver.models.realms import Realm
from zerver.models.users import UserProfile

# The token is used in the widget URL (e.g. /widgets/<token>), which clients
# render inside a sandboxed iframe. Interactive feedback flows back through
# the existing submessage transport (see zerver/views/submessage.py), so the
# widget itself does not need to authenticate requests.


def generate_web_widget_token() -> str:
    return secrets.token_urlsafe(24)


class WebWidget(models.Model):
    """A server-hosted HTML widget attached to a Zulip message.

    Widgets are created when a bot sends a message with
    ``widget_content={"widget_type": "html_widget", ...}``. The HTML is
    rendered by clients inside a sandboxed iframe pointing at
    ``/widgets/<token>``.
    """

    token = models.CharField(max_length=32, unique=True, default=generate_web_widget_token)

    # Denormalized for efficient filtering and multi-realm sharding.
    realm = models.ForeignKey(Realm, on_delete=CASCADE)

    # Each widget belongs to exactly one message.
    message = models.OneToOneField(Message, on_delete=CASCADE, related_name="web_widget")

    # The author of the widget message (typically a bot), used to route
    # feedback back to the bot that owns the widget.
    sender = models.ForeignKey(UserProfile, on_delete=CASCADE)

    # The untrusted HTML content, rendered inside a sandboxed iframe.
    html = models.TextField()

    created = models.DateTimeField(auto_now_add=True)

    @override
    def __str__(self) -> str:
        return f"<WebWidget: {self.token}>"
