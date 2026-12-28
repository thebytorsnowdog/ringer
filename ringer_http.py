"""Shared HTTP redirect refusal for Ringer callers.

Each caller keeps its existing refusal behaviour. The handler is the only
HTTPRedirectHandler subclass in this repository.
"""
from __future__ import annotations

import urllib.error
import urllib.request
from typing import Any, Literal

RefuseMode = Literal["http_error", "none", "value_error"]


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, refuse: RefuseMode = "http_error") -> None:
        super().__init__()
        if refuse not in {"http_error", "none", "value_error"}:
            raise ValueError(f"unknown redirect refusal mode: {refuse}")
        self.refuse = refuse

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        if self.refuse == "http_error":
            raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)
        if self.refuse == "value_error":
            raise ValueError("catalog redirect refused")
        return None
