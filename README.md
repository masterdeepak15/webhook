# 🪝 Webhook Debugger — Flask API

A lightweight yet powerful **Webhook Debugger & Third-Party Integration API Testing Tool**.

Designed for developers to capture, inspect, and debug incoming HTTP requests from external services like Stripe, GitHub, payment gateways, CRMs, and other integrations — all in real time.

---

## ✨ Features

- ✅ Catch **ALL paths** (`/anything/you/want`)
- 📡 Supports all HTTP methods:
  - GET, POST, PUT, DELETE, PATCH, OPTIONS, HEAD
- 📜 Live request list (auto-refresh)
- 🔍 Detailed request inspector:
  - Headers
  - Query params
  - JSON body
  - Raw body
  - Form data & files
  - Cookies
- 🧠 Smart JSON highlighting
- 🧾 Copy-to-clipboard buttons
- ♻️ Clear all logs instantly
- ⚡ Always returns **200 OK** (perfect for webhook testing)

---
## Screenshot 

<img width="1916" height="861" alt="image" src="https://github.com/user-attachments/assets/567c6b2d-c768-43ec-b8ae-cc73fd04ebcc" />

---

## 🚀 Installation

```bash
pip install -r requirements.txt
```

(`mitmproxy` is only needed for the Proxy feature; webhook mode works with just `flask`.)

---

## ▶️ Run the App

```bash
python webhook_debugger.py
```

---

## 🌐 Open Dashboard

```
http://localhost:5000/
```

---

## 📡 Send Test Webhooks

Send requests to **any path**:

```bash
curl -X POST http://localhost:5000/anything/you/want \
     -H "Content-Type: application/json" \
     -d '{"hi":1}'
```

Example endpoints:

```
/stripe/events
/github/push
/test
/abc/xyz
```

---

## 🖥️ UI Overview

### Left Panel
- Live list of incoming requests
- Auto-refreshes every 2.5 seconds
- Filter by method, path, or IP

### Right Panel
- Full request details (does NOT auto-refresh)
- Tabs include:
  - Overview
  - Headers
  - Query Params
  - Body
  - Form / Files
  - Cookies
  - Raw JSON

---

## 📦 API Endpoints

| Endpoint            | Method | Description                  |
|--------------------|--------|------------------------------|
| `/`                | GET    | Web UI dashboard             |
| `/api/requests`    | GET    | Captured webhook requests    |
| `/api/flows?source=webhook\|proxy` | GET | Flows (request + response) |
| `/api/clear`       | POST   | Clear logs (`{"source":"webhook"\|"proxy"}`) |
| `/api/proxy`       | GET/POST | Proxy status / start, stop, targets, intercept hosts |
| `/api/proxy/ca`    | GET    | Download the proxy CA certificate |
| `/api/flows/<id>/resume` · `/drop` | POST | Forward (with optional `edits`) or drop an intercepted flow |
| `/<any_path>`      | ALL    | Capture incoming webhook     |

---

## ⚙️ Configuration

```python
MAX_FLOWS = 200   # flows.py - per store (webhook and proxy are separate)
```

- Limits stored requests in memory (FIFO queue)

---

## 🛰 Proxy mode (Burp-style capture)

Open the **Proxy** tab to watch real traffic between a client and other servers, with the
request and response side by side.

1. Add one or more **targets** (`api.example.com`, `*.stripe.com`). With no targets nothing is recorded.
2. Switch **Capture** on (default `127.0.0.1:8080`, loopback only).
3. Point the client's HTTP/HTTPS proxy at `127.0.0.1:8080`.
4. For HTTPS, download the **CA certificate** from the Proxy bar and trust it on the client
   (Windows: import into *Trusted Root Certification Authorities*; `curl --cacert webhook-debugger-ca.pem`).
   The CA is generated into `./.proxy-ca/` (git-ignored). Hosts that are not targets are tunnelled untouched.
5. Filter by **HTTP / HTTPS / WebSocket**. WebSocket flows list each frame.
6. Tick **intercept** on a target to pause its requests and responses; edit, then Forward or Drop
   (auto-forwards unchanged after 60 s). Off by default; WebSocket frames are never paused.

Limits: in-memory only, bodies shown up to 1 MB (decoded copy; forwarded bytes are never altered),
no auth - keep it on localhost.

---

## 🧪 Use Cases

- Debug webhook integrations (Stripe, GitHub, etc.)
- Inspect incoming HTTP requests
- Test APIs locally
- Validate payload structure

---

## 📸 Example Output

When a request is received:

```json
{
  "status": "captured",
  "request_id": "a1b2c3d4",
  "message": "Received. Open http://localhost:5000 to inspect."
}
```

---

## ⚠️ Notes

- Data is stored **in memory only** (not persistent)
- Not recommended for production use
- Designed for **local debugging & development**

---

## 🧠 Future Ideas

- Save logs to file / database
- Export requests
- Webhook replay feature
- Auth protection
- Dark/light theme toggle

---

## 🪝 Author

Built for developers who want a **fast, no-BS webhook inspector**.

---

## ⭐ Support

If you like this project, consider giving it a ⭐ on GitHub!
