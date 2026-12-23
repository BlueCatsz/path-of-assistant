"""Requests with text or numbers that Python reads but UTF-8 or JSON cannot hold."""

import json

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app import app_settings, main
from app.clean_json import CleanJSONRoute, clean_json

HALF = json.loads('"\\ud83e"')
CRAB = "\N{CRAB}"
GONE = "\N{REPLACEMENT CHARACTER}"


class _Body(BaseModel):
    text: str = Field(default="", max_length=20)
    number: float = 0


@pytest.fixture
def client():
    router = APIRouter(route_class=CleanJSONRoute)

    @router.post("/echo")
    async def echo(body: _Body):
        return body

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _post(client, body: bytes):
    return client.post("/echo", content=body, headers={"content-type": "application/json"})


def test_half_an_emoji_is_replaced_and_the_rest_stays():
    for text, expected in ((f"a{HALF}", f"a{GONE}"), (f"{HALF}b", f"{GONE}b"), (f"{CRAB}{HALF}{CRAB}", f"{CRAB}{GONE}{CRAB}")):
        assert clean_json(json.dumps({"k": [text]}).encode()) == {"k": [expected]}
        assert clean_json(json.dumps({text: 1}, ensure_ascii=False).encode("utf-8", "surrogatepass")) == {expected: 1}
    # An escaped but whole emoji is not half of one
    assert clean_json(json.dumps(CRAB).encode()) == CRAB


def test_a_refused_request_with_half_an_emoji_is_a_422_and_not_a_crash(client):
    assert _post(client, json.dumps({"text": f"short {HALF}"}).encode()).json()["text"] == f"short {GONE}"
    refused = _post(client, json.dumps({"text": "x" * 30 + HALF}).encode())
    assert refused.status_code == 422 and refused.json()["detail"][0]["loc"] == ["body", "text"]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_numbers_that_json_cannot_hold_are_refused(client, number):
    refused = _post(client, b'{"number": %s}' % number.encode())
    assert refused.status_code == 422 and number in refused.json()["detail"][0]["ctx"]["error"]
    assert _post(client, b'{"number": 1.5e3}').json()["number"] == 1500


def test_every_address_of_the_app_reads_requests_this_way():
    routers = (main.app.router, app_settings.router)
    addresses = [route for router in routers for route in router.routes if getattr(route, "body_field", None)]
    assert len(addresses) > 20
    assert [route.path for route in addresses if not isinstance(route, CleanJSONRoute)] == []
