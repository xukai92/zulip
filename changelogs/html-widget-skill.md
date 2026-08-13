---
name: zulip-html-widget
description: Attach an interactive HTML widget to a Zulip message so a human can click/choose/fill instead of typing a reply, and get their answer back as structured JSON. Use when asking for a decision, approval, multi-select, checklist, or any input you would otherwise ask for in prose. Covers sending, the sandbox limits, the feedback protocol, and the sizing rule.
---

# Zulip html_widget

Verified against `11.6-dev`, 2026-08-13. Implementation notes: [`html-widget.md`](html-widget.md).

## When to use one

Use a widget when you would otherwise write *"reply with A, B or C"*:

- a decision or approval gate
- a multi-select or checklist ("which of these should I chase?")
- a form with several fields, or a total that updates as they choose
- anything where you want the answer as **data**, not prose you must parse

Do **not** use one for information you are simply reporting — a widget that
cannot be interacted with is worse than plain text (it costs a fetch, renders
in a box, and can't be quoted).

## 1. Send it

`widget_content` is a separate field from `content`. `content` is the ordinary
message text shown above the widget.

```bash
curl -sS -u "$BOT_EMAIL:$BOT_API_KEY" "$SITE/api/v1/messages" \
  --data-urlencode type=private \
  --data-urlencode 'to=["someone@example.com"]' \
  --data-urlencode 'content=Approve the deploy?' \
  --data-urlencode 'widget_content={"widget_type":"html_widget","extra_data":{"html":"<b>hi</b>"}}'
```

Python (`type=stream` + `to=<stream>` + `topic=` for a stream message):

```python
import base64, json, urllib.parse, urllib.request

def send_widget(site, email, api_key, to, content, html):
    body = urllib.parse.urlencode({
        "type": "private",
        "to": json.dumps([to]),
        "content": content,
        "widget_content": json.dumps({
            "widget_type": "html_widget",
            "extra_data": {"html": html},
        }),
    }).encode()
    auth = base64.b64encode(f"{email}:{api_key}".encode()).decode()
    req = urllib.request.Request(f"{site}/api/v1/messages", data=body, headers={
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/x-www-form-urlencoded",
        # Set a real User-Agent. Deployments behind a WAF (e.g. Cloudflare) block
        # default client agents like `Python-urllib/3.x` with a bare 403 and no
        # Zulip error body — which looks like an auth or payload problem.
        "User-Agent": "my-bot/1.0",
    })
    return json.load(urllib.request.urlopen(req, timeout=30))
```

**On success** you get `{"result": "success", "id": <message_id>}`. That means the
*message* posted — to confirm the *widget* attached, fetch it back:

```
GET /api/v1/messages/<id>   → message.submessages[0].msg_type == "widget"
```

Note the server **rewrites** `extra_data`: you send `{"html": "..."}` and it comes
back `{"url": "/widgets/<token>"}`. Your HTML is stored server-side and served from
that URL, never broadcast to clients. This is expected — it is not your HTML being
dropped.

- `html` max 1,000,000 chars (the raw HTML string, before JSON encoding).
- Send a **bare fragment**; the server wraps it in a proper document and declares
  UTF-8. Do not add your own `<!DOCTYPE>` or `<meta charset>`.
- Only interactions on messages **the bot itself sent** come back to that bot.

## 2. Template — copy this and change the middle

Handles theming, sizing and feedback correctly. Replace the marked block.

```html
<style>
  :root{--bg:#fff;--fg:#1c1e21;--mut:#6b7280;--line:#e5e7eb;--acc:#1a6ed8;--chip:#f6f7f9;--sel:#e8f0fd}
  @media (prefers-color-scheme:dark){:root{--bg:#1e1f22;--fg:#e8e8e8;--mut:#9aa0a6;--line:#34363a;--acc:#5aa2f0;--chip:#26282c;--sel:#1d2b3f}}
  *{box-sizing:border-box}
  body{margin:0;padding:12px;background:var(--bg);color:var(--fg);
       font:13px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
  h2{margin:0 0 8px;font-size:14.5px}
  .opt{display:flex;gap:9px;align-items:flex-start;padding:8px 10px;border:1px solid var(--line);
       border-radius:8px;margin-bottom:5px;background:var(--chip);cursor:pointer}
  .opt.sel{border-color:var(--acc);background:var(--sel)}
  .send{margin-top:10px;width:100%;padding:9px;border:0;border-radius:8px;
        background:var(--acc);color:#fff;font-size:13px;font-weight:600;cursor:pointer}
  .send:disabled{opacity:.45;cursor:default}
</style>

<!-- ── your content (may call submit(payload), defined in the boilerplate below) -->
<h2>Approve the deploy?</h2>
<div class="opt" data-v="ship">Ship it</div>
<div class="opt" data-v="hold">Hold</div>
<button class="send" id="send" disabled>Send</button>
<script>
  var choice = null;
  document.querySelectorAll(".opt").forEach(function (el) {
    el.onclick = function () {
      choice = el.dataset.v;
      document.querySelectorAll(".opt").forEach(function (x) { x.classList.toggle("sel", x === el); });
      document.getElementById("send").disabled = false;
    };
  });
  document.getElementById("send").onclick = function () {
    submit({kind: "deploy-approval", choice: choice});   // ← your payload
  };
</script>
<!-- ── end your content ─────────────────────────────── -->

<script>
  // Boilerplate: submit + shrink-to-fit. Keep as-is.
  function submit(payload) {
    parent.postMessage(payload, "*");
    var b = document.getElementById("send");
    if (b) { b.disabled = true; b.textContent = "Sent"; }
  }
  function reportHeight() {
    parent.postMessage({type: "zulip_widget_resize",
      height: Math.ceil(document.body.getBoundingClientRect().height)}, "*");
  }
  new ResizeObserver(reportHeight).observe(document.body);
  window.addEventListener("load", reportHeight);
  reportHeight();
</script>
```

### Text input

`allow-forms` is granted, so `<input>` and `<textarea>` work normally — including
keyboard entry, focus and paste. Two things the base template does not cover:

- **Style them explicitly.** Inputs do not inherit your palette, so in dark mode an
  unstyled field renders as a white box. Set `background`, `color`, `border` and
  `font` from your tokens.
- A user-resizable `<textarea>` is fine: dragging it changes the body height, the
  `ResizeObserver` fires, and the iframe follows.

```html
<style>
  label{display:block;margin:10px 0 4px;color:var(--mut);font-size:12px}
  textarea{width:100%;min-height:52px;resize:vertical;padding:7px 8px;
           border:1px solid var(--line);border-radius:8px;
           background:var(--chip);color:var(--fg);
           font:13px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
  textarea:focus{outline:none;border-color:var(--acc)}
</style>

<label for="note">Note (optional)</label>
<textarea id="note" placeholder="anything to add?"></textarea>
<script>
  // include the field in the single structured payload
  submit({kind: "deploy-approval", choice: choice,
          note: document.getElementById("note").value.trim()});
</script>
```

Prefer one submit button carrying every field over a message per interaction —
each `postMessage` is a separate feedback message to the bot.

## 3. Getting the answer back

By default, each interaction is posted as a message in the **same channel+topic
as the widget**, mentioning the bot (the mention is what triggers your
webhook/embedded handler), so you can reply in-thread:

```json
@**<your bot name>** {"type": "interact", "payload": {"kind": "deploy-approval", "choice": "ship"}}
```

Delivery is configurable per widget via `extra_data.reply_mode`:

- `"thread"` (default) — reply in the widget's channel+topic.
- `"dm"` — a direct message to the bot.
- `"none"` — no message; poll the submessage API to catch up.

**Who clicked:** the message is sent **from the interacting user**, so the
answerer's identity is the sender, not part of the payload. In a stream widget
several people can each submit; you get one message per interaction, and only
the sender distinguishes them. It arrives through the ordinary bot-message path
— whatever already delivers messages to your bot delivers these.

Rules:

- **Always include a `kind` field.** The message carries no message id, so `kind`
  is the only way to tell which widget answered.
- **Deduplicate.** A widget is re-created on re-render, so a reader can reload and
  submit the same widget twice. The bot must tolerate repeats — the widget's
  disabled-after-send state does not survive a re-render.
- Arbitrary nested JSON survives intact — arrays, numbers, objects, non-ASCII.
  Send one structured result rather than a click-per-field.
- To react to other users' interactions inside the widget:
  `window.addEventListener("message", e => { if (e.data?.type === "interact") {...} })`.
  There is no history — interactions before this render are not replayed.
- Treat a widget as **stateless**: no storage, re-created on re-render. The bot
  holds the authoritative record.

## 4. Hard constraints

Sandbox is `allow-scripts allow-forms allow-modals` (no `allow-same-origin`);
CSP is `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: https:`.

| | |
|---|---|
| Inline `<style>` / `<script>` | ✅ |
| External stylesheet, font, script | ❌ |
| `fetch` / XHR / WebSocket | ❌ |
| Images | `data:` or `https:` only |
| Read parent page or Zulip's theme | ❌ — use `prefers-color-scheme` |
| Cookies / `localStorage` | treat as unavailable |

## 5. Sizing rule

The client fits the iframe to the reported height, clamped between `100px` and
`70vh`. Past the cap it shows an **expand** button (to `90vh`); a **drag handle**
lets the reader resize. Resize messages never reach the bot. Widgets that report
nothing sit at a legacy `240px`.

**Rule: measure `document.body.getBoundingClientRect().height`. Never
`document.documentElement.scrollHeight`.**

`documentElement.scrollHeight` is defined as *max(content, viewport)*, and inside
an iframe the viewport is the iframe's own height — so it can never report
smaller than the frame already is, and the widget can never shrink. This is DOM
behaviour, not a Zulip quirk, and it applies in standards mode too.

> The server-injected reporter currently uses
> `Math.max(documentElement.scrollHeight, body.scrollHeight)` and therefore cannot
> shrink a widget below `240px`. Until that is fixed, include the `reportHeight()`
> boilerplate from the template in any widget shorter than 240px.

Keep what matters in the first `70vh` — content past the cap is behind an expand
button.

**Unverified:** how widgets render in clients that do not implement `html_widget`
(mobile apps, terminal clients). `content` is presumably the fallback, so put
enough in it that the message still makes sense without the widget — and never
put information *only* in the widget.

## 6. Debugging

You cannot see the rendering and the widget cannot phone home. Make it
**instrument itself** and ask for a screenshot:

```html
<div id="dbg" style="font:11px monospace"></div>
<script>
  setInterval(function () {
    document.getElementById("dbg").textContent =
      "compatMode=" + document.compatMode +
      " body=" + Math.ceil(document.body.getBoundingClientRect().height) +
      " scrollH=" + document.documentElement.scrollHeight +
      " innerH=" + window.innerHeight;
  }, 300);
</script>
```

Read it:

| Reading | Means |
|---|---|
| `compatMode=BackCompat` | quirks mode — server is not wrapping the document |
| `body == innerH == reported` | **circular measurement** — reporting the frame's own height; can never shrink |
| `body` ≪ `innerH` | content fits; the extra space is the 240px floor |

## Checklist before sending

- [ ] Payload has a `kind`
- [ ] Height reported from `document.body`, not `documentElement`
- [ ] Both colour schemes defined (`prefers-color-scheme`)
- [ ] No external resources; images inline as `data:`
- [ ] Submit button disables itself after sending
- [ ] Important content in the first `70vh`
- [ ] There is genuinely something to interact with
