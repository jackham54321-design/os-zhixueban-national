"""Import, review and run a local private tutor. No production login or DB required."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path
from threading import Lock
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend/src"))
from os_agent_system.course_kit.author import (
    Unit,
    digest,
    extract,
    load,
    save,
    sections,
    validate,
)
from os_agent_system.course_kit.classroom import Classroom
from os_agent_system.course_kit.server import application
from pydantic import ValidationError


def provider(limit: int, *, with_critic: bool = False) -> Any:
    from os_agent_system.core.config import Settings
    from os_agent_system.modules.ai.gateway import ModelRequest
    from os_agent_system.modules.ai.qwen import QwenModelGateway, route_qwen_request

    settings = Settings(
        _env_file=None,
        global_qa_enabled=True,
        global_qa_max_output_tokens=3000 if with_critic else 2400,
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
        global_qa_fast_model="qwen3.8-flash",
    )
    if route_qwen_request(settings, "global_course_qa").model_name != "qwen3.8-flash":
        raise ValueError("模型配置有误")
    gateway = QwenModelGateway(settings)
    critic = QwenModelGateway(settings.model_copy(update={
        "global_qa_fast_model":"deepseek-v4.1-flash-1017"
    })) if with_critic else None
    lock = Lock()

    def generate(prompt: str, *, review: bool = False) -> str:
        nonlocal limit
        with lock:
            if limit < 1:
                raise ValueError("本次请求额度已用完")
            limit -= 1
            try:
                selected = critic if review and critic is not None else gateway
                result = selected.generate(
                    ModelRequest("global_course_qa", "studio-1", prompt)
                )
            except (RuntimeError, ValueError, OSError):
                limit = 0
                raise RuntimeError("模型请求异常，本次停止调用") from None
            print("剩余请求次数", limit, flush=True)
            return result.text

    if with_critic:
        return generate, lambda text: generate(text, review=True)
    return generate


def build(rows: list[dict[str, str]], out: Path, generate: Any) -> None:
    if out.exists():
        raise ValueError("请指定新的文件名")
    titles = [r["course"] + " / " + r["title"] for r in rows]
    if not rows or len(rows) > 100 or len(set(titles)) != len(rows):
        raise ValueError("需要 1 至 100 节不重名的资料")
    cache = out.with_suffix(".parts")
    cache.mkdir(exist_ok=True, mode=0o700)
    accepted = []
    for i, row in enumerate(rows):
        print(i + 1, len(rows), titles[i], flush=True)
        key = hashlib.sha256(
            json.dumps([row, titles], sort_keys=True).encode()
        ).hexdigest()
        path = cache / (key + ".json")
        if path.exists():
            unit = Unit.model_validate_json(path.read_text("utf8"))
            if any(getattr(unit, k) != v for k, v in row.items()):
                raise ValueError("已存片段与输入不符")
        else:
            try:
                unit = extract(row, titles, generate)
            except ValueError:
                print("结构或引文未通过，未导入。重新运行时只请求缺失的片段。")
                continue
            with path.open("x", encoding="utf8") as f:
                f.write(unit.model_dump_json(indent=2))
        accepted.append(unit)
    if len(accepted) != len(rows):
        raise ValueError("未生成完整草稿，请检查资料与失败提示")
    save(out, accepted)
    validate(accepted)


def main() -> None:
    parser = argparse.ArgumentParser(description="本地私人教师")
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("build")
    create.add_argument(
        "--source", nargs=2, metavar=("课程", "文件"), action="append", required=True
    )
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--live-calls", type=int, required=True)
    for action in ["review", "approve", "serve"]:
        sub = actions.add_parser(action)
        sub.add_argument("pack", type=Path)
        if action == "approve":
            sub.add_argument("--reviewed", required=True)
            sub.add_argument("--out", type=Path, required=True)
        if action == "serve":
            sub.add_argument("--port", type=int, default=4416)
            sub.add_argument(
                "--state", type=Path, default=ROOT / ".cache/course-studio"
            )
            sub.add_argument("--live-calls", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= getattr(args, "live_calls", 0) <= 100:
        parser.error("每次启动最多 100 次请求")
    os.umask(0o077)
    if args.action == "build":
        rows = [
            row for course, path in args.source for row in sections(course, Path(path))
        ]
        if not args.live_calls:
            parser.error("从原始资料建课需显式设置 --live-calls")
        build(rows, args.out, provider(args.live_calls))
    elif args.action == "review":
        units = load(args.pack, approved=False)
        for u in units:
            print(u.key, u.source, u.body, sep="\n")
            print(
                "引文",
                u.quote,
                "\n关键词",
                u.terms,
                "\n先修",
                u.requires,
                "\n实验",
                u.lab,
            )
            print("误区", u.misconception, "\n纠正", u.correction)
            for name, card in zip(
                ("诊断", "基础", "进阶", "隔日"),
                (u.diagnose, u.foundation, u.stretch, u.recall),
                strict=True,
            ):
                print(
                    name,
                    card[0],
                    "\n正确项",
                    card[1],
                    "\n干扰项",
                    card[2],
                    "\n依据",
                    card[3],
                )
        print("逐节确认无误后可使用审核摘要", digest(units))
    elif args.action == "approve":
        units = load(args.pack, approved=False)
        if digest(units) != args.reviewed:
            raise ValueError("审核后有改动，请重新检查")
        save(args.out, units, approved=True)
    else:
        import uvicorn

        units = load(args.pack)
        args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = args.state / "local.key"
        if not key.exists():
            with key.open("xb") as f:
                f.write(secrets.token_bytes(32))
        room = Classroom(
            units,
            args.state / "learning.sqlite3",
            provider(args.live_calls) if args.live_calls else None,
        )
        uvicorn.run(
            application(room, key.read_bytes()),
            host="127.0.0.1",
            port=args.port,
            access_log=False,
            proxy_headers=False,
        )


if __name__ == "__main__":
    try:
        main()
    except ValidationError as e:
        sys.exit("请检查课程或模型配置字段 " + str([x["loc"] for x in e.errors()]))
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(str(e))
