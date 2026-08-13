from typing import TYPE_CHECKING

import orjson

from zerver.lib.test_classes import ZulipTestCase
from zerver.models import Recipient, SubMessage, WebWidget

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse as TestHttpResponse


class WebWidgetTestCase(ZulipTestCase):
    def test_serve_web_widget(self) -> None:
        cordelia = self.example_user("cordelia")
        message_id = self.send_stream_message(sender=cordelia, stream_name="Verona")

        web_widget = WebWidget.objects.create(
            realm_id=cordelia.realm_id,
            message_id=message_id,
            sender_id=cordelia.id,
            html="<button>hi</button>",
        )

        result = self.client_get(f"/widgets/{web_widget.token}")
        self.assertEqual(result.status_code, 200)
        content = result.content.decode("utf-8")
        self.assertIn("<button>hi</button>", content)
        # Widgets are served in standards mode so content height is measurable.
        self.assertTrue(content.startswith("<!DOCTYPE html>"))
        self.assertEqual(result["X-Content-Type-Options"], "nosniff")
        self.assertEqual(result["Referrer-Policy"], "no-referrer")
        self.assertIn("frame-ancestors 'self'", result["Content-Security-Policy"])
        self.assertIn("default-src 'none'", result["Content-Security-Policy"])

    def test_serve_web_widget_missing(self) -> None:
        result = self.client_get("/widgets/nonexistenttoken")
        self.assertEqual(result.status_code, 404)

    def test_serve_web_widget_utf8(self) -> None:
        # Non-ASCII widget text must not be served as mojibake: the response
        # declares charset=utf-8 (required because nosniff disables browser
        # encoding sniffing), and the UTF-8 bytes must round-trip exactly.
        cordelia = self.example_user("cordelia")
        message_id = self.send_stream_message(sender=cordelia, stream_name="Verona")
        html = "<div>留哪些？</div>"

        web_widget = WebWidget.objects.create(
            realm_id=cordelia.realm_id,
            message_id=message_id,
            sender_id=cordelia.id,
            html=html,
        )

        result = self.client_get(f"/widgets/{web_widget.token}")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result["Content-Type"], "text/html; charset=utf-8")
        self.assertIn(html, result.content.decode("utf-8"))

    def test_serve_web_widget_injects_resize_script(self) -> None:
        # Every served widget must include the client-side height-reporting
        # script (the parent frame cannot read the sandboxed iframe's content
        # height, so the widget reports it via postMessage), while preserving
        # the author's HTML verbatim.
        cordelia = self.example_user("cordelia")
        message_id = self.send_stream_message(sender=cordelia, stream_name="Verona")
        html = "<div>hello</div>"

        web_widget = WebWidget.objects.create(
            realm_id=cordelia.realm_id,
            message_id=message_id,
            sender_id=cordelia.id,
            html=html,
        )

        result = self.client_get(f"/widgets/{web_widget.token}")
        self.assertEqual(result.status_code, 200)
        content = result.content.decode("utf-8")
        self.assertIn(html, content)
        self.assertIn("zulip_widget_resize", content)
        self.assertIn("parent.postMessage", content)

    def test_serve_web_widget_full_document(self) -> None:
        # If the author supplies a full document, we must not double-wrap it;
        # our sizing script is injected before the closing </body> instead.
        cordelia = self.example_user("cordelia")
        message_id = self.send_stream_message(sender=cordelia, stream_name="Verona")
        html = "<!DOCTYPE html><html><body><div>full</div></body></html>"

        web_widget = WebWidget.objects.create(
            realm_id=cordelia.realm_id,
            message_id=message_id,
            sender_id=cordelia.id,
            html=html,
        )

        result = self.client_get(f"/widgets/{web_widget.token}")
        self.assertEqual(result.status_code, 200)
        content = result.content.decode("utf-8")
        # The script must be injected inside <body>, before </body>.
        self.assertLess(content.index("zulip_widget_resize"), content.index("</body>"))
        self.assertLess(content.index("</body>"), content.index("</html>"))

    def test_html_widget_interaction(self) -> None:
        cordelia = self.example_user("cordelia")
        hamlet = self.example_user("hamlet")
        stream_name = "Verona"
        message_id = self.send_stream_message(sender=cordelia, stream_name=stream_name)

        # Simulate the widget declaration submessage that the message send
        # path creates, so that get_widget_type resolves to "html_widget".
        SubMessage.objects.create(
            sender=cordelia,
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(
                {"widget_type": "html_widget", "extra_data": {"url": "/widgets/xyz"}}
            ).decode(),
        )

        self.login_user(hamlet)

        def post_interaction(data: object) -> "TestHttpResponse":
            payload = dict(
                message_id=message_id,
                msg_type="widget",
                content=orjson.dumps(data).decode(),
            )
            return self.client_post("/json/submessage", payload)

        result = post_interaction({"type": "interact", "payload": {"answer": "yes"}})
        self.assert_json_success(result)

        result = post_interaction({"type": "interact", "payload": "a string"})
        self.assert_json_success(result)

        result = post_interaction({"payload": {"answer": "yes"}})
        self.assert_json_error(result, "type key is missing from html_widget interaction data")

        result = post_interaction({"type": 5, "payload": {}})
        self.assert_json_error(
            result, 'html_widget interaction data["type"] is not a string'
        )

    def test_html_widget_interaction_notifies_bot(self) -> None:
        cordelia = self.example_user("cordelia")
        hamlet = self.example_user("hamlet")
        bot = self.create_test_bot("widgetbot", cordelia)

        # The bot sends a message carrying the html_widget declaration.
        message_id = self.send_stream_message(sender=bot, stream_name="Verona")
        SubMessage.objects.create(
            sender=bot,
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(
                {"widget_type": "html_widget", "extra_data": {"url": "/widgets/xyz"}}
            ).decode(),
        )

        self.login_user(hamlet)

        interaction = {"type": "interact", "payload": {"answer": "yes"}}
        payload = dict(
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(interaction).decode(),
        )
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client_post("/json/submessage", payload)
        self.assert_json_success(result)

        # The interaction is delivered back to the widget's own thread
        # (Verona), mentioning the bot so it is triggered.
        message = self.get_last_message()
        self.assertEqual(message.sender_id, hamlet.id)
        self.assertEqual(message.recipient.type, Recipient.STREAM)
        self.assertEqual(message.subject, "test")
        self.assertIn(f"@**{bot.full_name}**", message.content)
        self.assertIn(orjson.dumps(interaction).decode(), message.content)

    def test_html_widget_interaction_none_mode(self) -> None:
        cordelia = self.example_user("cordelia")
        hamlet = self.example_user("hamlet")
        bot = self.create_test_bot("widgetbot", cordelia)

        message_id = self.send_stream_message(sender=bot, stream_name="Verona")
        SubMessage.objects.create(
            sender=bot,
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(
                {
                    "widget_type": "html_widget",
                    "extra_data": {"url": "/widgets/xyz", "reply_mode": "none"},
                }
            ).decode(),
        )

        self.login_user(hamlet)

        interaction = {"type": "interact", "payload": {"answer": "yes"}}
        payload = dict(
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(interaction).decode(),
        )
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client_post("/json/submessage", payload)
        self.assert_json_success(result)

        # reply_mode="none" must not post any message for the interaction.
        self.assertEqual(self.get_last_message().id, message_id)

    def test_html_widget_interaction_dm_mode(self) -> None:
        cordelia = self.example_user("cordelia")
        hamlet = self.example_user("hamlet")
        bot = self.create_test_bot("widgetbot", cordelia)

        message_id = self.send_stream_message(sender=bot, stream_name="Verona")
        SubMessage.objects.create(
            sender=bot,
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(
                {
                    "widget_type": "html_widget",
                    "extra_data": {"url": "/widgets/xyz", "reply_mode": "dm"},
                }
            ).decode(),
        )

        self.login_user(hamlet)

        interaction = {"type": "interact", "payload": {"answer": "yes"}}
        payload = dict(
            message_id=message_id,
            msg_type="widget",
            content=orjson.dumps(interaction).decode(),
        )
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client_post("/json/submessage", payload)
        self.assert_json_success(result)

        # reply_mode="dm" delivers the interaction as a DM to the bot.
        message = self.get_last_message()
        self.assertEqual(message.sender_id, hamlet.id)
        self.assertEqual(message.recipient.type, Recipient.PERSONAL)
        self.assertEqual(message.recipient.type_id, bot.id)
        self.assertEqual(message.content, orjson.dumps(interaction).decode())
