"""Embedded mitmproxy engine. mitmproxy is imported lazily so webhook mode works without it."""
import asyncio
import codecs
import concurrent.futures
import json
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flows import new_flow_id, proxy_flows

DEFAULT_CONFDIR = Path(__file__).resolve().parent / ".proxy-ca"
LISTEN_HOST = "127.0.0.1"


BODY_CAP = 1024 * 1024
INTERCEPT_TIMEOUT_S = 60


class ProxyError(Exception):
    pass


def host_matches(host: str, patterns) -> bool:
    """Case-insensitive host match; '*.x.com' matches subdomains only. Empty list matches nothing."""
    host = (host or "").lower()
    for p in patterns or []:
        p = p.strip().lower()
        if not p:
            continue
        if p.startswith("*."):
            if host.endswith(p[1:]) and len(host) > len(p) - 1:
                return True
        elif host == p:
            return True
    return False


def body_view(content) -> dict:
    """Display copy of a (already content-decoded) body: text, or hex preview when binary; capped."""
    data = content or b""
    truncated = len(data) > BODY_CAP
    chunk = data[:BODY_CAP]
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(chunk, final=not truncated)
        return {"body": text, "truncated": truncated, "binary": False, "size": len(data)}
    except UnicodeDecodeError:
        hexed = data[: BODY_CAP // 2].hex()
        return {"body": hexed, "truncated": len(data) > BODY_CAP // 2, "binary": True, "size": len(data)}


def _ts(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _protocol(r) -> str:
    if r.headers.get("Upgrade", "").lower() == "websocket":
        return "wss" if r.scheme == "https" else "ws"
    return r.scheme


def build_flow(mflow) -> dict:
    """Request-side flow record, same flat shape as webhook captures (+ proxy fields)."""
    r = mflow.request
    view = body_view(r.get_content(strict=False))
    ctype = r.headers.get("Content-Type", "")
    json_body = None
    if "json" in ctype.lower():
        try:
            json_body = json.loads(view["body"])
        except Exception:
            pass
    form = {}
    if "x-www-form-urlencoded" in ctype.lower():
        try:
            form = dict(r.urlencoded_form.items())
        except Exception:
            pass
    peer = getattr(mflow.client_conn, "peername", None)
    return {
        "id": new_flow_id(), "timestamp": r.timestamp_start, "datetime": _ts(r.timestamp_start),
        "source": "proxy", "protocol": _protocol(r), "method": r.method, "url": r.pretty_url,
        "path": r.path.split("?", 1)[0], "query_string": r.path.partition("?")[2],
        "query_params": dict(r.query.items()), "host": r.pretty_host, "scheme": r.scheme,
        "remote_addr": peer[0] if peer else None, "content_type": ctype or None,
        "content_length": view["size"], "user_agent": r.headers.get("User-Agent", ""),
        "headers": dict(r.headers.items()), "form_data": form, "files": [],
        "json_body": json_body, "body_raw": view["body"], "body_truncated": view["truncated"],
        "body_binary": view["binary"], "cookies": dict(r.cookies.items()),
        "response": None, "error": None, "ws_messages": [], "intercept": None,
    }


def build_response(mflow) -> dict:
    resp = mflow.response
    view = body_view(resp.get_content(strict=False))
    dur = max(0.0, ((resp.timestamp_end or resp.timestamp_start) - mflow.request.timestamp_start) * 1000)
    return {"status": resp.status_code, "reason": resp.reason, "headers": dict(resp.headers.items()),
            "duration_ms": round(dur, 1), **view}


def _set_headers(headers, new) -> None:
    """Apply a collapsed {name: value} edit, touching only changed names so repeated headers
    (e.g. several Set-Cookie) survive when untouched."""
    if not isinstance(new, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in new.items()):
        raise ValueError("headers must be an object of strings")
    cur = dict(headers.items())
    for k in cur:
        if k not in new:
            del headers[k]
    for k, v in new.items():
        if cur.get(k) != v:
            headers[k] = v


def _apply_request_edits(r, edits: dict) -> None:
    if edits.get("method"):
        r.method = str(edits["method"])
    if edits.get("url"):
        r.url = str(edits["url"])
    if edits.get("headers") is not None:
        _set_headers(r.headers, edits["headers"])
    if edits.get("body") is not None:
        r.text = str(edits["body"])


def _apply_response_edits(r, edits: dict) -> None:
    if edits.get("status"):
        r.status_code = int(edits["status"])
    if edits.get("headers") is not None:
        _set_headers(r.headers, edits["headers"])
    if edits.get("body") is not None:
        r.text = str(edits["body"])


class CaptureAddon:
    def __init__(self, ctl):
        self.ctl = ctl
        self._connects = {}

    def _target(self, host) -> bool:
        return host_matches(host, self.ctl.targets)

    def tls_clienthello(self, data):
        addr = data.context.server.address
        host = (addr[0] if addr else None) or data.client_hello.sni or ""
        if not self._target(host):
            data.ignore_connection = True

    def http_connect(self, flow):
        # remember tunnels to targets so a failed upstream connect can be shown (no inner request exists)
        if self._target(flow.request.pretty_host):
            self._connects[(flow.request.host, flow.request.port)] = flow
            while len(self._connects) > 100:
                self._connects.pop(next(iter(self._connects)))

    def server_connect_error(self, data):
        flow = self._connects.pop(tuple(data.server.address or ()), None)
        if flow is None:
            return
        rec = build_flow(flow)
        rec["protocol"] = "https"
        rec["error"] = str(data.server.error or "Upstream connection failed")
        proxy_flows.add(rec)

    def request(self, flow):
        if not self._target(flow.request.pretty_host):
            return
        rec = build_flow(flow)
        flow.metadata["wd_id"] = rec["id"]
        proxy_flows.add(rec)
        if rec["protocol"] in ("http", "https"):
            self.ctl._maybe_pause(flow, "request")

    def response(self, flow):
        fid = flow.metadata.get("wd_id")
        if fid:
            proxy_flows.update(fid, response=build_response(flow))
            if flow.metadata.get("wd_id") and not getattr(flow, "websocket", None):
                self.ctl._maybe_pause(flow, "response")

    def websocket_message(self, flow):
        fid = flow.metadata.get("wd_id")
        flow_rec = proxy_flows.get(fid) if fid else None
        if flow_rec is None:
            return
        m = flow.websocket.messages[-1]
        is_text = m.type.name.lower() == "text"
        content = m.content if isinstance(m.content, bytes) else str(m.content).encode()
        view = body_view(content) if is_text else {"body": content[: BODY_CAP // 2].hex()}
        flow_rec["ws_messages"].append({
            "direction": "client->server" if m.from_client else "server->client",
            "opcode": "text" if is_text else "binary", "payload": view["body"],
            "timestamp": m.timestamp})

    def error(self, flow):
        fid = flow.metadata.get("wd_id")
        if fid:
            proxy_flows.update(fid, error=str(flow.error.msg if flow.error else "error"))


def _mitmproxy_available() -> bool:
    try:
        import mitmproxy.tools.dump  # noqa: F401
        return True
    except Exception:
        return False


class ProxyController:
    def __init__(self, confdir=DEFAULT_CONFDIR, extra_options=None):
        self.confdir = Path(confdir)
        self.extra_options = dict(extra_options or {})
        self.targets = []
        self.intercept_hosts = []
        self._paused = {}  # flow_id -> (mitm flow, stage, timer handle); touched only on the loop thread
        self.port = None
        self._thread = None
        self._loop = None
        self._master = None
        self._ready = threading.Event()
        self._error = None

    @staticmethod
    def available() -> bool:
        return _mitmproxy_available()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._ready.is_set() and self._error is None

    def ca_cert_path(self) -> Path:
        return self.confdir / "mitmproxy-ca-cert.pem"

    def start(self, port: int = 8080) -> None:
        if self._thread is not None and self._thread.is_alive():
            raise ProxyError("Proxy is already running")
        if not self.available():
            raise ProxyError("mitmproxy is not installed (pip install mitmproxy)")
        probe = socket.socket()
        try:
            probe.bind((LISTEN_HOST, port))
        except OSError as e:
            raise ProxyError(f"Port {port} is not available: {e}") from e
        finally:
            probe.close()
        self.confdir.mkdir(parents=True, exist_ok=True)
        self.port, self._error = port, None
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, args=(port,), daemon=True, name="proxy-engine")
        self._thread.start()
        deadline = time.time() + 15
        while time.time() < deadline and not self._ready.is_set() and self._thread.is_alive():
            time.sleep(0.05)
        if self._error or not self._ready.is_set():
            err = self._error or "proxy did not start in time"
            self.stop()
            raise ProxyError(f"Proxy failed to start: {err}")

    def _run(self, port: int) -> None:
        try:
            asyncio.run(self._main(port))
        except BaseException as e:  # surfaced to start()
            self._error = self._error or e

    async def _main(self, port: int) -> None:
        from mitmproxy.options import Options
        from mitmproxy.tools.dump import DumpMaster

        self._loop = asyncio.get_running_loop()
        opts = Options(listen_host=LISTEN_HOST, listen_port=port, confdir=str(self.confdir), **self.extra_options)
        master = DumpMaster(opts, with_termlog=False, with_dumper=False)
        self._master = master
        self._configure(master)
        task = asyncio.create_task(master.run())
        while not task.done():
            try:
                socket.create_connection((LISTEN_HOST, port), timeout=0.3).close()
                self._ready.set()
                break
            except OSError:
                await asyncio.sleep(0.05)
        await task

    def set_targets(self, hosts) -> None:
        self.targets = [h.strip() for h in hosts if h and h.strip()]

    # ---- intercept (all _paused access happens on the proxy's event-loop thread) ----
    def set_intercept_hosts(self, hosts) -> None:
        self.intercept_hosts = [h.strip() for h in hosts if h and h.strip()]
        keep = self.intercept_hosts

        def release_stale():
            for fid, (f, _, _) in list(self._paused.items()):
                if not host_matches(f.request.pretty_host, keep):
                    self._release(fid)
        self._run_in_loop(release_stale)

    def resume(self, flow_id: str, edits=None) -> bool:
        return bool(self._run_in_loop(lambda: self._release(flow_id, edits)))

    def drop(self, flow_id: str) -> bool:
        return bool(self._run_in_loop(lambda: self._release(flow_id, kill=True)))

    def _run_in_loop(self, fn):
        loop = self._loop
        if loop is None or not loop.is_running():
            return None
        fut = concurrent.futures.Future()

        def call():
            try:
                fut.set_result(fn())
            except BaseException as e:
                fut.set_exception(e)
        loop.call_soon_threadsafe(call)
        return fut.result(timeout=10)

    def _maybe_pause(self, flow, stage: str) -> None:
        host = flow.request.pretty_host
        if not (host_matches(host, self.intercept_hosts) and host_matches(host, self.targets)):
            return
        if self._loop is None:  # proxy is shutting down
            return
        fid = flow.metadata["wd_id"]
        flow.intercept()
        handle = self._loop.call_later(INTERCEPT_TIMEOUT_S, self._release, fid)
        self._paused[fid] = (flow, stage, handle)
        proxy_flows.update(fid, intercept=stage)

    def _release(self, fid, edits=None, kill=False) -> bool:
        entry = self._paused.pop(fid, None)
        if entry is None:
            return False
        flow, stage, handle = entry
        handle.cancel()
        if kill:
            flow.kill()
            flow.intercepted = True  # kill() clears it but never wakes the paused hook; resume() does
            flow.resume()
            proxy_flows.update(fid, intercept=None)
            return True
        edits = edits or {}
        try:
            if stage == "request":
                r2 = flow.request.copy()  # validate edits on a copy: a bad edit forwards unchanged
                _apply_request_edits(r2, edits)
                flow.request = r2
                keep = ("id", "response", "error", "ws_messages", "intercept")
                proxy_flows.update(fid, intercept=None, **{k: v for k, v in build_flow(flow).items() if k not in keep})
            else:
                resp2 = flow.response.copy()
                _apply_response_edits(resp2, edits)
                flow.response = resp2
                proxy_flows.update(fid, intercept=None, response=build_response(flow))
        except Exception as e:
            proxy_flows.update(fid, intercept=None)
            flow.resume()
            raise ProxyError(f"Invalid edit: {e}") from e
        flow.resume()
        return True

    def _configure(self, master) -> None:
        master.addons.add(CaptureAddon(self))

    def stop(self) -> None:
        try:
            self._run_in_loop(lambda: [self._release(f) for f in list(self._paused)])
        except Exception:
            pass
        master, loop, thread = self._master, self._loop, self._thread
        if master is not None and loop is not None and thread is not None and thread.is_alive():
            loop.call_soon_threadsafe(master.shutdown)
            thread.join(timeout=10)
        self._master = self._loop = self._thread = None
        self._ready.clear()
