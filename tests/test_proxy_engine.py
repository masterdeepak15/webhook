import socket
import pytest
import proxy_engine
from proxy_engine import ProxyController, ProxyError


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def can_connect(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close(); return True
    except OSError:
        return False


@pytest.fixture
def ctl(tmp_path):
    c = ProxyController(confdir=tmp_path / "ca")
    yield c
    c.stop()


def test_start_stop_listens_on_loopback(ctl):
    port = free_port()
    ctl.start(port)
    assert ctl.running and can_connect(port)
    ctl.stop()
    assert not ctl.running and not can_connect(port)


def test_start_on_busy_port_raises_proxy_error(ctl):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
    with pytest.raises(ProxyError):
        ctl.start(s.getsockname()[1])
    s.close()
    assert not ctl.running


def test_ca_is_created_in_confdir(ctl, tmp_path):
    ctl.start(free_port())
    assert ctl.ca_cert_path().exists()
    assert ctl.ca_cert_path().parent == tmp_path / "ca"


# ---- Task 3: capture addon ----
import requests
from flows import proxy_flows
from helpers import start_http, start_https, free_port as _fp, wait_for
from proxy_engine import host_matches


def test_host_matches_wildcard_and_empty():
    assert not host_matches("a.com", [])
    assert host_matches("A.com", ["a.COM"])
    assert host_matches("x.y.a.com", ["*.a.com"])
    assert not host_matches("a.com", ["*.a.com"])
    assert not host_matches("b.com", ["a.com"])


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    c = ProxyController(confdir=tmp_path_factory.mktemp("ca"), extra_options={"ssl_insecure": True})
    c.start(_fp())
    yield c
    c.stop()


@pytest.fixture
def via(engine):
    proxy_flows.clear()
    engine.set_targets(["127.0.0.1"])
    s = requests.Session(); s.trust_env = False
    s.proxies = {"http": f"http://127.0.0.1:{engine.port}", "https": f"http://127.0.0.1:{engine.port}"}
    s.verify = str(engine.ca_cert_path())
    return s


@pytest.fixture(scope="module")
def http_up():
    return start_http()


def test_target_host_flow_has_request_and_response(via, http_up):
    url = f"http://127.0.0.1:{http_up.server_port}/hello?x=1"
    assert via.get(url).json() == {"hello": "world"}
    f = wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0].get("response"))
    f = proxy_flows.list()[0]
    assert f["source"] == "proxy" and f["protocol"] == "http" and f["method"] == "GET"
    assert f["query_params"] == {"x": "1"}
    assert f["response"]["status"] == 200 and '"hello"' in f["response"]["body"]
    assert f["response"]["duration_ms"] >= 0


def test_non_target_host_not_recorded_and_still_forwarded(via, engine, http_up):
    engine.set_targets(["other.example"])
    assert via.get(f"http://127.0.0.1:{http_up.server_port}/hello").status_code == 200
    assert proxy_flows.list() == []
    engine.set_targets([])
    assert via.get(f"http://127.0.0.1:{http_up.server_port}/hello").status_code == 200
    assert proxy_flows.list() == []


def test_upstream_down_records_error_without_response(via):
    r = via.get(f"http://127.0.0.1:{_fp()}/x")
    assert r.status_code == 502
    f = wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0].get("error"))
    assert proxy_flows.list()[0]["response"] is None and proxy_flows.list()[0]["error"]


def test_large_gzip_body_truncated_flag_and_decoded_copy(via, http_up):
    r = via.get(f"http://127.0.0.1:{http_up.server_port}/big")
    assert len(r.content) == 3 * 1024 * 1024  # forwarded bytes intact
    wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0].get("response"))
    resp = proxy_flows.list()[0]["response"]
    assert resp["truncated"] is True and len(resp["body"]) == 1024 * 1024 and resp["body"].startswith("aaa")


def test_binary_body_is_hex_preview(via, http_up):
    via.get(f"http://127.0.0.1:{http_up.server_port}/bin")
    wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0].get("response"))
    resp = proxy_flows.list()[0]["response"]
    assert resp["binary"] is True and resp["body"].startswith("00010203")


def test_https_body_is_decrypted(via, tmp_path):
    srv, _ = start_https(str(tmp_path))
    r = via.get(f"https://127.0.0.1:{srv.server_port}/hello")
    assert r.json() == {"hello": "world"}
    wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0].get("response"))
    f = proxy_flows.list()[0]
    assert f["protocol"] == "https" and '"hello"' in f["response"]["body"]


def test_https_non_target_is_tunnelled_untouched(via, engine, tmp_path):
    srv, cert = start_https(str(tmp_path))
    engine.set_targets([])
    via.verify = cert  # real upstream cert reaches client => not decrypted by us
    assert via.get(f"https://127.0.0.1:{srv.server_port}/hello").json() == {"hello": "world"}
    assert proxy_flows.list() == []


# ---- Task 4: WebSocket ----
import asyncio
import websockets


def _ws_roundtrip(engine, payloads):
    async def run():
        async def echo(ws):
            async for m in ws:
                await ws.send(m)
        async with websockets.serve(echo, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            async with websockets.connect(f"ws://127.0.0.1:{port}/chat", proxy=f"http://127.0.0.1:{engine.port}") as ws:
                for p in payloads:
                    await ws.send(p)
                    assert await ws.recv() == p
    asyncio.run(run())


def test_ws_frames_recorded_both_directions(via, engine):
    _ws_roundtrip(engine, ["hello"])
    f = wait_for(lambda: (proxy_flows.list() or [{}])[0].get("ws_messages") and proxy_flows.list()[0])
    f = proxy_flows.list()[0]
    assert f["protocol"] == "ws"
    msgs = f["ws_messages"]
    assert [(m["direction"], m["opcode"], m["payload"]) for m in msgs[:2]] == [
        ("client->server", "text", "hello"), ("server->client", "text", "hello")]


def test_ws_binary_frame_hex_preview(via, engine):
    _ws_roundtrip(engine, [b"\x00\x01\xff"])
    wait_for(lambda: len((proxy_flows.list() or [{}])[0].get("ws_messages", [])) >= 2)
    m = proxy_flows.list()[0]["ws_messages"][0]
    assert m["opcode"] == "binary" and m["payload"] == "0001ff"


# ---- Task 5: intercept ----
import json
import threading
import http.server


class EchoHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def do_GET(self):
        body = json.dumps({"path": self.path, "x_edit": self.headers.get("X-Edit")}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def echo_up():
    return start_http(EchoHandler)


@pytest.fixture
def ivia(via, engine, monkeypatch):
    engine.set_intercept_hosts(["127.0.0.1"])
    yield via
    engine.set_intercept_hosts([])


def bg_get(session, url):
    out = {}
    def run():
        try:
            r = session.get(url, timeout=20); out["r"] = r
        except Exception as e:
            out["e"] = e
    t = threading.Thread(target=run, daemon=True); t.start()
    return t, out


def paused_flow(stage):
    return wait_for(lambda: next((f for f in proxy_flows.list() if f.get("intercept") == stage), None))


def test_request_paused_until_resume(ivia, engine, http_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    f = paused_flow("request")
    assert f and t.is_alive() and not out
    assert engine.resume(f["id"]) is True
    paused_flow("response") and engine.resume(proxy_flows.list()[0]["id"])
    t.join(10)
    assert out["r"].status_code == 200
    assert proxy_flows.get(f["id"])["intercept"] is None


def test_resume_with_edit_changes_upstream_request(ivia, engine, echo_up):
    port = echo_up.server_port
    t, out = bg_get(ivia, f"http://127.0.0.1:{port}/orig")
    f = paused_flow("request")
    hdrs = dict(f["headers"]); hdrs["X-Edit"] = "yes"
    assert engine.resume(f["id"], {"url": f"http://127.0.0.1:{port}/edited", "headers": hdrs})
    assert paused_flow("response")
    engine.set_intercept_hosts([])  # releases the response pause
    t.join(10)
    assert out["r"].json() == {"path": "/edited", "x_edit": "yes"}


def test_response_edit_reaches_client(ivia, engine, http_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    engine.resume(paused_flow("request")["id"])
    f = paused_flow("response")
    assert f["response"]["status"] == 200
    engine.resume(f["id"], {"status": 201, "body": "changed"})
    t.join(10)
    assert out["r"].status_code == 201 and out["r"].text == "changed"


def test_drop_returns_error_to_client(ivia, engine, http_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    f = paused_flow("request")
    assert engine.drop(f["id"]) is True
    t.join(10)
    assert "e" in out or out["r"].status_code >= 500
    assert engine.drop("missing") is False


def test_timeout_forwards_unchanged(ivia, http_up, monkeypatch):
    monkeypatch.setattr(proxy_engine, "INTERCEPT_TIMEOUT_S", 0.5)
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    t.join(15)
    assert out["r"].json() == {"hello": "world"}


def test_disable_intercept_releases_paused_flow(ivia, engine, http_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    assert paused_flow("request")
    engine.set_intercept_hosts([])
    t.join(10)
    assert out["r"].status_code == 200


def test_ws_frames_never_paused(ivia, engine):
    _ws_roundtrip(engine, ["still flows"])
    assert proxy_flows.list()[0]["ws_messages"]


# ---- Final review fixes ----
class CookieHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Set-Cookie", "a=1"); self.send_header("Set-Cookie", "b=2")
        self.send_header("X-A", "old"); self.send_header("Content-Length", "2")
        self.end_headers(); self.wfile.write(b"ok")


@pytest.fixture(scope="module")
def cookie_up():
    return start_http(CookieHandler)


def test_invalid_edit_raises_and_still_releases_client(ivia, engine, http_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{http_up.server_port}/hello")
    f = paused_flow("request")
    with pytest.raises(ProxyError):
        engine.resume(f["id"], {"url": "not a url"})
    paused = paused_flow("response")
    if paused:
        engine.set_intercept_hosts([])
    t.join(10)
    assert not t.is_alive() and "r" in out and out["r"].status_code == 200
    assert proxy_flows.get(f["id"])["intercept"] is None


def test_https_upstream_down_records_error(via):
    with pytest.raises(Exception):
        via.get(f"https://127.0.0.1:{_fp()}/x", timeout=15)
    f = wait_for(lambda: proxy_flows.list() and proxy_flows.list()[0])
    assert proxy_flows.list() and proxy_flows.list()[0]["error"]


def test_header_edit_keeps_duplicate_set_cookie(ivia, engine, cookie_up):
    t, out = bg_get(ivia, f"http://127.0.0.1:{cookie_up.server_port}/c")
    engine.resume(paused_flow("request")["id"])
    f = paused_flow("response")
    hdrs = dict(f["response"]["headers"]); hdrs["X-A"] = "new"
    engine.resume(f["id"], {"headers": hdrs})
    t.join(10)
    r = out["r"]
    assert r.headers["X-A"] == "new"
    assert sorted(r.raw.headers.getlist("Set-Cookie")) == ["a=1", "b=2"]


# Runs last: starting a second mitmproxy master in-process replaces mitmproxy's global ctx.master,
# which breaks intercepts on the shared module-scoped engine for any test after it.
def test_stop_releases_paused_flows(tmp_path, http_up):
    c = ProxyController(confdir=tmp_path / "ca2")
    c.start(_fp()); c.set_targets(["127.0.0.1"]); c.set_intercept_hosts(["127.0.0.1"])
    s = requests.Session(); s.trust_env = False
    s.proxies = {"http": f"http://127.0.0.1:{c.port}"}
    proxy_flows.clear()
    t, out = bg_get(s, f"http://127.0.0.1:{http_up.server_port}/hello")
    assert paused_flow("request")
    c.stop()
    t.join(10)
    assert not t.is_alive() and ("r" in out or "e" in out)
