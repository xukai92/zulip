# html_widget widget type

Added: 2026-08-13
Branch: `11.6-dev` (base feature commit `bcf1fb138e`, backported from `html-widget` on `main`).

## What

Lets a bot attach server-hosted interactive HTML to a message. The HTML is
rendered by clients inside a sandboxed iframe, and user feedback (buttons,
forms, toggles, etc.) flows back to the bot through the existing widget
(submessage) transport.

## Data flow

1. Bot sends a message with
   `widget_content={"widget_type":"html_widget","extra_data":{"html":"<...>"}}`.
2. Server stores the HTML in a new `WebWidget` row (token-based URL
   `/widgets/<token>`) and attaches a widget `SubMessage` carrying only
   `{"url":"/widgets/<token>"}` (the raw HTML is never broadcast to clients).
3. Client renders the URL in a sandboxed iframe
   (`sandbox="allow-scripts allow-forms allow-modals"` — no `allow-same-origin`;
   the served page also sets `Content-Security-Policy: default-src 'none'; ...;
   frame-ancestors 'self'` and `nosniff`).
4. The widget posts feedback with `parent.postMessage(payload, "*")`; the client
   forwards it to `/json/submessage`, which broadcasts it to all participants and
   delivers it to the owning bot as a direct message.

## Files

Backend:
- `zerver/models/web_widgets.py` — `WebWidget` model.
- `zerver/migrations/0754_web_widget.py` — schema migration (renumbered from
  `0807` on `main`).
- `zerver/views/web_widgets.py` — `GET /widgets/<token>` serve endpoint + security headers.
- `zerver/lib/web_widgets.py` — `validate_html_widget_interaction`.
- `zerver/views/submessage.py` — interaction validation + bot notification.
- `zerver/actions/submessage.py` — `notify_widget_bot` (DM to owning bot).
- `zerver/lib/validator.py` — `check_widget_content` html_widget branch.
- `zerver/lib/widget.py` — `do_widget_post_save_actions` creates the WebWidget.
- `zproject/urls.py` — `widgets/<str:token>` route.

Frontend:
- `web/src/html_widget.ts` — iframe renderer + postMessage bridge.
- `web/src/widgets.js`, `web/src/widgetize.ts`, `web/src/submessage.ts` — wiring.
- `web/styles/widgets.css` — `.web-widget-iframe` sizing.

## API

```
POST /api/v1/messages
  widget_content = {"widget_type":"html_widget","extra_data":{"html":"<...>"}}
```

- `html` is a string, max 1,000,000 chars.
- `content` is the normal visible message text.

## Sizing (`20e7f5ab76`)

The serve endpoint injects a small script that reports the widget's content
height to the parent via `postMessage({type:"zulip_widget_resize",height})`; the
client sizes the iframe to fit the content, clamped between
`--web-widget-min-height` (default `100px`) and `--web-widget-max-height`
(default `70vh`). A drag handle lets the reader resize the height (per-view),
and an expand button (shown only when content exceeds the cap) reveals the full
widget inline, up to `--web-widget-maximize-height` (default `90vh`).

- Resize messages are handled entirely client-side and never reach the
  submessage transport — no new bot traffic.
- Widgets that never report a size keep the legacy fixed `240px` height.
- Sandbox and CSP are unchanged.
- **Standards-mode fix (`8580af413e`)**: widgets are served inside a minimal
  `<!DOCTYPE html>` document (author full documents are detected and the sizing
  script is injected before `</body>`). Without a doctype, widgets rendered in
  quirks mode where the body stretches to the iframe height, so content height
  could not be measured and the widget could never shrink.

## Feedback protocol (what the AI agent must generate)

- widget -> Zulip: `parent.postMessage(<any JSON>, "*")`
- Zulip -> widget: `window.addEventListener("message", e => ...)`, receives
  `{"type":"interact","payload":...}` (your own and other users' interactions).
- Bot receives each interaction as a DM containing
  `{"type":"interact","payload":...}` (only when the widget message sender is a bot).

## Tests

```
tools/test-backend zerver.tests.test_web_widgets zerver.tests.test_widgets
tools/test-js-with-node web/tests/html_widget.test.cjs
tools/run-tsc
```

## Notes / follow-ups

- **Charset fix (`f703018c10`)**: the serve endpoint must declare
  `Content-Type: text/html; charset=utf-8`. Since the response sets
  `X-Content-Type-Options: nosniff`, the browser will not sniff the encoding,
  and without an explicit charset any non-ASCII widget text renders as
  mojibake. Regression test: `test_serve_web_widget_utf8`.
- Feedback is delivered as a DM to the bot; a dedicated `widget_event` bot
  trigger would be a cleaner long-term alternative.
- CSP is conservative (`default-src 'none'`, images only); revisit if richer
  widgets need network access (fonts, fetches).
