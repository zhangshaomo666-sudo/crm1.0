"""Operator CLI for issuing or revoking a CRM demo switch token."""

import argparse
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from dotenv import dotenv_values


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数无效，请查看 --help\n")


def parser():
    result = Parser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue", help="签发短时令牌")
    issue.add_argument("--target", required=True)
    issue.add_argument("--reason", required=True)
    issue.add_argument("--ttl", type=int, choices=range(1, 61), metavar="1..60", help="分钟；省略时沿用服务端默认值")
    revoke = commands.add_parser("revoke", help="吊销已有令牌")
    selector = revoke.add_mutually_exclusive_group(required=True)
    selector.add_argument("--token-id")
    selector.add_argument("--token")
    return result


def configuration():
    pin = os.getenv("DEMO_SWITCH_PIN")
    base = os.getenv("CRM_API_BASE_URL")
    if pin is None or base is None:
        local = dotenv_values(Path(__file__).resolve().parents[1] / "backend/.env", interpolate=False)
        if pin is None:
            pin = local.get("DEMO_SWITCH_PIN")
        if base is None:
            base = local.get("CRM_API_BASE_URL")
    if not pin or not pin.strip() or any(ord(char) < 32 or ord(char) > 126 for char in pin):
        raise ValueError("未配置有效的 DEMO_SWITCH_PIN")
    base = (base or "http://127.0.0.1:8000").strip().rstrip("/")
    parts = urlsplit(base)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.port == 0
            or parts.username is not None or parts.password is not None or parts.query or parts.fragment
            or any(ord(char) < 33 for char in base)):
        raise ValueError("CRM_API_BASE_URL 必须是有效的 HTTP(S) 后端地址")
    return base, pin


def request_token(args, base, pin):
    path = "/api/demo/switch-tokens"
    if args.command == "issue":
        body = {"target_user_id": args.target, "reason": args.reason}
        if args.ttl is not None:
            body["ttl_minutes"] = args.ttl
        expected_status = 201
        fields = ("token", "token_id", "target_user_id", "expires_at")
    else:
        path += "/revoke"
        body = {"token_id": args.token_id} if args.token_id is not None else {"token": args.token}
        expected_status = 200
        fields = ("token_id", "revoked_at")
    request = Request(base + path, method="POST", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json", "X-Demo-Switch-Pin": pin})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        if response.status != expected_status:
            raise ValueError("后端未确认操作")
        payload = json.loads(response.read(65536))
    if not isinstance(payload, dict) or any(not isinstance(payload.get(field), str) or not payload[field] for field in fields):
        raise ValueError("后端未返回有效的令牌结果")
    if any(payload[field] == pin for field in fields):
        raise ValueError("后端返回了无效的令牌结果")
    return {field: payload[field] for field in fields}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        base, pin = configuration()
    except (ValueError, OSError, UnicodeError):
        print("配置无效，请核对 DEMO_SWITCH_PIN 与 CRM_API_BASE_URL", file=sys.stderr)
        return 1
    try:
        result = request_token(args, base, pin)
    except HTTPError as exc:
        print(f"令牌操作失败（HTTP {exc.code}）", file=sys.stderr)
        return 1
    except (URLError, ValueError, OSError, HTTPException):
        print("令牌操作结果未确认，请核对服务与审计日志", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
