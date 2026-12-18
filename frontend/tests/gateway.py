"""用临时 HTTPS 站点和受控上游验证解压后的 Web 产物及 Nginx 转发规则。"""

import http.client
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
BEARER = "Bearer " + secrets.token_urlsafe(24)


class TestUpstream(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/verify":
            allowed = self.headers.get(
                "Cookie"
            ) == "session=local" and not self.headers.get("Authorization")
            self.send_response(204 if allowed else 401)
            if allowed:
                self.send_header("X-Supply-Authorization", BEARER)
        else:
            expected = BEARER if self.path.startswith("/admin/") else None
            allowed = self.headers.get(
                "Authorization"
            ) == expected and not self.headers.get("Cookie")
            self.send_response(200 if allowed else 403)
        self.end_headers()

    def do_DELETE(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if body == DRAFT:
            self.do_GET()
        else:
            self.send_error(400, "Missing DELETE body")

    def log_message(self, *args):
        pass


DRAFT = '{"section":"intro","markdown":"图片引用"}'.encode()


def verify(site, port):
    context = ssl.create_default_context(cafile=str(site / "cert.pem"))
    origin = f"https://{HOST}:{port}"

    def request(path, status=200, headers=None, body=None):
        conn = http.client.HTTPSConnection(HOST, port, context=context, timeout=5)
        conn.request("DELETE" if body else "GET", path, body, headers or {})
        res = conn.getresponse()
        data = res.read()
        conn.close()
        assert res.status == status, (path, status, res.status)
        assert not res.getheader("X-Supply-Authorization")
        assert BEARER.encode() not in data
        return data

    for prefix in ("/", "/console/"):
        html = request(prefix).decode()
        scripts = re.findall(r'src="([^"]+\.js)"', html)
        assert scripts
        for script in scripts:
            assert script.startswith(prefix + "static/")
            assert request(script)
    session = {
        "Cookie": "session=local",
        "X-Requested-With": "SupplyConsole",
        "Authorization": "Bearer browser",
    }
    for path in ("/health/ready", "/assets/test.webp", "/v1/services", "/media/id"):
        request(path, headers=session)
    request("/_supply_verify", 404)
    request("/admin/products", 403)
    request("/admin/products", 401, {"X-Requested-With": "SupplyConsole"})
    request("/admin/products", headers=session)
    request("/admin/products", 403, {**session, "Origin": "https://untrusted.example"})
    request("/admin/media/id", 403, session, DRAFT)
    request(
        "/admin/media/id",
        200,
        {**session, "Origin": origin, "Content-Type": "application/json"},
        DRAFT,
    )


def run(site, upstream):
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
            upstream supply_api {{ server {HOST}:{upstream.server_port}; }}
            upstream supply_session {{ server {HOST}:{upstream.server_port}; }}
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
    with (
        tempfile.TemporaryDirectory() as temp,
        ThreadingHTTPServer((HOST, 0), TestUpstream) as api,
    ):
        threading.Thread(target=api.serve_forever, daemon=True).start()
        try:
            run(Path(temp), api)
        finally:
            api.shutdown()
