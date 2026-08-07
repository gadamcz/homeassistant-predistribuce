"""Tests of the HTTP layer against a real local server.

``PreHdoApi._get`` is the part that talks to the outside world, so it gets a
real aiohttp server rather than a mock: redirect handling, query-string
integrity, size caps and content-type checks all depend on wire behaviour that
a mock would happily fake.

``_assert_allowed`` is patched out per test where a localhost URL has to be
reachable; it is tested separately in ``test_hardening.py``.
"""

from __future__ import annotations

import pytest
from aiohttp import web

from custom_components.predistribuce import pre_api
from custom_components.predistribuce.pre_api import PreConnectionError, PreHdoApi

pytestmark = pytest.mark.asyncio


@pytest.fixture
def allow_localhost(monkeypatch):
    """Let the client talk to the test server."""
    monkeypatch.setattr(PreHdoApi, "_assert_allowed", staticmethod(lambda url: None))


@pytest.fixture
async def server(aiohttp_server):
    """A configurable stand-in for predistribuce.cz."""
    seen: list[dict] = []

    async def record(request: web.Request) -> None:
        seen.append(
            {
                "path": request.path,
                "query": dict(request.query),
                "raw": request.query_string,
            }
        )

    async def page(request):
        await record(request)
        return web.Response(
            text="<html><body>ok</body></html>", content_type="text/html"
        )

    async def redirect_plain(request):
        await record(request)
        raise web.HTTPFound("/page")

    async def redirect_with_query(request):
        await record(request)
        raise web.HTTPFound("/page?povel=999&den_od=1")

    async def redirect_loop(request):
        await record(request)
        raise web.HTTPFound("/loop")

    async def redirect_no_location(request):
        await record(request)
        return web.Response(status=302)

    async def redirect_broken(request):
        await record(request)
        return web.Response(status=302, headers={"Location": "//[::1]evil/x"})

    async def not_html(request):
        await record(request)
        return web.json_response({"nope": True})

    async def too_big(request):
        await record(request)
        return web.Response(
            body=b"x" * (pre_api.MAX_RESPONSE_BYTES + 10), content_type="text/html"
        )

    async def chunked_page(request):
        """Send a big body in many chunks, like the real PRE page does."""
        await record(request)
        resp = web.StreamResponse(headers={"Content-Type": "text/html"})
        await resp.prepare(request)
        for _ in range(40):
            await resp.write(b"<tr><td>filler</td></tr>" * 200)  # ~4.8 kB
        await resp.write_eof()
        return resp

    async def bogus_charset(request):
        await record(request)
        return web.Response(
            body="čau".encode(),
            headers={"Content-Type": "text/html; charset=x-bogus-42"},
        )

    async def redirect_away(request):
        await record(request)
        raise web.HTTPFound("https://evil.example/x")

    async def server_error(request):
        await record(request)
        return web.Response(status=503, text="down")

    app = web.Application()
    app.router.add_get("/page", page)
    app.router.add_get("/redirect", redirect_plain)
    app.router.add_get("/redirect-query", redirect_with_query)
    app.router.add_get("/loop", redirect_loop)
    app.router.add_get("/no-location", redirect_no_location)
    app.router.add_get("/broken-location", redirect_broken)
    app.router.add_get("/json", not_html)
    app.router.add_get("/huge", too_big)
    app.router.add_get("/chunked", chunked_page)
    app.router.add_get("/bogus-charset", bogus_charset)
    app.router.add_get("/away", redirect_away)
    app.router.add_get("/error", server_error)

    instance = await aiohttp_server(app)
    instance.seen = seen  # type: ignore[attr-defined]
    return instance


@pytest.fixture
async def client(server, monkeypatch, allow_localhost):
    """An API client whose BASE_URL points at the test server."""
    import aiohttp

    def point_at(path: str) -> None:
        monkeypatch.setattr(pre_api, "BASE_URL", str(server.make_url(path)))

    async with aiohttp.ClientSession() as session:
        yield PreHdoApi(session), point_at, server


PARAMS = {"povel": "501", "den_od": 7}


class TestHappyPath:
    async def test_sends_the_params(self, client):
        api, point_at, server = client
        point_at("/page")
        assert "ok" in await api._get(PARAMS)
        assert server.seen[-1]["query"] == {"povel": "501", "den_od": "7"}


class TestRedirects:
    async def test_params_are_resent(self, client):
        api, point_at, server = client
        point_at("/redirect")
        await api._get(PARAMS)
        assert [entry["path"] for entry in server.seen] == ["/redirect", "/page"]
        assert server.seen[-1]["query"] == {"povel": "501", "den_od": "7"}

    async def test_params_are_not_duplicated(self, client):
        """A redirect carrying its own query must not shadow ours.

        aiohttp appends rather than replaces, so keeping the target's query
        would send povel=999&povel=501 and PRE would answer for the wrong
        metering point — silently.
        """
        api, point_at, server = client
        point_at("/redirect-query")
        await api._get(PARAMS)
        assert server.seen[-1]["path"] == "/page"
        assert server.seen[-1]["query"] == {"povel": "501", "den_od": "7"}
        assert server.seen[-1]["raw"].count("povel=") == 1
        assert "999" not in server.seen[-1]["raw"]

    async def test_loop_is_capped(self, client):
        api, point_at, server = client
        point_at("/loop")
        with pytest.raises(PreConnectionError, match="Too many redirects"):
            await api._get(PARAMS)
        assert len(server.seen) == pre_api.MAX_REDIRECTS + 1

    async def test_missing_location(self, client):
        api, point_at, _ = client
        point_at("/no-location")
        with pytest.raises(PreConnectionError, match="without Location"):
            await api._get(PARAMS)

    async def test_malformed_location_stays_a_pre_error(self, client):
        """A broken Location used to escape as a raw ValueError."""
        api, point_at, _ = client
        point_at("/broken-location")
        with pytest.raises(PreConnectionError):
            await api._get(PARAMS)


class TestBodyIsReadWhole:
    """A chunked response must not be truncated to its first chunk.

    Regression: reading with resp.content.read(n) returns as soon as any data
    is available, so the PRE page arrived cut to ~14 kB and parsed as
    "no schedule found" — the integration went unavailable.
    """

    async def test_chunked_body_is_complete(self, client):
        api, point_at, _ = client
        point_at("/chunked")
        body = await api._get(PARAMS)
        expected = len("<tr><td>filler</td></tr>" * 200) * 40
        assert len(body) == expected
        assert body.count("<tr>") == 200 * 40

    async def test_chunked_body_survives_a_parse(self, client):
        """End to end: a multi-chunk page still yields a usable schedule."""
        api, point_at, _ = client
        point_at("/chunked")
        assert "filler" in await api._get(PARAMS)


class TestResponseGuards:
    async def test_rejects_non_html(self, client):
        api, point_at, _ = client
        point_at("/json")
        with pytest.raises(PreConnectionError, match="content type"):
            await api._get(PARAMS)

    async def test_rejects_oversized_body(self, client):
        api, point_at, _ = client
        point_at("/huge")
        with pytest.raises(PreConnectionError, match="too large"):
            await api._get(PARAMS)

    async def test_rejects_http_error(self, client):
        api, point_at, _ = client
        point_at("/error")
        with pytest.raises(PreConnectionError, match="HTTP 503"):
            await api._get(PARAMS)

    async def test_survives_a_bogus_charset(self, client):
        api, point_at, _ = client
        point_at("/bogus-charset")
        assert await api._get(PARAMS) == "čau"


class TestOffHostRedirectIsRefused:
    async def test_foreign_host_is_never_contacted(self, server, monkeypatch):
        """With the real guard in place, the redirect target gets no request."""
        import aiohttp

        monkeypatch.setattr(pre_api, "BASE_URL", str(server.make_url("/away")))
        # Allow only the first hop (the test server), not the redirect target.
        real_guard = PreHdoApi._assert_allowed
        monkeypatch.setattr(
            PreHdoApi,
            "_assert_allowed",
            staticmethod(lambda url: None if "evil" not in url else real_guard(url)),
        )
        async with aiohttp.ClientSession() as session:
            with pytest.raises(PreConnectionError, match="unexpected URL"):
                await PreHdoApi(session)._get(PARAMS)
        # The first hop was made; nothing reached the foreign host.
        assert [entry["path"] for entry in server.seen] == ["/away"]
