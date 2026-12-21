"""Installed Math provider, v1. Pure kernels stay in their existing modules.

This is a compute-only service: no job scheduling, peer storage, trading,
or scientific-result publication. Run with python -I -m math_backtest.provider.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
from math import isfinite
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
from threading import Timer
from time import monotonic
from uuid import uuid4

PROTOCOL = "math.provider.v1"
MAX_BODY = 1 << 20
MAX_RESPONSE = 1 << 20
MAX_DEPTH = 32
MAX_NODES = 200000
REQUEST_SECONDS = 10.0
RESPONSE_RESERVE = 0.5
ROUTES = {
    "/math/v1/capabilities": "capabilities",
    "/math/v1/compute": "compute",
    "/math/v1/profile-poc": "profile-poc",
    "/math/v1/levels": "levels",
    "/math/v1/observation-bootstrap": "observation-bootstrap",
}
LIMITS = {"capabilities": 1024, "compute": 262144,
          "profile-poc": 262144, "levels": MAX_BODY,
          "observation-bootstrap": 262144}
DIGEST = re.compile(r"[0-9a-f]{64}")
BUILD = re.compile(r"[0-9a-f]{40}")
TOKEN = re.compile(rb"[A-Za-z0-9._~-]{32,256}")


class Refusal(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _bounded_json(raw, limit):
    from .contract import ContractError, parse_json_strict

    if len(raw) > limit:
        raise Refusal(413, "REQUEST_LIMIT")
    try:
        value = parse_json_strict(raw)
    except ContractError as exc:
        raise Refusal(400, "INVALID_JSON") from exc
    pending = [(value, 1)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if depth > MAX_DEPTH or count > MAX_NODES:
            raise Refusal(413, "JSON_STRUCTURE_LIMIT")
        if type(item) is float and not isfinite(item):
            raise Refusal(400, "INVALID_JSON")
        if type(item) is dict:
            pending.extend((v, depth + 1) for v in item.values())
        elif type(item) is list:
            pending.extend((v, depth + 1) for v in item)
    if type(value) is not dict:
        raise Refusal(400, "INVALID_CONTRACT")
    return value


def _fields(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise Refusal(400, "INVALID_FIELDS")


def _source(source):
    _fields(source, ("snapshot_sha256", "as_of_ms", "units"))
    digest = source["snapshot_sha256"]
    if (type(digest) is not str or DIGEST.fullmatch(digest) is None
            or type(source["as_of_ms"]) is not int
            or not 0 <= source["as_of_ms"] < 2**63
            or source["units"] != {"price": "quote/base", "volume": "base"}):
        raise Refusal(400, "INVALID_SOURCE_PIN")


def _admit(dto, schema, fields):
    _fields(dto, ("schema", "execution_authority", "source", *fields))
    if dto["schema"] != schema or dto["execution_authority"] is not False:
        raise Refusal(400, "INVALID_CONTRACT")
    _source(dto["source"])


def _profile(dto):
    from market_compute_api import _decimal
    from market_math import exact_sum, volume_profile_poc

    _admit(dto, "math.profile.poc.request.v1",
           ("profile", "close", "tie_policy", "duplicate_policy"))
    rows = dto["profile"]
    policy = dto["duplicate_policy"]
    tie = dto["tie_policy"]
    if type(rows) is not list or len(rows) > 2048:
        raise Refusal(413, "PROFILE_LIMIT")
    if policy not in ("sum", "max", "reject") or tie not in ("default", "first_seen"):
        raise Refusal(400, "INVALID_PROFILE_POLICY")
    grouped = {}
    for row in rows:
        _fields(row, ("price", "volume"))
        p, v = _decimal(row["price"]), _decimal(row["volume"])
        if p <= 0 or v < 0:
            raise Refusal(422, "INVALID_PROFILE_VALUE")
        if policy == "reject" and p in grouped:
            raise Refusal(422, "DUPLICATE_PROFILE_PRICE")
        grouped.setdefault(p, []).append(v)
    # Exact SUM and MAX are distinct legacy input policies, not interchangeable.
    # Dict insertion order retains first-seen tie semantics.
    profile = {p: (exact_sum(vs) if policy == "sum" else max(vs))
               for p, vs in grouped.items()}
    close = None if dto["close"] is None else _decimal(dto["close"])
    if close is not None and tie == "first_seen":
        raise Refusal(422, "INCOMPATIBLE_TIE_POLICY")
    poc = volume_profile_poc(profile, close=close,
                             tie_policy=None if tie == "default" else tie)
    return {"schema": "math.profile.poc.result.v1", "source": dto["source"],
            "price": None if poc is None else str(poc),
            "volume": None if poc is None else str(profile[poc]),
            "duplicate_policy": policy, "tie_policy": tie,
            "execution_authority": False, "trading_authorized": False}


def _levels(dto):
    from market_compute_api import TIMEFRAME_LEVELS_ABI, untouched_timeframe_levels

    _admit(dto, "math.market.levels.request.v1",
           ("candles", "timeframe", "tick_size", "max_levels"))
    rows = dto["candles"]
    if type(rows) is not list or len(rows) > 20000:
        raise Refusal(413, "CANDLE_LIMIT")
    seen = set()
    for row in rows:
        _fields(row, ("t", "h", "l", "complete"))
        if type(row["t"]) is not int or row["t"] in seen:
            raise Refusal(422, "INVALID_CANDLE_TIME")
        seen.add(row["t"])
    result = untouched_timeframe_levels(
        rows, dto["timeframe"], dto["source"]["as_of_ms"],
        tick_size=dto["tick_size"], max_levels=dto["max_levels"])
    return {"schema": "math.market.levels.result.v1", "abi": TIMEFRAME_LEVELS_ABI,
            "source": dto["source"], "levels": result,
            "execution_authority": False, "trading_authorized": False}


def dispatch(operation, raw):
    from market_compute_api import (ALGORITHMS, compute_batch,
                                    compute_observation_bootstrap)

    if operation not in LIMITS:
        raise Refusal(404, "UNKNOWN_OPERATION")
    dto = _bounded_json(raw, LIMITS[operation])
    try:
        if operation == "capabilities":
            _fields(dto, ())
            result = {"protocol": PROTOCOL, "operations": sorted(LIMITS),
                      "batch_algorithms": sorted(ALGORITHMS),
                      "request_limits": LIMITS, "response_limit": MAX_RESPONSE,
                      "request_seconds": REQUEST_SECONDS,
                      "execution_authority": False, "trading_authorized": False}
        elif operation == "compute":
            result = compute_batch(dto)
        elif operation == "profile-poc":
            result = _profile(dto)
        elif operation == "levels":
            result = _levels(dto)
        else:
            result = compute_observation_bootstrap(dto)
        _json(result)  # Reject nonfinite or unserializable output before transport.
        return result
    except Refusal:
        raise
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        raise Refusal(422, "COMPUTATION_REFUSED") from exc


def worker_main(operation):
    try:
        raw = sys.stdin.buffer.read(LIMITS[operation] + 1)
        result = dispatch(operation, raw)
        output = _json({"ok": True, "value": result})
        # Reserve framing space for the HTTP response envelope.
        if len(output) > MAX_RESPONSE - 4096:
            raise Refusal(413, "RESPONSE_LIMIT")
    except Refusal as exc:
        output = _json({"ok": False, "status": exc.status, "code": exc.code})
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    return 0


def run_worker(operation, raw, deadline):
    remaining = deadline - monotonic() - RESPONSE_RESERVE
    if remaining <= 0:
        raise Refusal(504, "DEADLINE_EXCEEDED")
    # No provider credential or inherited Python import overrides in the child.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "SystemRoot", "WINDIR",
            "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL") if k in os.environ}
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-m", "math_backtest.provider", "--worker", operation],
            input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=remaining, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        # subprocess.run kills and waits for the child on timeout.
        raise Refusal(504, "DEADLINE_EXCEEDED") from exc
    except OSError as exc:
        raise Refusal(503, "PROVIDER_UNAVAILABLE") from exc
    if monotonic() >= deadline - RESPONSE_RESERVE:
        raise Refusal(504, "DEADLINE_EXCEEDED")
    if process.returncode or len(process.stdout) > MAX_RESPONSE:
        raise Refusal(503, "PROVIDER_UNAVAILABLE")
    try:
        reply = json.loads(process.stdout)
        _json(reply)  # Reject nonfinite or unserializable worker response.
        if type(reply) is not dict:
            raise ValueError()
        if reply.get("ok") is True and set(reply) == {"ok", "value"}:
            return reply["value"]
        if (reply.get("ok") is False and set(reply) == {"ok", "status", "code"}
                and reply["status"] in (400, 404, 413, 422)
                and type(reply["code"]) is str
                and re.fullmatch(r"[A-Z_]{1,64}", reply["code"])):
            raise Refusal(reply["status"], reply["code"])
    except (ValueError, TypeError, RecursionError) as exc:
        raise Refusal(503, "INVALID_WORKER_RESPONSE") from exc
    raise Refusal(503, "INVALID_WORKER_RESPONSE")


class ProviderServer(HTTPServer):
    # Serial admission: one active request, bounded kernel child, no scheduler.
    request_queue_size = 8

    def __init__(self, address, token, build_id, tls_context=None):
        if type(token) is not bytes or TOKEN.fullmatch(token) is None:
            raise ValueError("invalid compute credential")
        if type(build_id) is not str or BUILD.fullmatch(build_id) is None:
            raise ValueError("invalid release build pin")
        self.token, self.build_id, self.tls_context = token, build_id, tls_context
        super().__init__(address, ProviderHandler)

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(REQUEST_SECONDS)
        if self.tls_context is not None:
            try:
                conn = self.tls_context.wrap_socket(conn, server_side=True)
            except OSError:
                conn.close()
                raise
        return conn, address

    def handle_error(self, request, client_address):
        # Never log request bodies, tokens, private paths or raw exceptions.
        print("Math provider: request transport failed", file=sys.stderr)


class ProviderHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "MathProvider/1"
    sys_version = ""

    def setup(self):
        super().setup()
        self.deadline = monotonic() + REQUEST_SECONDS
        self.correlation = uuid4().hex
        self.watchdog = Timer(REQUEST_SECONDS, self._abort)
        self.watchdog.daemon = True
        self.watchdog.start()

    def _abort(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self):
        self.watchdog.cancel()
        super().finish()

    def log_message(self, format, *args):
        pass

    def _reply(self, status, body):
        raw = _json(body)
        if len(raw) > MAX_RESPONSE:
            raise Refusal(413, "RESPONSE_LIMIT")
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(raw)

    def _error(self, status, code):
        self._reply(status, {"schema": "math.provider.error.v1",
                            "code": code, "correlation_id": self.correlation})

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler parse/method errors must not echo raw input.
        self._error(code, "INVALID_HTTP_REQUEST")

    def do_POST(self):
        try:
            auth = self.headers.get_all("Authorization", [])
            expected = b"Bearer " + self.server.token
            if len(auth) != 1 or not compare_digest(
                    auth[0].encode("latin-1"), expected):
                raise Refusal(401, "UNAUTHORIZED")
            operation = ROUTES.get(self.path)
            if operation is None:
                raise Refusal(404, "UNKNOWN_OPERATION")
            if (self.headers.get_all("Transfer-Encoding")
                    or self.headers.get_all("Expect")
                    or self.headers.get_all("Content-Encoding")):
                raise Refusal(400, "UNSUPPORTED_HTTP_FRAMING")
            types = self.headers.get_all("Content-Type", [])
            if len(types) != 1 or types[0].lower() not in (
                    "application/json", "application/json; charset=utf-8"):
                raise Refusal(415, "UNSUPPORTED_CONTENT_TYPE")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}", lengths[0]):
                raise Refusal(400, "INVALID_CONTENT_LENGTH")
            size = int(lengths[0])
            if size > LIMITS[operation]:
                raise Refusal(413, "REQUEST_LIMIT")
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise Refusal(400, "INCOMPLETE_BODY")
            result = run_worker(operation, raw, self.deadline)
            self._reply(200, {"schema": "math.provider.response.v1",
                              "protocol": PROTOCOL, "build_id": self.server.build_id,
                              "operation": operation, "request_sha256": sha256(raw).hexdigest(),
                              "result": result, "correlation_id": self.correlation})
        except Refusal as exc:
            self._error(exc.status, exc.code)
        except (OSError, TimeoutError):
            self.close_connection = True


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=sorted(LIMITS), help=argparse.SUPPRESS)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--build-id")
    parser.add_argument("--compute-token-file")
    parser.add_argument("--tls-cert")
    parser.add_argument("--tls-key")
    parser.add_argument("--allow-cleartext-loopback", action="store_true")
    args = parser.parse_args(argv)
    if args.worker:
        return worker_main(args.worker)
    if not args.build_id or not args.compute_token_file:
        parser.error("build-id and compute-token-file required")
    try:
        address = ipaddress.IPv4Address(args.bind)
        if not 0 <= args.port <= 65535:
            raise ValueError()
        context = None
        if args.tls_cert and args.tls_key:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(args.tls_cert, args.tls_key)
        elif (args.tls_cert or args.tls_key or not address.is_loopback
              or not args.allow_cleartext_loopback):
            raise ValueError()
        with Path(args.compute_token_file).open("rb") as handle:
            token_raw = handle.read(259)
        if len(token_raw) > 258:
            raise ValueError()
        token = token_raw.removesuffix(b"\n").removesuffix(b"\r")
        with ProviderServer((str(address), args.port), token, args.build_id, context) as server:
            server.serve_forever()
    except (OSError, ValueError):
        parser.error("invalid provider configuration or unavailable listener")
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
