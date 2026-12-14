import pytest
import webhook_debugger as wd
from flows import webhook_flows, proxy_flows


@pytest.fixture(autouse=True)
def clean():
    webhook_flows.clear(); proxy_flows.clear()
    yield


@pytest.fixture
def client():
    return wd.app.test_client()


@pytest.mark.parametrize("method", wd.METHODS)
def test_catch_all_still_returns_200_and_records_flow(client, method):
    r = getattr(client, method.lower())("/any/path?a=1")
    assert r.status_code == 200
    flows = client.get("/api/flows?source=webhook").get_json()
    assert len(flows) == 1 and flows[0]["response"]["status"] == 200
    assert client.get("/api/requests").get_json()[0]["id"] == flows[0]["id"]


def test_clear_only_clears_requested_source(client):
    client.post("/x")
    proxy_flows.add({"id": "p1"})
    client.post("/api/clear", json={"source": "proxy"})
    assert proxy_flows.list() == [] and len(webhook_flows.list()) == 1
    client.post("/api/clear")
    assert webhook_flows.list() == []


# ---- Task 6: proxy API ----
from proxy_engine import ProxyError


class FakeProxy:
    def __init__(self, available=True, start_error=None, ca=None):
        self._available, self.start_error, self.ca = available, start_error, ca
        self.running, self.port, self.targets, self.intercept_hosts = False, None, [], []
        self.resumed, self.dropped = [], []

    def available(self): return self._available
    def start(self, port=8080):
        if self.start_error: raise ProxyError(self.start_error)
        self.running, self.port = True, port
    def stop(self): self.running = False
    def set_targets(self, h): self.targets = list(h)
    def set_intercept_hosts(self, h): self.intercept_hosts = list(h)
    def ca_cert_path(self): return self.ca
    def resume(self, fid, edits=None): self.resumed.append((fid, edits)); return fid == "known"
    def drop(self, fid): self.dropped.append(fid); return fid == "known"


@pytest.fixture
def fake(monkeypatch):
    f = FakeProxy(); monkeypatch.setattr(wd, "proxy", f); return f


def test_get_proxy_status(client, fake):
    d = client.get("/api/proxy").get_json()
    assert d == {"available": True, "running": False, "port": 8080, "targets": [], "intercept_hosts": [], "error": None}


def test_start_and_set_targets_live(client, fake):
    r = client.post("/api/proxy", json={"running": True, "port": 9000, "targets": ["a.com", "*.b.com"], "intercept_hosts": ["a.com"]})
    d = r.get_json()
    assert r.status_code == 200 and d["running"] and d["port"] == 9000
    assert fake.targets == ["a.com", "*.b.com"] and fake.intercept_hosts == ["a.com"]
    client.post("/api/proxy", json={"targets": ["c.com"]})
    assert fake.targets == ["c.com"] and fake.running
    assert client.post("/api/proxy", json={"running": False}).get_json()["running"] is False


def test_start_busy_port_returns_409_with_message(client, fake):
    fake.start_error = "Port 8080 is not available"
    r = client.post("/api/proxy", json={"running": True})
    assert r.status_code == 409 and "8080" in r.get_json()["error"]
    assert client.get("/api/proxy").get_json()["error"] and not fake.running


def test_missing_mitmproxy_returns_501(client, fake):
    fake._available = False
    r = client.post("/api/proxy", json={"running": True})
    assert r.status_code == 501 and "mitmproxy" in r.get_json()["error"]


def test_bad_input_returns_400(client, fake):
    assert client.post("/api/proxy", json={"port": "abc", "running": True}).status_code == 400
    assert client.post("/api/proxy", json={"targets": "a.com"}).status_code == 400


def test_ca_download(client, fake, tmp_path):
    assert client.get("/api/proxy/ca").status_code == 404
    pem = tmp_path / "ca.pem"; pem.write_text("-----BEGIN CERTIFICATE-----")
    fake.ca = pem
    r = client.get("/api/proxy/ca")
    assert r.status_code == 200 and b"BEGIN CERTIFICATE" in r.data
    assert "attachment" in r.headers["Content-Disposition"]


def test_resume_and_drop(client, fake):
    assert client.post("/api/flows/known/resume", json={"edits": {"body": "x"}}).status_code == 200
    assert fake.resumed == [("known", {"body": "x"})]
    assert client.post("/api/flows/known/drop").status_code == 200
    assert client.post("/api/flows/nope/resume").status_code == 404
    assert client.post("/api/flows/nope/drop").status_code == 404


# ---- Final review fixes ----
import json, re, subprocess, shutil


def _page_js(client):
    html = client.get("/").get_data(as_text=True)
    return re.search(r"<script>(.*)</script>", html, re.S).group(1)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_hl_escapes_html_in_json_values(client, tmp_path):
    js = _page_js(client)
    fn = re.search(r"function esc\(.*?\n|function esc\(s\)\{.*?\}\n", js, re.S).group(0)
    hl = re.search(r"function hl\(str\)\{.*?\n\}\n", js, re.S).group(0)
    script = fn + hl + 'console.log(hl(JSON.stringify({"k":"<img src=x onerror=alert(1)>"})))'
    f = tmp_path / "hl.js"; f.write_text(script, encoding="utf-8")
    res = subprocess.run(["node", str(f)], capture_output=True, text=True)
    out = res.stdout
    assert res.returncode == 0, res.stderr
    assert "<img" not in out and "&lt;img" in out


def test_intercept_editor_reset_sentinel_is_not_empty_string(client):
    js = _page_js(client)
    assert "ibKey=''" not in js and "ibKey=null" in js


@pytest.mark.parametrize("path", ["/api/flows", "/api/proxy", "/"])
def test_dashboard_and_api_reject_foreign_host(client, path):
    assert client.get(path, headers={"Host": "evil.example"}).status_code == 403
    assert client.get(path, headers={"Host": "127.0.0.1:5000"}).status_code == 200


def test_webhook_catch_all_accepts_any_host(client):
    assert client.post("/stripe/x", headers={"Host": "abc.ngrok.io"}).status_code == 200


def test_resume_with_non_dict_edits_is_400(client, fake):
    assert client.post("/api/flows/known/resume", json={"edits": "oops"}).status_code == 400


def test_resume_invalid_edit_is_400(client, fake):
    def boom(fid, edits=None): raise ProxyError("Invalid edit: bad url")
    fake.resume = boom
    r = client.post("/api/flows/known/resume", json={"edits": {"url": "x"}})
    assert r.status_code == 400 and "Invalid edit" in r.get_json()["error"]
