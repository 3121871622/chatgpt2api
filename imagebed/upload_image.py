#!/usr/bin/env python3
"""把单张图片上传到自建图床，或把目录里的图片批量搬过去。

仅用标准库，可在运营机/任何 Python 3 环境直接跑。

用法：
    # 单张上传
    python3 upload_image.py --endpoint https://img.example.com/api.php?action=upload \
        --token 你的token --file ./test.png

    # 上传并只打印 URL（方便脚本调用）
    python3 upload_image.py ... --print-url

    # 把目录里最近 50 张图片搬到图床（测试/迁移用）
    python3 upload_image.py ... --dir ./data/images --limit 50
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid


def upload(endpoint: str, token: str, path: str, timeout: int = 120) -> dict:
    with open(path, "rb") as fh:
        payload = fh.read()
    if not payload:
        raise SystemExit(f"空文件：{path}")

    boundary = "----imgbed" + uuid.uuid4().hex
    filename = os.path.basename(path)
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"

    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += (
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode()
    body += payload
    body += f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        endpoint,
        data=bytes(body),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "X-Api-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"HTTP {exc.code}: {exc.read()[:400]!r}") from exc
    data = json.loads(raw)
    if data.get("code") != 0:
        raise SystemExit(f"上传失败：{data}")
    return data["data"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True, help="https://img.example.com/api.php?action=upload")
    ap.add_argument("--token", required=True, help="config.php 里的 IMAGE_BED_TOKEN")
    ap.add_argument("--file", help="单张图片路径")
    ap.add_argument("--dir", help="批量：图片目录")
    ap.add_argument("--limit", type=int, default=20, help="批量时最多处理多少张")
    ap.add_argument("--print-url", action="store_true", help="只输出图片 URL")
    args = ap.parse_args()

    if args.file:
        info = upload(args.endpoint, args.token, args.file)
        if args.print_url:
            print(info["url"])
        else:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    if args.dir:
        names = sorted(
            (n for n in os.listdir(args.dir) if n.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))),
            key=lambda n: os.path.getmtime(os.path.join(args.dir, n)),
            reverse=True,
        )[: max(1, args.limit)]
        ok = 0
        for name in names:
            path = os.path.join(args.dir, name)
            try:
                info = upload(args.endpoint, args.token, path)
                ok += 1
                print(f"OK  {name} -> {info['url']}")
            except SystemExit as exc:
                print(f"ERR {name}: {exc}", file=sys.stderr)
        print(f"完成：{ok}/{len(names)}")
        return

    raise SystemExit("请输入 --file 或 --dir")


if __name__ == "__main__":
    main()
