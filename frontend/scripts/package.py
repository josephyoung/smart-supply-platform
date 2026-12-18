"""把三份独立的前端 build 输出打包，保留各自的入口根目录。"""

from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist"
APPS = {
    "customer-h5": ("customer/dist/h5", "index.html"),
    "customer-weapp": ("customer/dist/weapp", "project.config.json"),
    "admin-web": ("admin/dist", "index.html"),
}


def package(name, source, entry):
    folder = ROOT / source
    if not (folder / entry).is_file():
        raise SystemExit(f"缺少 {source}/{entry}，请先运行 npm run verify")
    artifact = OUTPUT / f"{name}.zip"
    with ZipFile(artifact, "w") as archive:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if path.is_symlink() or any(s.startswith(".") for s in relative.parts):
                continue
            if not path.is_file() or path.name.endswith(
                (".private.config.json", ".map")
            ):
                continue
            info = ZipInfo(relative.as_posix())
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())
    with ZipFile(artifact) as archive:
        if entry not in archive.namelist() or archive.testzip():
            raise SystemExit(f"{name} 压缩包校验失败")
    print(f"{artifact.name}  {artifact.stat().st_size} 字节")
    return sha256(artifact.read_bytes()).hexdigest() + "  " + artifact.name + "\n"


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    checksums = "".join(package(name, *params) for name, params in APPS.items())
    (OUTPUT / "SHA256SUMS").write_text(checksums, encoding="utf-8", newline="\n")
