"""Local-only coordinator. The desktop client never receives a management URL."""

import argparse
import asyncio
import contextlib
import ipaddress
import json
import os
import re
import time
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from lab.demo import ROUTES, discard, docker, folder, owned
from simulator.engine import Conflict, Exam, load_pack
from simulator.hostdriver import DockerDesktop, HostDriver, SSHRunner, require_tools
from simulator.labplan import load_plan

DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
DESKTOP_URL = "http://127.0.0.1:6901"
GRADE_TIMEOUT = 120


class Demo:
    """The smoke lab cannot be used to serve a real attempt."""

    def __init__(self, name):
        self.name = name
        self.desktop = name + "-desktop"
        info = json.loads((folder(name) / "desktop.json").read_text())
        if info["name"] != name or not owned(name, "container", self.desktop):
            raise RuntimeError("Unowned lab")
        ip = ipaddress.ip_address(info["host"])
        if not ip.is_private or ip.is_loopback:
            raise ValueError("Unexpected destination")
        self.base = f"http://{ip}:6901"
        for route in ROUTES:
            if not owned(name, "container", name + "-" + route):
                raise RuntimeError("Target not owned")
            if (
                docker(
                    "exec",
                    self.desktop,
                    "ssh",
                    "-oBatchMode=yes",
                    "-oStrictHostKeyChecking=yes",
                    route,
                    "hostname",
                )
                != route
            ):
                raise RuntimeError("Route mismatch")
        docker("exec", self.desktop, "xdpyinfo")

    async def copy(self, text):
        # Data only via stdin. xclip detaches on success.
        await asyncio.to_thread(
            docker,
            "exec",
            "-i",
            self.desktop,
            "xclip",
            "-selection",
            "clipboard",
            "-in",
            data=text.encode(),
            limit=4,
        )

    async def collect(self, frozen):
        rows = {}
        try:
            if frozen:
                await asyncio.to_thread(docker, "pause", self.desktop)
            for i, route in enumerate(ROUTES):
                key = f"X{i + 1:02}"
                expected = ("Kyoto", "Lisbon")[i]
                # Only a synthetic state predicate is returned to the coordinator.
                test = 'p="$HOME/postcard.txt"; [ -f "$p" ] && [ ! -L "$p" ] && [ "$(stat -c %s "$p")" -lt 256 ] && [ "$(cat "$p")" = "$1" ] && echo yes || echo no'
                try:
                    result = await asyncio.to_thread(
                        docker,
                        "exec",
                        "-u",
                        "candidate",
                        self.name + "-" + route,
                        "sh",
                        "-c",
                        test,
                        "check",
                        expected,
                        limit=5,
                    )
                    state = "pass" if result == "yes" else "fail" if result == "no" else "unknown"
                except (OSError, RuntimeError, __import__("subprocess").SubprocessError):
                    state = "unknown"
                rows[key] = [
                    dict(
                        label="City recorded on the correct workstation",
                        status=state,
                        note={
                            "fail": "The saved text is missing or differs from the requested city.",
                            "pass": "",
                            "unknown": "The workstation could not be checked.",
                        }[state],
                    )
                ]
        finally:
            if frozen:
                await asyncio.to_thread(docker, "unpause", self.desktop)
        return rows

    async def close(self):
        await asyncio.to_thread(discard, self.name)


async def pump(source, dest, gate):
    async for msg in source:
        if not gate():
            break
        if msg.type == WSMsgType.BINARY:
            await dest.send_bytes(msg.data)
        elif msg.type == WSMsgType.TEXT:
            await dest.send_str(msg.data)
        else:
            break


def create_app(exam, driver):
    now = time.time
    sockets = set()
    lock = asyncio.Lock()
    last_check = 0.0
    last_phase = None
    generation = 0

    @web.middleware
    async def protect(request, handler):
        if not re.fullmatch(r"(127\.0\.0\.1|localhost)(:[1-9][0-9]{0,4})?", request.host):
            raise web.HTTPForbidden()
        origin = request.headers.get("Origin")
        if origin and origin != "http://" + request.host:
            raise web.HTTPForbidden()
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            raise web.HTTPForbidden()
        try:
            resp = await handler(request)
        except Conflict:
            raise web.HTTPConflict() from None
        except (ValueError, TypeError):
            raise web.HTTPBadRequest() from None
        if not resp.prepared:
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["X-Frame-Options"] = (
                "SAMEORIGIN" if request.path.startswith("/desktop/") else "DENY"
            )
            if not request.path.startswith("/desktop/"):
                resp.headers["Content-Security-Policy"] = (
                    "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
                )
        return resp

    app = web.Application(middlewares=[protect], client_max_size=10000)

    async def grade():
        nonlocal last_check
        async with lock:
            phase = exam.advance(now())
            if phase not in ("grading", "review"):
                raise Conflict
            if phase == "review" and now() - last_check < 2:
                return
            try:
                raw = await asyncio.wait_for(
                    driver.collect(phase == "grading"), timeout=GRADE_TIMEOUT
                )
            except Exception:
                raw = driver.unverified() if hasattr(driver, "unverified") else {}
            if phase == "grading" and hasattr(driver, "collect_commands"):
                try:
                    observed = await asyncio.wait_for(
                        driver.collect_commands(exam.s["started"], exam.s["submitted"]), timeout=12
                    )
                    exam.record_commands(observed)
                except Exception:
                    # Coaching is optional. Its failure cannot block the timed score.
                    exam.record_commands(driver.empty_commands())
            exam.graded(raw, now())
            last_check = now()

    async def watch():
        nonlocal last_phase, generation
        while True:
            phase = exam.advance(now())
            if phase != last_phase:
                generation += 1
                for sock in list(sockets):
                    await sock.close()
                last_phase = phase
            if phase == "grading" or (phase == "review" and now() - last_check > 15):
                with contextlib.suppress(Conflict):
                    await grade()
            if phase == "expired":
                if hasattr(driver, "close"):
                    await driver.close()
                return
            await asyncio.sleep(0.2)

    async def lifecycle(app):
        task = asyncio.create_task(watch())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app.cleanup_ctx.append(lifecycle)

    async def api(req):
        op = req.match_info["op"]
        if req.method == "GET" and op == "state":
            exam.advance(now())
            exam.heartbeat(now())
        elif req.method == "POST":
            if req.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            data = await req.json()
            if not isinstance(data, dict):
                raise web.HTTPBadRequest()
            if op == "copy":
                if exam.advance(now()) not in ("running", "review"):
                    raise Conflict
                text = data.get("text")
                if not isinstance(text, str) or not 0 < len(text) <= 4096 or not text.isprintable():
                    raise web.HTTPBadRequest()
                await driver.copy(text)
            elif op == "recheck":
                if exam.advance(now()) != "review":
                    raise Conflict
                await grade()
            else:
                exam.action(op, data, now())
        else:
            raise web.HTTPNotFound()
        return web.json_response(exam.public(now()))

    app.router.add_route("*", "/api/{op}", api)

    async def vnc(req):
        phase = exam.advance(now())
        if not exam.desktop or phase not in ("running", "review"):
            raise web.HTTPForbidden()
        epoch = generation

        def gate():
            return exam.advance(now()) == phase and generation == epoch

        path = req.match_info["path"]
        if path == "":
            raise web.HTTPFound(
                "/desktop/vnc.html?autoconnect=1&resize=remote&path=desktop/websockify&reconnect=1"
            )
        if not re.fullmatch(r"[a-zA-Z0-9_./-]+", path) or ".." in path or path.startswith("/"):
            raise web.HTTPForbidden()
        async with ClientSession(timeout=ClientTimeout(total=30, sock_connect=4)) as client:
            if path == "websockify":
                if req.headers.get("Origin") != "http://" + req.host:
                    raise web.HTTPForbidden()
                async with client.ws_connect(
                    driver.base + "/" + path, protocols=("binary",), max_msg_size=16 << 20
                ) as peer:
                    socket = web.WebSocketResponse(protocols=("binary",), heartbeat=15)
                    await socket.prepare(req)
                    sockets.add(socket)
                    jobs = [
                        asyncio.create_task(pump(a, b, gate))
                        for a, b in ((peer, socket), (socket, peer))
                    ]
                    try:
                        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        for j in jobs:
                            j.cancel()
                        await asyncio.gather(*jobs, return_exceptions=True)
                        sockets.discard(socket)
                        await socket.close()
                    return socket
            async with client.get(driver.base + "/" + path, allow_redirects=False) as resp:
                if resp.status != 200:
                    raise web.HTTPNotFound()
                return web.Response(
                    body=await resp.read(),
                    headers={
                        "Content-Type": resp.headers.get("Content-Type", "application/octet-stream")
                    },
                )

    app.router.add_get("/desktop/{path:.*}", vnc)

    async def static(req):
        return web.FileResponse(DIST / (req.path[1:] or "index.html"))

    for path in ["/", "/app.js", "/app.css", "/LICENSE.txt"]:
        app.router.add_get(path, static)
    return app


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo")
    mode.add_argument("--pack", help="Candidate pack for a prepared real lab")
    p.add_argument("--lab", help="Private plan with setup and checks")
    p.add_argument("--folder", help="Attempt folder for a prepared real lab")
    p.add_argument("--keys", help="Directory holding guest setup keys")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--duration", type=int, default=7200, choices=range(10, 7201), metavar="SECONDS")
    p.add_argument("--start-by", type=int, help="Latest Start time as a Unix timestamp")
    args = p.parse_args()
    os.umask(0o077)
    if args.demo:
        path = folder(args.demo)
        driver = Demo(args.demo)
        exam = Exam(path, load_pack(path / "pack.json"), args.duration, True)
    else:
        if not (args.lab and args.folder and args.keys):
            p.error("--pack needs --lab, --folder and --keys")
        require_tools()
        pack = load_pack(args.pack)
        plan = load_plan(args.lab, pack["items"])
        runner = SSHRunner(args.keys, plan["machines"])
        desktop = DockerDesktop(plan["desktop"])
        driver = HostDriver.from_prepared(
            args.folder, pack, plan, runner, desktop, Path(args.folder) / "checks"
        )
        driver.base = DESKTOP_URL
        exam = Exam(Path(args.folder), pack, args.duration, True, start_by=args.start_by)
    web.run_app(
        create_app(exam, driver), host="127.0.0.1", port=args.port, access_log=None, print=None
    )


if __name__ == "__main__":
    main()
