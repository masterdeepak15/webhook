# Proxy Capture & Response Monitoring — Design

Date: 2026-12-14 · Repo: Webhook-Debugger (`webhook_debugger.py`, single-file Flask app)

## Intent and why
Today the tool only records requests sent *to* its own endpoint. Developers want to see
production-like traffic: point a client (browser, app, service) at the tool as a proxy, and
watch the real request **and response** between that client and the servers it talks to —
like Burp Suite's Proxy tab, acting as middleware that only *displays* by default.

## Goals
1. **Response monitoring**: every captured exchange shows the response (status, headers, body, timing), not just the request.
2. **Side-by-side Request | Response panes** in the inspector (two panes with their own tabs: Headers, Body, Raw, etc.), for both webhook-captured and proxied flows.
3. **Proxy tab** with a capture on/off switch. When on, a forward proxy listens (default `127.0.0.1:8080`) and records traffic into the same flow list.
4. **HTTPS decryption** via a locally generated CA certificate (user installs it on the client, as with Burp). CA download link in the Proxy tab.
5. **Target selection**: only monitor chosen hosts/addresses (allow list); everything else is tunnelled untouched, not recorded.
6. **Protocol filter**: HTTP, HTTPS, WebSocket (HTTP/1 and HTTP/2 flows included). WebSocket connections show each frame (direction, opcode, payload, time).
7. **Per-host intercept control** (user's "intercept can be turned off per host"): default is passive display. A host can optionally be set to *intercept* (pause request/response, allow edit/forward/drop). Intercept is off for every host unless enabled.

## Non-goals / anti-goals
- Not a full Burp clone: no repeater, scanner, intruder, scripting.
- Must not alter traffic in passive mode (bytes forwarded as received, no added headers).
- Not raw TCP/UDP/gRPC-specific decoding; non-HTTP TCP is passed through unrecorded.
- No persistence across restarts (in-memory, as today); no auth/multi-user.
- Never record or expose anything when capture is off; proxy binds to localhost by default.

## Constraints
- Keep `python webhook_debugger.py` as the single entry point; existing catch-all webhook behaviour (always 200, all paths) must keep working unchanged.
- Flask cannot act as the proxy (no CONNECT, no TLS interception, no WS frames), so the proxy engine is separate from Flask routes but runs in the same process.
- Python 3.14 on Windows; `pip install mitmproxy flask` resolves (mitmproxy 12.3.1 verified by dry run).
- Bodies are capped (e.g. 1 MB stored per message, flagged as truncated) and the flow store stays a bounded deque.

## Approaches considered
- **A. Embed mitmproxy as a library (chosen by user)**: runs in a background thread with its own asyncio loop; an addon converts request/response/WebSocket events into flow records. Gets CA generation, HTTPS, HTTP/2, WebSocket, per-host allow/ignore and intercept for free. Cost: one heavy dependency.
- B. Hand-written asyncio proxy: lightest deps but we'd own TLS MITM, HTTP parsing, WS framing; no HTTP/2; high bug risk.
- C. Separate `mitmdump` process posting flows to Flask: clean separation but two processes to start and wire up.

## Design
**Data model**: one *flow* record replaces the request-only record: `id, source (webhook|proxy), protocol (http|https|ws|wss), host, method, url, request{headers, body, ...}, response{status, headers, body, duration_ms} | null while pending, ws_messages[]`, `intercepted` state. Existing webhook captures become flows with a synthetic 200 response.

**Proxy engine**: mitmproxy `DumpMaster` started on demand from the Proxy tab (not at launch); an addon hooks `request`, `response`, `websocket_message`, `error`. Allow-list implemented with mitmproxy's host filtering so non-selected hosts are never decrypted. Stopping capture shuts the proxy down.

**API (Flask)**: `GET /api/flows` (existing `/api/requests` kept as alias), `POST /api/clear`, `GET/POST /api/proxy` (status, start/stop, port, target hosts, intercept hosts), `GET /api/proxy/ca` (download CA cert), `POST /api/flows/<id>/{resume,drop}` plus edit payload for intercepted flows.

**UI** (sketch):
```
[Webhooks | Proxy]   Proxy: (•) Capturing :8080   Targets: api.example.com, *.stripe.com  [+]
Filter: [All][HTTP][HTTPS][WebSocket]   search...   [Clear]
┌ flow list ────────────┬ Request ──────────────────┬ Response ─────────────────┐
│ GET  api.x.com 200 41ms│ Headers|Query|Body|Raw    │ Headers|Body|Raw|Timing   │
│ WS   wss://chat  ↔ 12  │ ...                       │ 200 OK  application/json  │
└────────────────────────┴───────────────────────────┴───────────────────────────┘
WebSocket flow: right pane = frame list (→ client→server, ← server→client).
Per-host row in Targets: [Intercept: off/on] (off by default).
```
Intercepted flows show Forward / Drop / Edit buttons and a pending badge.

## Decided by user
Decrypt HTTPS (CA cert approach); embed mitmproxy (approach A); side-by-side request/response; protocol filter including WebSocket; intercept optional per host.

## Intercept scope (decided by user: option 1)
Per-host, off by default. When on for a host, HTTP/HTTPS requests **and** responses are paused; user may edit headers, body, method, URL (request) or status/headers/body (response), then Forward or Drop. A paused flow auto-forwards unchanged after 60 s. Turning intercept off for a host, or stopping capture, releases paused flows unchanged. WebSocket frames are displayed but never paused (out of scope).

## My calls (change if wrong)
Proxy default port 8080 on 127.0.0.1; dashboard stays on 5000; proxy starts only when switched on; body cap 1 MB; flow cap same as today's deque; protocol filter as pills; webhook captures show a synthetic 200 response.

## More calls from the builder check (change if wrong)
- **Network exposure**: dashboard and proxy bind to loopback only; no non-loopback option and no auth in this version. The CA key lives in a tool-specific folder (`./.proxy-ca/`, git-ignored), not `~/.mitmproxy`, so it is never shared with other tools.
- **Storage**: two bounded deques (webhook flows, proxy flows), so a busy proxy can't evict webhook captures. Clear and the Webhooks/Proxy tabs act on their own source.
- **Target list**: empty list = record nothing (safe default). Match is host (with `*.` wildcard), any port/scheme. Changes apply live without restarting the proxy.
- **Existing UI**: existing tabs are kept for the request side; the response side of a webhook capture is the synthetic 200 with an empty body.
- **Dependency**: mitmproxy is imported lazily; without it, webhook mode works and the Proxy tab explains how to install it. Builder must confirm `DumpMaster` runs on a background thread on Windows before building on it.
- **Timing**: total duration only in v1.
- **Bodies**: stored decoded (gzip/brotli/chunked) for display only; forwarded bytes untouched. 1 MB cap applies to the decoded copy; binary bodies shown as hex preview.

## Left to the builder
Exact module layout (stay single-file vs split proxy code into a module), threading details, UI styling within the existing look, wildcard matching syntax, tests.
