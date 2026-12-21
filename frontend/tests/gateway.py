"""用临时 HTTPS 站点和受控上游验证解压后的 Web 产物及 Nginx 转发规则。"""

import http.client
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from zipfile import ZipFile

import uvicorn
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mocks.admin_auth import mock_auth

HOST = "127.0.0.1"
PASSWORD = secrets.token_urlsafe(24)
BEARER = "Bearer " + secrets.token_urlsafe(24)


async def upstream(scope, receive, send):
    req = Request(scope, receive)
    expected = BEARER if req.url.path.startswith("/admin/") else None
    if req.headers.get("authorization") != expected or req.headers.get("cookie"):
        response = Response(status_code=403)
    elif req.method == "DELETE" and await req.body() != DRAFT:
        response = Response(status_code=400)
    elif req.url.path == "/health/ready":
        response = JSONResponse({"status": "ready", "revision": "test"})
    else:
        response = JSONResponse({"items": [], "total": 0})
    await response(scope, receive, send)


async def api(scope, receive, send):
    if "authorization" in Request(scope).headers:
        return await Response(status_code=403)(scope, receive, send)
    await authenticated(scope, receive, send)


DRAFT = '{"section":"intro","markdown":"图片引用"}'.encode()


def verify(site, port):
    context = ssl.create_default_context(cafile=str(site / "cert.pem"))
    origin = f"https://{HOST}:{port}"

    def request(path, status=200, headers=None, body=None, method="GET"):
        conn = http.client.HTTPSConnection(HOST, port, context=context, timeout=5)
        conn.request(method, path, body, headers or {})
        res = conn.getresponse()
        data = res.read()
        conn.close()
        assert res.status == status, (path, status, res.status)
        assert not res.getheader("X-Supply-Authorization")
        assert BEARER.encode() not in data
        if method == "POST" and status == 204:
            cookie = res.getheader("Set-Cookie")
            assert {"httponly", "samesite=strict", "secure"} <= set(cookie.lower().split("; "))
            return cookie.split(";")[0]
        return data

    for prefix in ("/", "/console/"):
        html = request(prefix).decode()
        scripts = re.findall(r'src="([^"]+\.js)"', html)
        assert scripts
        for script in scripts:
            assert script.startswith(prefix + "static/")
            assert request(script)
    session = {
        "X-Requested-With": "SupplyConsole",
        "Authorization": "Bearer browser",
    }
    login = {**session, "Origin": origin, "Content-Type": "application/json"}
    request("/session", 401, session)
    request("/session", 403, session, b"{}", "POST")
    request("/session", 422, login, b"{}", "POST")
    request("/session", 401, login, b'{"username":"test","password":"wrong"}', "POST")
    body = json.dumps({"username": "test", "password": PASSWORD}).encode()
    session["Cookie"] = request("/session", 204, login, body, "POST")
    assert json.loads(request("/session", 200, session)) == {"username": "test"}
    for path in ("/health/ready", "/assets/test.webp", "/v1/services", "/media/id"):
        request(path, headers=session)
    request("/admin/products", 403)
    request("/admin/products", 401, {"X-Requested-With": "SupplyConsole"})
    request("/admin/products", headers=session)
    request("/admin/products", 403, {**session, "Origin": "https://untrusted.example"})
    request("/admin/media/id", 403, session, DRAFT, "DELETE")
    request(
        "/admin/media/id",
        200,
        {**session, "Origin": origin, "Content-Type": "application/json"},
        DRAFT,
        "DELETE",
    )
    request("/session", 204, {**session, "Origin": origin}, method="DELETE")
    request("/admin/products", 401, session)
    request("/session", 204, login, method="DELETE")


def run(site, api_port):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    for name, folder in (("customer-h5", "www"), ("admin-web", "www/console")):
        with ZipFile(ROOT / "dist" / (name + ".zip")) as archive:
            archive.extractall(site / folder)
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            "key.pem",
            "-out",
            "cert.pem",
        ],
        cwd=site,
        check=True,
        capture_output=True,
    )
    (site / "nginx.conf").write_text(
        f"""
        pid nginx.pid;
        error_log stderr warn;
        events {{}}
        http {{
            access_log off;
            client_body_temp_path body;
            proxy_temp_path proxy;
            fastcgi_temp_path fcgi;
            scgi_temp_path scgi;
            uwsgi_temp_path uwsgi;
            upstream supply_api {{ server {HOST}:{api_port}; }}
            server {{
                listen {HOST}:{port} ssl;
                server_name {HOST};
                ssl_certificate cert.pem;
                ssl_certificate_key key.pem;
                root "{site}/www";
                include "{ROOT}/deploy/locations.conf";
            }}
        }}
    """,
        encoding="utf-8",
    )
    command = ["nginx", "-p", str(site) + "/", "-c", "nginx.conf", "-e", "stderr"]
    subprocess.run(command + ["-t"], check=True)
    process = subprocess.Popen(command + ["-g", "daemon off;"])
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("Nginx 启动失败")
            try:
                with socket.create_connection((HOST, port), timeout=0.2):
                    break
            except ConnectionRefusedError:
                time.sleep(0.05)
        verify(site, port)
        print("HTTPS 站点、登录校验、来源校验、令牌隔离、公开路由和 DELETE 请求体通过")
    finally:
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    browser_test = "--browser" in sys.argv
    if browser_test:
        PASSWORD = os.environ["SUPPLY_MOCK_PASSWORD"]
    authenticated = mock_auth(upstream, "test", PASSWORD, BEARER.removeprefix("Bearer "))
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(api, lifespan="off", log_level="warning")
        server = uvicorn.Server(config)
        if browser_test:
            print(port, flush=True)
            server.run(sockets=[sock])
        else:
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                with tempfile.TemporaryDirectory() as temp:
                    run(Path(temp), port)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
