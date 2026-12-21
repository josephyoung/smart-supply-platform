"""测试站专用入口。工作目录为已安装依赖的 agent-backend。"""

import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit


def required(name):
    value = os.environ.get(name, "")
    if not value.strip():
        raise SystemExit(f"缺少测试配置 {name}")
    return value


def main():
    if os.getenv("SUPPLY_ENV") != "test" or os.getenv("SUPPLY_MOCK_AUTH") != "true":
        raise SystemExit("拒绝启动。仅允许 SUPPLY_ENV=test 且 SUPPLY_MOCK_AUTH=true")
    required("SUPPLY_DSN")
    username = required("SUPPLY_MOCK_USERNAME")
    password = required("SUPPLY_MOCK_PASSWORD")
    origin = required("SUPPLY_MOCK_ORIGIN")
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or origin != f"https://{url.netloc}" or url.hostname.endswith(".invalid")):
        raise SystemExit("SUPPLY_MOCK_ORIGIN 应为测试站 HTTPS 地址，不含路径或末尾斜杠")
    if username != username.strip() or len(username) > 128 or len(password) > 512:
        raise SystemExit("请检查测试账号首尾空格及账号、密码长度")

    import uvicorn

    # 允许从仓库或独立测试部署包运行。
    here = Path(__file__).resolve().parent
    if not (here / "admin_auth.py").is_file():
        sys.path.insert(0, str(here.parents[1] / "mocks"))
    from admin_auth import mock_auth

    sys.path.insert(0, str(Path.cwd()))
    from app.main import app

    token = secrets.token_urlsafe(32)
    os.environ["SUPPLY_ADMIN_TOKEN"] = token
    wrapped = mock_auth(app, username, password, token, test_origin=origin)
    uvicorn.run(
        wrapped, host="127.0.0.1", port=int(os.getenv("SUPPLY_MOCK_PORT", "8012")),
        proxy_headers=True, forwarded_allow_ips="127.0.0.1", workers=1,
    )


if __name__ == "__main__":
    main()
