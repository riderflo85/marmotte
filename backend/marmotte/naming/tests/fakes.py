"""Test double of the DNS API of Infomaniak: a stand-in for the API that the test sets and reads."""

from dataclasses import replace

from marmotte.naming.utils.infomaniak import RECORD_TTL_S
from marmotte.naming.utils.infomaniak import DnsRecord
from marmotte.naming.utils.infomaniak import DnsRefused
from marmotte.naming.utils.infomaniak import RecordType


class FakeDns:
    """A DNS API that keeps its records in memory. It follows ``DnsApi`` and behaves as Infomaniak does.

    It holds the records of one name, whatever ``source`` is asked: the test sets ``stored`` and ``error``, and reads
    ``stored`` and ``calls``. Like the real one, ``create`` and ``update`` give the record the TTL ``RECORD_TTL_S``, and
    ``update`` and ``delete`` refuse (HTTP 404) a record that does not exist.
    """

    def __init__(self, records: list[DnsRecord] | None = None) -> None:
        self.stored: list[DnsRecord] = list(records or [])
        """The records, as the API holds them."""
        self.error: Exception | None = None
        """An error every call raises (after it is noted in ``calls``) instead of acting: ``DnsUnavailable``…"""
        self.calls: list[tuple[str, ...]] = []
        """Every call in order, the failed ones included: the method name, then its arguments as text."""
        self._next_id = max((record.id for record in self.stored), default=0) + 1

    def _enter(self, *call: str) -> None:
        """Note ``call``, and raise ``error`` if the test set one."""
        self.calls.append(call)
        if self.error is not None:
            raise self.error

    def _index(self, record_id: int) -> int:
        """Return the place of the record ``record_id`` in ``stored``, or raise the refusal of the real API."""
        for index, record in enumerate(self.stored):
            if record.id == record_id:
                return index
        raise DnsRefused(404, "not_found")

    async def records(self, source: str) -> list[DnsRecord]:
        self._enter("records", source)
        return list(self.stored)

    async def create(self, source: str, type: RecordType, target: str) -> None:
        self._enter("create", source, type, target)
        self.stored.append(DnsRecord(id=self._next_id, type=type, target=target, ttl=RECORD_TTL_S))
        self._next_id += 1

    async def update(self, record_id: int, target: str) -> None:
        self._enter("update", str(record_id), target)
        index = self._index(record_id)
        self.stored[index] = replace(self.stored[index], target=target, ttl=RECORD_TTL_S)

    async def delete(self, record_id: int) -> None:
        self._enter("delete", str(record_id))
        del self.stored[self._index(record_id)]

    async def aclose(self) -> None:
        self.calls.append(("aclose",))
