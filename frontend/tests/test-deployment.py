"""验收独立测试包和 /supply/console/ 代理。只读已迁移的本机测试库。"""

import http.client
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BACK = ROOT.parent / "agent-backend"
HOST = "127.0.0.1"


def port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def wait_for(process, number):
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError(f"服务启动失败 {number}")
        try:
            with socket.create_connection((HOST, number), timeout=0.2):
                return
        except ConnectionRefusedError:
            time.sleep(0.1)
    raise RuntimeError(f"服务未就绪 {number}")


def verify(site):
    with ZipFile(ROOT / "dist-test/supply-test.zip") as archive:
        archive.extractall(site)
    shutil.copytree(ROOT / "dist-test/console", site / "www/supply/console")
    web, api = port(), port()
    origin = f"https://{HOST}:{web}"
    password = secrets.token_urlsafe(24)
    env = dict(
        os.environ, SUPPLY_ENV="test", SUPPLY_MOCK_AUTH="true",
        SUPPLY_MOCK_USERNAME="test", SUPPLY_MOCK_PASSWORD=password,
        SUPPLY_MOCK_PORT=str(api), SUPPLY_MOCK_ORIGIN=origin,
        SUPPLY_DSN=os.environ["SUPPLY_TEST_DSN"],
    )
    command = [sys.executable, str(site / "start.py")]
    for key, value in (
        ("SUPPLY_ENV", "production"), ("SUPPLY_MOCK_AUTH", "false"),
        ("SUPPLY_MOCK_PASSWORD", ""), ("SUPPLY_MOCK_USERNAME", ""),
        ("SUPPLY_MOCK_ORIGIN", "http://localhost"), ("SUPPLY_DSN", ""),
    ):
        bad = subprocess.run(command, cwd=BACK, env={**env, key: value}, timeout=5, capture_output=True)
        assert bad.returncode == 1 and key.encode() in bad.stderr, key

    subprocess.run(
        ["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
         "-subj", "/CN=localhost", "-addext", f"subjectAltName=IP:{HOST}",
         "-keyout", "key.pem", "-out", "cert.pem"],
        cwd=site, check=True, capture_output=True,
    )
    locations = (site / "supply-console.conf").read_text().replace(
        "127.0.0.1:8012", f"{HOST}:{api}"
    ).replace("/srv/supply/www", str(site / "www"))
    (site / "nginx.conf").write_text(f"""
        pid nginx.pid;
        error_log stderr warn;
        events {{}}
        http {{
            access_log off;
            client_body_temp_path body;
            proxy_temp_path proxy;
            fastcgi_temp_path fastcgi;
            scgi_temp_path scgi;
            uwsgi_temp_path uwsgi;
            types {{ text/html html; text/javascript js; text/css css; }}
            server {{
                listen {HOST}:{web} ssl;
                ssl_certificate cert.pem;
                ssl_certificate_key key.pem;
                location / {{ return 404; }}
                {locations}
            }}
        }}
    """)
    context = ssl.create_default_context(cafile=str(site / "cert.pem"))

    def request(path, status=200, method="GET", cookie="", body=None, host=None):
        conn = http.client.HTTPSConnection(HOST, web, context=context, timeout=10)
        headers = {"X-Requested-With": "SupplyConsole", "Cookie": cookie,
                   "Content-Type": "application/json", "Origin": origin}
        if host:
            headers["Host"] = host
            headers["Origin"] = "https://" + host
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        assert response.status == status, (path, response.status)
        if method == "POST" and status == 204:
            value = response.getheader("Set-Cookie")
            assert "Path=/supply/console/api/" in value and "Secure" in value
            return value.split(";")[0]
        return data

    nginx = ["nginx", "-p", str(site) + "/", "-c", "nginx.conf", "-e", "stderr"]
    subprocess.run(nginx + ["-t"], check=True)
    processes = []
    try:
        processes.append(subprocess.Popen(command, cwd=BACK, env=env))
        wait_for(processes[-1], api)
        processes.append(subprocess.Popen(nginx + ["-g", "daemon off;"]))
        wait_for(processes[-1], web)
        base = "/supply/console/api"
        session = base + "/session"
        products = base + "/admin/products"
        assert b"/supply/console/static/" in request("/supply/console/")
        request("/session", 404)
        request(products, 401)
        request(session, 403, host="other.example")
        request(session, 401)
        body = json.dumps({"username": "test", "password": password})
        cookie = request(session, 204, "POST", body=body)
        assert json.loads(request(session, cookie=cookie)) == {"username": "test"}
        assert "items" in json.loads(request(products, cookie=cookie))
        request(session, 204, "DELETE", cookie)
        request(products, 401, cookie=cookie)
        print("测试部署包、启动保护、共享站点路由、登录、商品列表和退出通过")
    finally:
        for process in reversed(processes):
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
