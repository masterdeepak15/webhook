# Proxy Capture & Response Monitoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Burp-style capturing proxy (HTTPS decrypted, WebSocket frames, per-host targets and intercept) and a side-by-side Request | Response inspector to the Webhook Debugger.

**Architecture:** Flask stays the dashboard/API and webhook catch-all. A new `proxy_engine.py` embeds mitmproxy (`DumpMaster` on a background thread with its own asyncio loop) and an addon that writes flow records into a new `flows.py` store. A flow keeps today's flat request fields (so the existing request tabs keep working) and adds `source`, `protocol`, `response`, `ws_messages`, `intercept`.

**Tech Stack:** Python 3.14, Flask 3.1, mitmproxy 12.3.1 (lazy import), pytest, vanilla JS in the existing inline template.

**Spec:** `docs/superpowers/specs/2026-12-14-proxy-capture-design.md`

## Global Constraints

- `python webhook_debugger.py` stays the single entry point; dashboard on `127.0.0.1:5000`-compatible (existing `0.0.0.0` behaviour unchanged for webhooks); proxy binds `127.0.0.1:8080` only, started only from the Proxy tab.
- Webhook catch-all keeps returning HTTP 200 with the existing JSON for every path/method.
- Passive mode never alters forwarded bytes or adds headers.
- Empty target list = record nothing; host match with `*.` wildcard, any port/scheme; list changes apply live.
- Intercept: per host, off by default; requests AND responses; edit then Forward/Drop; 60 s auto-forward unchanged; disabling intercept for a host or stopping capture releases paused flows unchanged; WebSocket frames never paused.
- Two bounded deques (webhook, proxy) sharing today's cap (`maxlen` as in current `webhook_log`); Clear and tabs act per source.
- Bodies: decoded copy for display, 1 MB cap with `truncated` flag, binary shown as hex preview; duration = total `duration_ms` only.
- CA key/cert in `./.proxy-ca/` (git-ignored), not `~/.mitmproxy`.
- mitmproxy imported lazily; webhook mode works without it.
- Never commit or push (user does that manually); leave all changes uncommitted.

## Review Focus

1. Client connects through proxy to a host not in targets (HTTPS): tunnelled untouched, nothing recorded, no cert error caused by us.
2. Upstream is unreachable / times out: flow recorded with an error and no response; UI shows it without crashing.
3. Huge or binary body (>1 MB, gzip, brotli): truncated flag set, forwarded bytes untouched, UI doesn't hang.
4. Paused flow when user stops capture, turns intercept off, or never answers: released unchanged, client not left hanging.
5. Starting the proxy when port 8080 is busy or mitmproxy is not installed: clear error in the Proxy tab, webhook mode unaffected.

---

## File Structure

- Create `flows.py`: flow record builders and the two bounded stores.
- Create `proxy_engine.py`: lazy-imported mitmproxy controller, addon, target matching, intercept.
- Modify `webhook_debugger.py`: use `flows.py`, add API routes and UI.
- Create `tests/test_flows.py`, `tests/test_proxy_engine.py`, `tests/test_api.py`, `tests/conftest.py`.
- Create `requirements.txt`, `.gitignore`; modify `README.md`.

### Task 1: Flow model and stores

**Files:** Create `flows.py`, `tests/test_flows.py`, `tests/conftest.py`; Modify `webhook_debugger.py:377-428` (capture, `/api/requests`, `/api/clear`, catch-all).

**Interfaces:**
- Produces: `FlowStore(maxlen)` with `add(flow: dict)`, `update(flow_id: str, **fields) -> dict | None`, `get(flow_id) -> dict | None`, `list() -> list[dict]` (newest first), `clear()`; module-level `webhook_flows`, `proxy_flows`; `new_flow_id() -> str`; `webhook_flow(entry: dict) -> dict` (adds `source="webhook"`, `protocol` from scheme, `response={"status":200,"headers":{},"body":"","duration_ms":0}`, `ws_messages=[]`, `intercept=None`).

- [ ] **Step 1:** Write `test_store_is_bounded_and_newest_first`, `test_update_returns_none_for_unknown_id`, `test_webhook_flow_has_synthetic_200_response` (asserts `response["status"] == 200`, `source == "webhook"`).
- [ ] **Step 2:** Run `python -m pytest tests/test_flows.py -v`; expect FAIL (module missing).
- [ ] **Step 3:** Implement `flows.py` (thread-safe via a lock; deque `maxlen` taken from the current `webhook_log` definition in `webhook_debugger.py`).
- [ ] **Step 4:** Replace `webhook_log` usage: catch-all stores `webhook_flow(capture())`; add `GET /api/flows?source=webhook|proxy` returning that store; keep `/api/requests` as alias for webhook; `/api/clear` accepts `{"source": "webhook"|"proxy"}` (default webhook). Add `test_catch_all_still_returns_200_and_records_flow` in `tests/test_api.py` using Flask test client for every method in `METHODS`.
- [ ] **Step 5:** Run `python -m pytest tests -v`; expect all PASS.

### Task 2: Proxy lifecycle on a background thread (verify the risky bit first)

**Files:** Create `proxy_engine.py`, `tests/test_proxy_engine.py`; Create `requirements.txt` (`flask`, `mitmproxy==12.3.1`, `pytest`), `.gitignore` (`.proxy-ca/`, `__pycache__/`).

**Interfaces:**
- Produces: `class ProxyController` with `available() -> bool` (lazy import check), `start(port: int = 8080) -> None` (raises `ProxyError(str)` for busy port / missing mitmproxy), `stop() -> None`, `running -> bool`, `ca_cert_path() -> Path` (PEM in `./.proxy-ca/`, uses mitmproxy `confdir`); `ProxyError(Exception)`.

- [ ] **Step 1:** `pip install -r requirements.txt` (user-approved install; dry run already resolved).
- [ ] **Step 2:** Write `test_start_stop_listens_on_loopback` (start on a free port, assert a TCP connect to `127.0.0.1:port` succeeds, stop, assert connect fails), `test_start_on_busy_port_raises_proxy_error`, `test_ca_is_created_in_proxy_ca_dir`.
- [ ] **Step 3:** Run; expect FAIL. Implement `ProxyController`: thread owning `asyncio.new_event_loop()`, `DumpMaster(Options(listen_host="127.0.0.1", listen_port=port, confdir=".proxy-ca"), with_termlog=False, with_dumper=False)`; `stop()` calls `master.shutdown()` and joins. **If `DumpMaster` cannot run on a non-main thread on Windows/3.14, stop and report; do not work around silently.**
- [ ] **Step 4:** Run `python -m pytest tests/test_proxy_engine.py -v`; expect PASS.

### Task 3: Capture addon with targets (HTTP/HTTPS, response, timing)

**Files:** Modify `proxy_engine.py`, `tests/test_proxy_engine.py`.

**Interfaces:**
- Consumes: `proxy_flows`, `FlowStore.add/update`.
- Produces: `host_matches(host: str, patterns: list[str]) -> bool` (`*.x.com` matches subdomains; case-insensitive; empty list → False); `ProxyController.set_targets(hosts: list[str])` (live); `class CaptureAddon` with mitmproxy hooks `request`, `response`, `error`, `tls_clienthello`; `build_flow(mitm_flow) -> dict` (flat request fields as `capture()` plus `source="proxy"`, `protocol` in `http|https`).

- [ ] **Step 1:** Tests: `test_host_matches_wildcard_and_empty`; integration with a local `http.server` upstream and `requests` through the proxy (`proxies=`): `test_target_host_flow_has_request_and_response`, `test_non_target_host_not_recorded_and_still_forwarded`, `test_upstream_down_records_error_without_response`, `test_large_gzip_body_truncated_flag_and_decoded_copy` (body > 1 MB; forwarded bytes equal upstream's), `test_binary_body_is_hex_preview`. Add an HTTPS case using a local TLS upstream with a self-signed cert and `verify=<proxy CA>`: `test_https_body_is_decrypted`.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement addon. Non-target hosts use mitmproxy's pass-through (`ignore_hosts`/`allow_hosts` equivalent via `tls_clienthello` setting `ignore_connection = True`) so they're never decrypted. Decode with `message.get_text(strict=False)` on a copy; never mutate `flow.request/response` in passive mode.
- [ ] **Step 4:** Run `python -m pytest tests/test_proxy_engine.py -v`; expect PASS.

### Task 4: WebSocket frames

**Files:** Modify `proxy_engine.py`, `tests/test_proxy_engine.py`.

**Interfaces:** Produces addon hook `websocket_message` appending `{"direction": "client->server"|"server->client", "opcode": "text"|"binary", "payload": str, "timestamp": float}` to the flow's `ws_messages`; flow `protocol` becomes `ws`/`wss` on upgrade.

- [ ] **Step 1:** Test with a local `websockets` echo server through the proxy: `test_ws_frames_recorded_both_directions`, `test_ws_binary_frame_hex_preview`. Add `websockets` to `requirements.txt`.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement hook. **Step 4:** Run; expect PASS.

### Task 5: Per-host intercept (pause, edit, forward, drop)

**Files:** Modify `proxy_engine.py`, `tests/test_proxy_engine.py`.

**Interfaces:**
- Produces: `ProxyController.set_intercept_hosts(hosts: list[str])` (live; turning a host off releases its paused flows); `ProxyController.resume(flow_id: str, edits: dict | None = None) -> bool`; `ProxyController.drop(flow_id: str) -> bool`; flow field `intercept` ∈ `None|"request"|"response"` while paused; `INTERCEPT_TIMEOUT_S = 60`. `edits` keys: request `method,url,headers,body`; response `status,headers,body`.

- [ ] **Step 1:** Tests (use a short timeout via monkeypatching `INTERCEPT_TIMEOUT_S`): `test_request_paused_until_resume`, `test_resume_with_edit_changes_upstream_request`, `test_response_edit_reaches_client`, `test_drop_returns_error_to_client`, `test_timeout_forwards_unchanged`, `test_disable_intercept_releases_paused_flow`, `test_stop_releases_paused_flows`, `test_ws_frames_never_paused`.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement with mitmproxy `flow.intercept()` / `flow.resume()` / `flow.kill()` and a timer per paused flow; apply edits before resume. **Step 4:** Run; expect PASS.

### Task 6: Proxy API

**Files:** Modify `webhook_debugger.py`, `tests/test_api.py`.

**Interfaces:** Produces `GET /api/proxy` → `{available, running, port, targets, intercept_hosts, error}`; `POST /api/proxy` body `{running?, port?, targets?, intercept_hosts?}`; `GET /api/proxy/ca` → PEM download (404 until generated); `POST /api/flows/<id>/resume` body `{edits?}`; `POST /api/flows/<id>/drop`. Errors as `{"error": str}` with 400/409/501 (501 when mitmproxy missing).

- [ ] **Step 1:** Tests with a fake controller injected via module-level `proxy` variable: `test_get_proxy_status`, `test_start_busy_port_returns_409_with_message`, `test_missing_mitmproxy_returns_501`, `test_set_targets_live`, `test_ca_download_content_type`, `test_resume_and_drop_unknown_flow_404`.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement routes. Define them before the catch-all route. **Step 4:** Run; expect PASS.

### Task 7: UI — Proxy tab and side-by-side inspector

**Files:** Modify `webhook_debugger.py` (HTML template, JS around lines 150-370).

**Interfaces:** Consumes Task 6 endpoints and `GET /api/flows?source=`.

- [ ] **Step 1:** Add top switch `Webhooks | Proxy` (each lists its own source; clear acts on the active one). Proxy header: capture toggle with port, targets chips input, per-host `Intercept` toggle, CA download link, error banner from `/api/proxy`.
- [ ] **Step 2:** Filter pills `All / HTTP / HTTPS / WebSocket` plus existing search; flow rows show protocol, method, host, status, duration, pending/intercepted badge.
- [ ] **Step 3:** Replace the single detail pane with two panes: Request (existing tabs Overview/Headers/Query/Body/Form/Cookies/Raw) and Response (Headers/Body/Raw/Timing). For `ws`/`wss` flows the right pane shows the frame list with direction arrows. Intercepted flows show Forward, Drop and editable fields; error flows show the error in the response pane.
- [ ] **Step 4:** Add a Playwright-free manual check list in the PR notes: webhook flow shows 200 response; proxied HTTP, HTTPS and WS flows render. Verify by running the app, `curl -x http://127.0.0.1:8080 --cacert .proxy-ca/mitmproxy-ca-cert.pem https://httpbin.org/get` with `httpbin.org` as a target, and viewing the page.

### Task 8: Docs

**Files:** Modify `README.md`.

- [ ] **Step 1:** Add a Proxy section: install (`pip install -r requirements.txt`), starting capture, installing the CA on the client (Windows: import `mitmproxy-ca-cert.cer` to Trusted Root; browsers/curl `--cacert`), targets, intercept, WebSocket, limits (loopback only, no persistence, WS frames not paused).
- [ ] **Step 2:** Run the full suite `python -m pytest tests -v`; expect all PASS, and report any test that was skipped.

---

## Self-review

- Spec coverage: response monitoring (T1,T3,T7), side-by-side (T7), proxy toggle/CA (T2,T6,T7), HTTPS decrypt (T3), targets/empty/live (T3,T6), protocol filter + WS (T4,T7), intercept per host (T5,T6,T7), separate deques/clear (T1), lazy import/501 (T2,T6), caps/decoding (T3), loopback/CA dir (T2,T6).
- Names are consistent across tasks: `ProxyController`, `proxy_flows`, `webhook_flows`, `set_targets`, `set_intercept_hosts`, `resume`, `drop`.
- Task 2 deliberately goes first among proxy tasks because running `DumpMaster` on a thread on Windows is the main unverified assumption.
