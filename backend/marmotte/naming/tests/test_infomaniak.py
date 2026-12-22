import asyncio
import json
from collections.abc import Awaitable
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from marmotte.naming.tests.fakes import FakeDns
from marmotte.naming.utils.infomaniak import RECORD_TTL_S
from marmotte.naming.utils.infomaniak import DnsApi
from marmotte.naming.utils.infomaniak import DnsRecord
from marmotte.naming.utils.infomaniak import DnsRefused
from marmotte.naming.utils.infomaniak import DnsUnavailable
from marmotte.naming.utils.infomaniak import InfomaniakClient
from marmotte.naming.utils.infomaniak import read_token

FIXTURES = Path(__file__).parent / "fixtures" / "infomaniak"
"""The answers of the DNS API of Infomaniak, written by hand from the shape certbot-dns-infomaniak reads (values
invented). To be replaced by the real ones, anonymised, after the hand trial on the Pi."""

ZONE = "marmotte.example"
"""The zone the client under test is given: nothing real, the transport is a stand-in."""

SOURCE = "sentinelle"
"""The name to keep, relative to the zone."""

TOKEN = "tok-0123-not-a-real-token"  # noqa: S105
"""The token of the tests: it must be found in no error."""

CREDENTIALS = f"# the file of certbot\ndns_infomaniak_token = {TOKEN}\n"
"""What the credentials file holds in most tests."""

type Handler = Callable[[httpx.Request], httpx.Response]
"""What a ``httpx.MockTransport`` runs in place of the network."""


def _capture(name: str) -> dict[str, Any]:
    """Return the JSON of the hand-written answer ``name`` (without ``.json``)."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _reply(response: httpx.Response, seen: list[httpx.Request] | None = None) -> Handler:
    """Return a handler that answers ``response`` and notes the requests it gets in ``seen``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response

    return handler


VALID_RECORD: dict[str, Any] = {"id": 1, "source": SOURCE, "type": "A", "target": "192.168.1.20", "ttl": 60}
"""A record of the name that the client reads: the tests spoil one field at a time."""


def _with_record(record: dict[str, Any]) -> httpx.Response:
    """Return the answer of Infomaniak with ``record`` as its only record."""
    return httpx.Response(200, json={"result": "success", "data": [record]})


def _fail(error: Exception) -> Handler:
    """Return a handler whose network raises ``error``."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    return handler


def _call[T](credentials: Path, handler: Handler, action: Callable[[DnsApi], Awaitable[T]]) -> T:
    """Run ``action`` on a client whose transport is ``handler``, and close the client."""

    async def run() -> T:
        client = InfomaniakClient(ZONE, credentials, transport=httpx.MockTransport(handler))
        try:
            return await action(client)
        finally:
            await client.aclose()

    return asyncio.run(run())


@pytest.fixture
def credentials(tmp_path: Path) -> Path:
    """A credentials file with the token of the tests."""
    path = tmp_path / "infomaniak.ini"
    path.write_text(CREDENTIALS, encoding="utf-8")
    return path


class TestReadToken:
    def test_reads_the_token_among_other_lines(self, tmp_path: Path) -> None:
        """The token is the value of its key, whatever the spaces around "=", the comments and the other keys."""
        # GIVEN
        path = tmp_path / "infomaniak.ini"
        path.write_text(f"# dns_infomaniak_token = wrong\n\nother=1\n  dns_infomaniak_token=  {TOKEN}  \n")
        # WHEN / THEN
        assert read_token(path) == TOKEN

    @pytest.mark.parametrize("text", ["", "# dns_infomaniak_token = x\n", "dns_infomaniak_token =\n", "other = 1\n"])
    def test_no_token_is_unavailable(self, tmp_path: Path, text: str) -> None:
        """A file without a token line, or with an empty one, is a ``DnsUnavailable``."""
        # GIVEN
        path = tmp_path / "infomaniak.ini"
        path.write_text(text)
        # WHEN / THEN
        with pytest.raises(DnsUnavailable, match="dns_infomaniak_token"):
            read_token(path)


class TestInfomaniakClient:
    def test_keeps_the_records_of_the_name(self, credentials: Path) -> None:
        """Only the ``A`` and ``AAAA`` records whose ``source`` is the name are kept."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json=_capture("records")), seen)
        # WHEN
        records = _call(credentials, handler, lambda api: api.records(SOURCE))
        # THEN
        assert records == [
            DnsRecord(id=1, type="A", target="192.168.1.20", ttl=60),
            DnsRecord(id=2, type="AAAA", target="2001:db8::20", ttl=60),
        ]
        assert [(request.method, request.url.path) for request in seen] == [
            ("GET", "/2/zones/marmotte.example/records")
        ]

    def test_no_record_for_the_name(self, credentials: Path) -> None:
        """A name that has no record is an empty list, not an error."""
        # WHEN
        records = _call(
            credentials, _reply(httpx.Response(200, json=_capture("records"))), lambda api: api.records("x")
        )
        # THEN
        assert records == []

    def test_one_page_answer_is_complete(self, credentials: Path) -> None:
        """An answer that says it has one page, and as many records as its total, is read as it is."""
        # GIVEN
        body = {**_capture("records"), "total": 4, "page": 1, "pages": 1}
        # WHEN
        records = _call(credentials, _reply(httpx.Response(200, json=body)), lambda api: api.records(SOURCE))
        # THEN
        assert [record.id for record in records] == [1, 2]

    @pytest.mark.parametrize("paging", [{"pages": 2}, {"total": 5}], ids=["pages", "total"])
    def test_paged_answer_is_unavailable(self, credentials: Path, paging: dict[str, int]) -> None:
        """An answer that has more than one page is not read: a partial list would have the record created again."""
        # GIVEN
        handler = _reply(httpx.Response(200, json={**_capture("records"), **paging}))
        # WHEN / THEN
        with pytest.raises(DnsUnavailable, match="paged"):
            _call(credentials, handler, lambda api: api.records(SOURCE))

    def test_update_puts_target_and_ttl(self, credentials: Path) -> None:
        """A record is corrected by a ``PUT`` of its target and of the TTL of 60 s."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json={"result": "success", "data": True}), seen)
        # WHEN
        _call(credentials, handler, lambda api: api.update(1, "192.168.1.20"))
        # THEN
        assert [(request.method, request.url.path) for request in seen] == [
            ("PUT", "/2/zones/marmotte.example/records/1")
        ]
        assert json.loads(seen[0].content) == {"ttl": 60, "target": "192.168.1.20"}

    def test_create_posts_the_record(self, credentials: Path) -> None:
        """A record is created by a ``POST`` of its type, name relative to the zone, target and TTL of 60 s."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json=_capture("created")), seen)
        # WHEN
        _call(credentials, handler, lambda api: api.create(SOURCE, "A", "192.168.1.20"))
        # THEN
        assert [(request.method, request.url.path) for request in seen] == [
            ("POST", "/2/zones/marmotte.example/records")
        ]
        assert json.loads(seen[0].content) == {
            "type": "A",
            "source": "sentinelle",
            "target": "192.168.1.20",
            "ttl": RECORD_TTL_S,
        }

    def test_delete(self, credentials: Path) -> None:
        """A record is deleted by a ``DELETE`` on its identifier."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json={"result": "success", "data": True}), seen)
        # WHEN
        _call(credentials, handler, lambda api: api.delete(2))
        # THEN
        assert [(request.method, request.url.path) for request in seen] == [
            ("DELETE", "/2/zones/marmotte.example/records/2")
        ]

    def test_sends_the_token_as_a_bearer(self, credentials: Path) -> None:
        """The token goes in the ``Authorization`` header, and nowhere else in the request."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json=_capture("records")), seen)
        # WHEN
        _call(credentials, handler, lambda api: api.records(SOURCE))
        # THEN
        assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in str(seen[0].url)
        assert TOKEN.encode() not in seen[0].content

    def test_token_is_read_at_each_call(self, credentials: Path) -> None:
        """A credentials file that is corrected is read again by the next call: no restart needed."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json=_capture("records")), seen)

        async def run() -> None:
            client = InfomaniakClient(ZONE, credentials, transport=httpx.MockTransport(handler))
            try:
                await client.records(SOURCE)
                await asyncio.to_thread(credentials.write_text, "dns_infomaniak_token = corrected\n")
                await client.records(SOURCE)
            finally:
                await client.aclose()

        # WHEN
        asyncio.run(run())
        # THEN
        assert [request.headers["Authorization"] for request in seen] == [f"Bearer {TOKEN}", "Bearer corrected"]

    def test_ignores_the_proxies_of_the_environment(self, credentials: Path) -> None:
        """The token must not go to a proxy of the environment: the client does not trust the environment."""
        # WHEN / THEN
        assert InfomaniakClient(ZONE, credentials)._client.trust_env is False

    def test_refused_token(self, credentials: Path) -> None:
        """An error status with the error body of Infomaniak is a ``DnsRefused`` with that status."""
        # GIVEN
        handler = _reply(httpx.Response(401, json=_capture("error")))
        # WHEN / THEN
        with pytest.raises(DnsRefused, match="not_authorized") as refused:
            _call(credentials, handler, lambda api: api.records(SOURCE))
        assert refused.value.status == 401

    def test_failed_result_is_refused_even_with_status_200(self, credentials: Path) -> None:
        """An answer whose ``result`` is not ``success`` is a refusal, whatever its HTTP status."""
        # GIVEN
        handler = _reply(httpx.Response(200, json=_capture("error")))
        # WHEN / THEN
        with pytest.raises(DnsRefused) as refused:
            _call(credentials, handler, lambda api: api.delete(1))
        assert refused.value.status == 200

    def test_timeout_is_unavailable(self, credentials: Path) -> None:
        """An answer that does not come in time is a ``DnsUnavailable``: no ``httpx`` error comes out."""
        # GIVEN
        handler = _fail(httpx.ReadTimeout("timed out"))
        # WHEN / THEN
        with pytest.raises(DnsUnavailable, match="ReadTimeout"):
            _call(credentials, handler, lambda api: api.records(SOURCE))

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(200, text="<html>Bad gateway</html>"),
            httpx.Response(502, text="<html>Bad gateway</html>"),
            httpx.Response(200, json=["not", "an", "object"]),
            httpx.Response(200, json={"result": "success", "data": "not a list"}),
            _with_record({**VALID_RECORD, "id": "1"}),
            _with_record({key: value for key, value in VALID_RECORD.items() if key != "target"}),
            _with_record({key: value for key, value in VALID_RECORD.items() if key != "ttl"}),
        ],
        ids=[
            "html",
            "html-502",
            "list",
            "data-not-a-list",
            "id-not-a-number",
            "record-without-target",
            "record-without-ttl",
        ],
    )
    def test_unreadable_answer_is_unavailable(self, credentials: Path, response: httpx.Response) -> None:
        """An answer that is not the expected JSON is a ``DnsUnavailable``, whatever its HTTP status."""
        # WHEN / THEN
        with pytest.raises(DnsUnavailable):
            _call(credentials, _reply(response), lambda api: api.records(SOURCE))

    def test_missing_credentials_are_unavailable(self, tmp_path: Path) -> None:
        """A credentials file that does not exist is a ``DnsUnavailable``, and nothing is sent."""
        # GIVEN
        seen: list[httpx.Request] = []
        handler = _reply(httpx.Response(200, json=_capture("records")), seen)
        # WHEN / THEN
        with pytest.raises(DnsUnavailable, match=r"infomaniak\.ini"):
            _call(tmp_path / "infomaniak.ini", handler, lambda api: api.records(SOURCE))
        assert seen == []

    @pytest.mark.parametrize(
        ("handler", "content"),
        [
            pytest.param(
                _reply(httpx.Response(401, json={**_capture("error"), "error": {"code": "x", "description": TOKEN}})),
                CREDENTIALS.encode(),
                id="refused",
            ),
            pytest.param(_fail(httpx.ReadTimeout(f"timed out with {TOKEN}")), CREDENTIALS.encode(), id="timeout"),
            pytest.param(_fail(httpx.ConnectError(f"Bearer {TOKEN}")), CREDENTIALS.encode(), id="connection"),
            pytest.param(
                _reply(httpx.Response(200, text=f"<html>{TOKEN}</html>")), CREDENTIALS.encode(), id="unreadable"
            ),
            pytest.param(
                _reply(httpx.Response(200, json=_capture("records"))), f"other = {TOKEN}\n".encode(), id="no-token"
            ),
            pytest.param(
                _reply(httpx.Response(200, json=_capture("records"))), CREDENTIALS.encode() + b"\xff", id="not-text"
            ),
            pytest.param(
                _reply(httpx.Response(200, json=_capture("records"))),
                CREDENTIALS.replace(TOKEN, f"{TOKEN}\u00e9").encode(),
                id="not-ascii",
            ),
        ],
    )
    def test_token_never_in_an_error(self, tmp_path: Path, handler: Handler, content: bytes) -> None:
        """The token is in no error: neither in its text, nor in its ``repr``, nor in its cause or its context."""
        # GIVEN
        path = tmp_path / "infomaniak.ini"
        path.write_bytes(content)
        # WHEN
        with pytest.raises((DnsUnavailable, DnsRefused)) as raised:
            _call(path, handler, lambda api: api.records(SOURCE))
        # THEN
        error: BaseException | None = raised.value
        while error is not None:
            assert TOKEN not in str(error)
            assert TOKEN not in repr(error)
            error = error.__cause__ or error.__context__


class TestFakeDns:
    def test_keeps_its_records_in_memory(self) -> None:
        """The fake follows ``DnsApi``: it creates, corrects and deletes records like the API, and notes the calls."""

        # GIVEN
        async def run(dns: DnsApi) -> list[DnsRecord]:
            await dns.create(SOURCE, "A", "192.168.1.20")
            await dns.create(SOURCE, "AAAA", "2001:db8::20")
            await dns.update(1, "192.168.1.21")
            await dns.delete(2)
            return await dns.records(SOURCE)

        fake = FakeDns()
        # WHEN
        records = asyncio.run(run(fake))
        # THEN
        assert records == [DnsRecord(id=1, type="A", target="192.168.1.21", ttl=RECORD_TTL_S)]
        assert fake.calls == [
            ("create", SOURCE, "A", "192.168.1.20"),
            ("create", SOURCE, "AAAA", "2001:db8::20"),
            ("update", "1", "192.168.1.21"),
            ("delete", "2"),
            ("records", SOURCE),
        ]

    def test_raises_its_error_and_refuses_an_unknown_record(self) -> None:
        """With ``error`` set every call raises it; a record that does not exist is refused with HTTP 404."""
        # GIVEN
        fake = FakeDns()

        # WHEN / THEN
        with pytest.raises(DnsRefused) as refused:
            asyncio.run(fake.delete(1))
        assert refused.value.status == 404
        fake.error = DnsUnavailable("down")
        with pytest.raises(DnsUnavailable):
            asyncio.run(fake.records(SOURCE))
        assert fake.calls == [("delete", "1"), ("records", SOURCE)]
