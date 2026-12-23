"""Reads the JSON of a request so that everything in it can be stored and sent on."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from fastapi import Request
from fastapi.routing import APIRoute

_SURROGATE = re.compile(rb"\\u[dD][89a-fA-F]|\xed[\xa0-\xbf]")


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise json.JSONDecodeError(f"{text[:40]} is not a number in JSON", "", 0)
    return number


def clean_json(body: bytes) -> Any:
    """``json.loads`` without what Python accepts but UTF-8 and JSON cannot hold.

    Half an emoji, left when a text was cut in the middle of one, becomes the replacement character. NaN and Infinity are an error.
    """
    data = json.loads(body, parse_float=_finite, parse_constant=_finite)
    if not _SURROGATE.search(body):
        return data
    text = json.dumps(data, ensure_ascii=False)
    return json.loads(text.encode("utf-16", "surrogatepass").decode("utf-16", "replace"))


class _CleanRequest(Request):
    async def json(self) -> Any:
        if not hasattr(self, "_json"):
            self._json = clean_json(await self.body())
        return self._json


class CleanJSONRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            return await handler(_CleanRequest(request.scope, request.receive))

        return handle
