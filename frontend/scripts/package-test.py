"""显式生成测试部署包，仅包含测试入口和配置模板。"""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
test = root / "deploy/test"
files = [
    test / "start.py",
    test / "supply-test-api.service",
    test / "test-auth.env.example",
    test / "nginx.conf.example",
    test / "supply-console.conf",
    test / "README.md",
    root / "mocks/admin_auth.py",
    root / "deploy/locations.conf",
]
output = root / "dist-test/supply-test.zip"
output.parent.mkdir(exist_ok=True)
with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
    for path in files:
        archive.write(path, path.name)
print(output)
