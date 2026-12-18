"""Asynchronous client of the DNS API of Infomaniak, which keeps the name of the babyphone on the address of the Pi.

The name (``sentinelle.<zone>``) lives in a zone at Infomaniak. ``NameWatcher`` reads its ``A`` and ``AAAA`` records and
creates, corrects or deletes them through ``DnsApi``. Only a coroutine of the web loop calls it, never a synchronous
view nor a round of the loop. The token is the one of certbot (``dns_infomaniak_token``, in its credentials file): it
goes in the ``Authorization`` header only, and in no message, no log line and no exception cause. It does not need
Django.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from typing import Literal
from typing import Protocol

import httpx

API_URL = "https://api.infomaniak.com"
"""Address of the API of Infomaniak."""

INFOMANIAK_TIMEOUT_S = 10.0
"""Seconds httpx waits at each phase of a call (connect, write, read, pool), not a deadline for the whole call: a
correction takes about 3 s."""

RECORD_TTL_S = 60
"""Seconds the resolvers keep a record: the least Infomaniak accepts, so that a new address is seen quickly."""

TOKEN_KEY = "dns_infomaniak_token"  # noqa: S105
"""The key of the token in the credentials file of certbot-dns-infomaniak (``dns_infomaniak_token = <token>``)."""

type RecordType = Literal["A", "AAAA"]
"""The kinds of record the name holds: the IPv4 address and the IPv6 one."""


# The callers read these two as outcomes ("unavailable", "refused"), not as errors named like exceptions.
class DnsUnavailable(Exception):  # noqa: N818
    """Infomaniak cannot be used: no network, no answer in time, an answer that cannot be read, or no token."""


class DnsRefused(Exception):  # noqa: N818
    """Infomaniak refused: an HTTP error status, or an answer whose ``result`` is not ``success`` (even in a 200)."""

    status: int
    """The HTTP status of the answer."""

    def __init__(self, status: int, detail: str = "") -> None:
        super().__init__(
            f"Infomaniak answered HTTP {status}: {detail}" if detail else f"Infomaniak answered HTTP {status}"
        )
        self.status = status


@dataclass(frozen=True)
class DnsRecord:
    """An ``A`` or ``AAAA`` record of the name, as Infomaniak holds it."""

    id: int
    """Its identifier in the zone, to correct or delete it."""

    type: RecordType
    """``A`` for an IPv4 address, ``AAAA`` for an IPv6 one."""

    target: str
    """The address it gives."""

    ttl: int
    """Seconds the resolvers keep it."""


def read_token(path: Path) -> str:
    """Return the token of the credentials file ``path``, the one line ``dns_infomaniak_token = <token>``.

    Other lines and comments are skipped. The file is read at each call: a corrected file is enough. A file that cannot
    be read, or that has no token, is a ``DnsUnavailable`` that says nothing of the content.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        reason = type(error).__name__
    else:
        for line in lines:
            key, _, value = line.partition("=")
            if key.strip() == TOKEN_KEY and value.strip():
                return value.strip()
        reason = f"no {TOKEN_KEY} line"
    # Raised here, out of the handler: no cause, no context, whatever the error held of the file.
    raise DnsUnavailable(f"cannot read the token in {path}: {reason}")


class DnsApi(Protocol):
    """What the name watcher needs from the DNS of Infomaniak: ``InfomaniakClient``, or a stand-in in the tests."""

    async def records(self, source: str) -> list[DnsRecord]:
        """Return the ``A`` and ``AAAA`` records of the name ``source`` (relative to the zone, ``sentinelle``)."""
        ...

    async def create(self, source: str, type: RecordType, target: str) -> None:
        """Create a record of the name ``source``, with the TTL ``RECORD_TTL_S``."""
        ...

    async def update(self, record_id: int, target: str) -> None:
        """Give the record ``record_id`` the address ``target`` and the TTL ``RECORD_TTL_S``."""
        ...

    async def delete(self, record_id: int) -> None:
        """Delete the record ``record_id``."""
        ...

    async def aclose(self) -> None:
        """Close the connections to Infomaniak."""
        ...


class InfomaniakClient:
    """The client of the DNS API of Infomaniak, for the zone ``zone``. It follows ``DnsApi``.

    A failure to talk to Infomaniak is a ``DnsUnavailable``, a refusal a ``DnsRefused``: no ``httpx`` error comes out.
    The token is read from ``credentials`` at each call. ``timeout_s`` is applied by httpx at each phase of a call, not
    to the call as a whole: a caller that needs a deadline wraps the call (``asyncio.timeout``). The connections are
    kept open between calls and belong to the event loop of the first call: use a client in one loop only, and close it
    with ``aclose``.
    """

    def __init__(
        self,
        zone: str,
        credentials: Path,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = INFOMANIAK_TIMEOUT_S,
    ) -> None:
        """Prepare a client of ``zone`` with the token of ``credentials``; ``transport`` replaces the network."""
        self._records_path = f"/2/zones/{zone}/records"
        self._credentials = credentials
        # trust_env=False: HTTP_PROXY and the like would send the token to a proxy instead of Infomaniak.
        self._client = httpx.AsyncClient(base_url=API_URL, transport=transport, timeout=timeout_s, trust_env=False)

    async def records(self, source: str) -> list[DnsRecord]:
        """Return the ``A`` and ``AAAA`` records of the name ``source``, the other names and types left out."""
        data = await self._send("GET", self._records_path)
        items = data.get("data")
        if not isinstance(items, list):
            raise DnsUnavailable("Infomaniak answered the records without a list")
        # shortcut: nobody measured whether Infomaniak pages this answer, so an answer that says it has more than one
        # page is refused rather than read in part (the watcher would create the record again at every round); read
        # the next pages if the hand trial on the Pi shows that the zone of a real domain has some.
        pages, total = data.get("pages"), data.get("total")
        if (isinstance(pages, int) and pages > 1) or (isinstance(total, int) and total > len(items)):
            raise DnsUnavailable("Infomaniak paged the records: only the first page would be read")
        records: list[DnsRecord] = []
        for item in items:
            if not isinstance(item, dict) or item.get("source") != source or item.get("type") not in ("A", "AAAA"):
                continue
            record_id, target, ttl = item.get("id"), item.get("target"), item.get("ttl")
            if not (isinstance(record_id, int) and isinstance(target, str) and isinstance(ttl, int)):
                raise DnsUnavailable("Infomaniak answered a record that cannot be read")
            records.append(DnsRecord(id=record_id, type=item["type"], target=target, ttl=ttl))
        return records

    async def create(self, source: str, type: RecordType, target: str) -> None:
        """Create a record of the name ``source``, with the TTL ``RECORD_TTL_S``."""
        await self._send(
            "POST", self._records_path, json={"type": type, "source": source, "target": target, "ttl": RECORD_TTL_S}
        )

    async def update(self, record_id: int, target: str) -> None:
        """Give the record ``record_id`` the address ``target`` and the TTL ``RECORD_TTL_S``."""
        await self._send("PUT", f"{self._records_path}/{record_id}", json={"ttl": RECORD_TTL_S, "target": target})

    async def delete(self, record_id: int) -> None:
        """Delete the record ``record_id``."""
        await self._send("DELETE", f"{self._records_path}/{record_id}")

    async def aclose(self) -> None:
        """Close the connections to Infomaniak."""
        await self._client.aclose()

    async def _send(self, method: str, path: str, *, json: object = None) -> dict[str, Any]:
        """Send a request and return the JSON object of the answer, or raise ``DnsUnavailable`` or ``DnsRefused``."""
        # In a thread: a disk read must not hold the event loop of the web service.
        token = await asyncio.to_thread(read_token, self._credentials)
        headers = {"Authorization": f"Bearer {token}"}
        # Every outcome below is raised out of the handlers: an error of httpx holds the request, so the token, and
        # one of the encoding (a token that is not ASCII) holds the header whole. None of them is a cause or a context.
        failure = ""
        try:
            response = await self._client.request(method, path, json=json, headers=headers)
        except (httpx.HTTPError, UnicodeError) as error:
            response = None
            failure = type(error).__name__
        if response is None:
            raise DnsUnavailable(f"Infomaniak did not answer {method} {path}: {failure}")
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise DnsUnavailable(
                f"Infomaniak answered {method} {path} (HTTP {response.status_code}) without a JSON object"
            )
        if response.is_error or data.get("result") != "success":
            error_body = data.get("error")
            code = error_body.get("code") if isinstance(error_body, dict) else None
            raise DnsRefused(response.status_code, code if isinstance(code, str) else "")
        return data
