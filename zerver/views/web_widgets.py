from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_GET

from zerver.models import WebWidget


@require_GET
def serve_web_widget(request: HttpRequest, token: str) -> HttpResponse:
    try:
        web_widget = WebWidget.objects.get(token=token)
    except WebWidget.DoesNotExist:
        return HttpResponseNotFound()

    response = HttpResponse(web_widget.html, content_type="text/html")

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
