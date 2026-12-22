import asyncio

from aiohttp.test_utils import TestClient, TestServer
from test_engine import pack, results

from simulator.engine import Exam
from simulator.server import create_app


class Offline:
    async def collect(self, frozen):
        return results()

    async def copy(self, text):
        self.last = text


def test_access(tmp_path):
    async def check():
        e = Exam(tmp_path, pack(), 7200, True)
        driver = Offline()
        async with TestClient(TestServer(create_app(e, driver))) as client:
            r = await client.get("/api/state")
            assert not (await r.json())["items"]
            assert (await client.get("/desktop/")).status == 403
            assert (
                await client.post("/api/start", json={}, headers={"Origin": "http://example.org"})
            ).status == 403
            assert (await client.get("/api/state", headers={"Host": "outside.test"})).status == 403
            assert (await client.post("/api/start", data="{}")).status == 415
            assert (await client.post("/api/start", json={})).status == 200
            assert (await client.post("/api/copy", json={"text": "one\ntwo"})).status == 400
            assert (await client.post("/api/copy", json={"text": "hello"})).status == 200
            assert driver.last == "hello"
            assert (await client.post("/api/recheck", json={})).status == 409
            assert (await client.post("/api/submit", json={})).status == 200
            await asyncio.sleep(0.6)
            assert (await (await client.get("/api/state")).json())["phase"] == "review"
            assert (await client.post("/api/submit", json={})).status == 409

    asyncio.run(check())


def test_start_fails_when_review_no_longer_fits(tmp_path):
    async def check():
        exam = Exam(tmp_path, pack(), 7200, True, start_by=1)
        async with TestClient(TestServer(create_app(exam, Offline()))) as client:
            assert (await client.post("/api/start", json={})).status == 409
            response = await client.get("/api/state")
            assert (await response.json())["phase"] == "expired"

    asyncio.run(check())
