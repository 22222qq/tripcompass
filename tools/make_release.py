# -*- coding: utf-8 -*-
"""
打包源码交付 zip：只收运行必需与文档，排除密钥、个人存档、虚拟环境与构建产物。

用法：
    .venv\\Scripts\\python.exe tools\\make_release.py
产物：
    dist/行程罗盘-源码交付.zip
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
OUT = os.path.join(DIST, "行程罗盘-源码交付.zip")

EXCLUDE_DIRS = {
    ".git", ".venv", "__pycache__", ".idea", ".pytest_cache", ".vscode",
    "dist", "outbox", "data/plans", "data/collab", "docs/static", "docs/demo",
    "android/app/build", "android/build", "android/.gradle", "android/.idea",
    "eval",
}
EXCLUDE_FILES = {
    ".env", "data/tunnel_state.txt", "data/user_prefs.json", "data/supervise.log",
    "data/supervise.log.1", "data/supervise.out", "docs/manifest.webmanifest",
    "android/local.properties", "geo_cache.json.tmp",
}
EXCLUDE_EXT = (".pyc", ".pyo", ".apk", ".zip", ".tmp", ".log", ".out", ".db")


def skipped(rel):
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    for i in range(1, len(parts)):
        if "/".join(parts[:i]) in EXCLUDE_DIRS:
            return True
    if parts[0] in EXCLUDE_DIRS:
        return True
    if rel in EXCLUDE_FILES or parts[-1] in EXCLUDE_FILES:
        return True
    return rel.lower().endswith(EXCLUDE_EXT)


def main():
    os.makedirs(DIST, exist_ok=True)
    if os.path.exists(OUT):
        os.remove(OUT)
    count, total = 0, 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if not skipped(
                os.path.relpath(os.path.join(base, d), ROOT))]
            for fn in files:
                full = os.path.join(base, fn)
                rel = os.path.relpath(full, ROOT)
                if skipped(rel):
                    continue
                if rel.replace("\\", "/").endswith(".sh"):
                    # 让 macOS / Linux 解压后 run.sh 直接可执行
                    info = zipfile.ZipInfo.from_file(full, os.path.join("tripcompass", rel))
                    info.external_attr = 0o100755 << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with open(full, "rb") as fh:
                        zf.writestr(info, fh.read())
                else:
                    zf.write(full, os.path.join("tripcompass", rel))
                count += 1
                total += os.path.getsize(full)
    print(f"已生成 {OUT}")
    print(f"文件数 {count}，原始大小 {total / 1024 / 1024:.1f} MB，"
          f"压缩后 {os.path.getsize(OUT) / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
