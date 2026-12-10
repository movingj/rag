"""校验 vercel.json 里的 services / rewrites 是否自洽。

部署到 Vercel 后接口 404，最常见的原因就是 rewrite 指向了一个不存在的
service 名（例如 services 里叫 `api`，rewrites 里写成了 `app`）。
Vercel 不会在构建时报这个错，只在请求时返回 404，很难查。

用法：
    .venv/bin/python scripts/check_vercel.py
    .venv/bin/python scripts/check_vercel.py --file path/to/vercel.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT_BASE = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 vercel.json 的 services / rewrites")
    parser.add_argument("--file", help="vercel.json 路径，默认为项目根目录下的")
    args = parser.parse_args()

    path = Path(args.file).resolve() if args.file else DEFAULT_BASE / "vercel.json"
    base = path.parent

    if not path.exists():
        print(f"未找到 {path}")
        return 1

    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"vercel.json 不是合法 JSON: {e}")
        return 1

    services: dict = cfg.get("services") or {}
    rewrites: list = cfg.get("rewrites") or []

    print(f"services: {', '.join(services) or '(未定义)'}")
    print(f"rewrites: {len(rewrites)} 条")

    errors: list[str] = []

    if not services:
        errors.append("没有定义 services，rewrites 里的 service 目标将全部无效")

    # 每个 service 的 root 目录是否存在
    for name, spec in services.items():
        root = (spec or {}).get("root", ".")
        target = (base / root).resolve()
        ok = target.is_dir()
        print(f"  [{name}] root={root!r} -> {'存在' if ok else '不存在'}")
        if not ok:
            errors.append(f"service `{name}` 的 root 目录不存在: {root}")

    # 每个 rewrite 的 destination.service 必须真实存在
    for i, rule in enumerate(rewrites, 1):
        src = rule.get("source", "?")
        dest = rule.get("destination")
        if isinstance(dest, dict) and "service" in dest:
            name = dest["service"]
            if name not in services:
                print(f"  rewrite #{i} {src} -> service `{name}`  ✗ 未定义")
                errors.append(
                    f"rewrite #{i} ({src}) 指向不存在的 service `{name}`；"
                    f"已定义的有: {', '.join(services) or '无'}"
                )
            else:
                print(f"  rewrite #{i} {src} -> service `{name}`  ok")

    # 后端入口能否导入
    api_spec = services.get("api") or {}
    entry = api_spec.get("entrypoint")
    if entry:
        print(f"api entrypoint: {entry}")
        try:
            sys.path.insert(0, str(base))
            module, _, attr = entry.partition(":")
            mod = __import__(module, fromlist=["__name__"])
            if attr and not hasattr(mod, attr):
                errors.append(f"entrypoint `{entry}` 里没有 `{attr}` 属性")
            else:
                print("  entrypoint 可导入 ok")
        except Exception as e:  # noqa: BLE001
            errors.append(f"entrypoint `{entry}` 导入失败: {e}")

    print()
    if errors:
        print("发现问题：")
        for e in errors:
            print(f"  ✗ {e}")
        return 1

    print("vercel.json 配置自洽 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
