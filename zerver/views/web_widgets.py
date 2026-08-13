from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_GET

from zerver.models import WebWidget

# Injected into every served widget document. The parent frame cannot read the
# iframe's content height (the sandboxed iframe runs in an opaque origin), so
# the widget reports it here; the client sizes the iframe locally. These
# messages are handled entirely client-side and are never forwarded to the
# submessage transport (so they generate no bot traffic).
WIDGET_RESIZE_SCRIPT = """\
<script>
(function () {
    "use strict";
    var message_type = "zulip_widget_resize";
    var last_height = -1;
    var scheduled = false;

    function current_height() {
        var document_height = document.documentElement ? document.documentElement.scrollHeight : 0;
        var body_height = document.body ? document.body.scrollHeight : 0;
        return Math.max(document_height, body_height);
    }

    function report() {
        scheduled = false;
        var height = current_height();
        if (height === last_height) {
            return;
        }
        last_height = height;
        parent.postMessage({type: message_type, height: height}, "*");
    }

    function schedule() {
        if (scheduled) {
            return;
        }
        scheduled = true;
        if (typeof requestAnimationFrame === "function") {
            requestAnimationFrame(report);
        } else {
            report();
        }
    }

    function start() {
        if (document.body) {
            var observer = new MutationObserver(schedule);
            observer.observe(document.body, {
                childList: true,
                subtree: true,
                attributes: true,
                characterData: true,
            });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
    window.addEventListener("load", schedule);
    window.setInterval(schedule, 1000);
})();
</script>
"""


def build_widget_document(html: str) -> str:
    """Serve the author's HTML inside a minimal standards-mode document.

    Widgets must render in standards mode: without a doctype they fall back to
    quirks mode, where the body stretches to the iframe height, so the content
    height cannot be measured (and can never shrink), breaking the auto-sizing
    contract. If the author already supplied a full document, we instead inject
    our sizing script just before its closing </body>.
    """
    lowered = html.lower()
    if "<html" in lowered:
        if "</body>" in lowered:
            return html.replace("</body>", WIDGET_RESIZE_SCRIPT + "</body>", 1)
        return html + WIDGET_RESIZE_SCRIPT
    return (
        "<!DOCTYPE html>\n"
        "<html>\n"
        "<head>\n"
        '<meta charset="utf-8">\n'
        "</head>\n"
        "<body>\n"
        + html
        + "\n"
        + WIDGET_RESIZE_SCRIPT
        + "\n</body>\n</html>\n"
    )


@require_GET
def serve_web_widget(request: HttpRequest, token: str) -> HttpResponse:
    try:
        web_widget = WebWidget.objects.get(token=token)
    except WebWidget.DoesNotExist:
        return HttpResponseNotFound()

    # The widget HTML is untrusted, AI-generated content with no wrapper
    # document of our own, so we must declare its encoding explicitly: with
    # `X-Content-Type-Options: nosniff` set below, the browser will not sniff
    # the encoding, and without a declared charset UTF-8 text (e.g. any
    # non-ASCII text) would be decoded with the default encoding and render as
    # mojibake.
    response = HttpResponse(
        build_widget_document(web_widget.html), content_type="text/html; charset=utf-8"
    )

    # The widget is untrusted, AI-generated HTML rendered by clients inside an
    # iframe with `sandbox="allow-scripts allow-forms allow-modals"` (notably
    # without `allow-same-origin`), so it runs in an opaque origin and cannot
    # read the user's Zulip session. These headers further constrain it:
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "private, no-store"
    # Only the Zulip web app (same origin) may frame the widget, and the
    # document may not make network requests beyond inline scripts/styles and
    # data:/https: images.
    response["Content-Security-Policy"] = (
        "default-src 'none'; "
        "script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline'; "
        "img-src data: https:; "
        "frame-ancestors 'self'"
    )

    return response
