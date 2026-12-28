import asyncio
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.queue import enqueue
from marmotte.status.utils.queue_rescue import QueueRescue

NOW = datetime(2026, 12, 2, 14, 32, 45, tzinfo=UTC)
"""The time the rescue reads."""


def queue(kind: NotificationKind, age_s: float) -> None:
    """Queue ``kind`` for one phone, ``age_s`` seconds before ``NOW``."""
    at = NOW - timedelta(seconds=age_s)
    enqueue(kind, at, now=at)


def tick(sender: FakePushSender, *, needed: bool = True) -> None:
    """Run one round of a rescue, then close it."""
    rescue = QueueRescue(lambda: needed, lambda: sender, lambda: NOW)

    async def scenario() -> None:
        await rescue.tick()
        await rescue.aclose()

    asyncio.run(scenario())


@pytest.fixture(autouse=True)
def recipient() -> None:
    """A phone that receives the notifications."""
    make_phone("iPhone")


@pytest.mark.django_db(transaction=True)
class TestQueueRescue:
    def test_sends_everything_that_waits(self) -> None:
        """Alerts and information messages alike, under its own name."""
        # GIVEN
        queue(NotificationKind.CRY, 5)
        queue(NotificationKind.SIESTE_STARTED, 5)
        sender = FakePushSender()
        # WHEN
        tick(sender)
        # THEN
        assert len(sender.sent) == 2
        assert [(d.status, d.sent_by) for d in Delivery.objects.all()] == [(DeliveryStatus.SENT, Claimant.WEB)] * 2

    def test_leaves_what_waits_for_less_than_two_seconds(self) -> None:
        """What is fresh is left to the service and to the safety net of the detection."""
        # GIVEN
        queue(NotificationKind.CRY, 1)
        sender = FakePushSender()
        # WHEN
        tick(sender)
        # THEN
        assert sender.sent == []

    def test_nothing_while_the_service_works(self) -> None:
        """No sender is even built."""
        # GIVEN
        queue(NotificationKind.CRY, 5)

        def build() -> FakePushSender:
            raise AssertionError("no sender is needed")

        # WHEN
        asyncio.run(QueueRescue(lambda: False, build, lambda: NOW).tick())
        # THEN
        assert Delivery.objects.get().status == DeliveryStatus.PENDING

    def test_the_sender_is_made_once(self) -> None:
        """The keys are read at the first need, not every second."""
        # GIVEN
        made: list[FakePushSender] = []

        def build() -> FakePushSender:
            made.append(FakePushSender())
            return made[-1]

        rescue = QueueRescue(lambda: True, build, lambda: NOW)

        async def scenario() -> None:
            for _ in range(3):
                await rescue.tick()
            await rescue.aclose()

        # WHEN
        asyncio.run(scenario())
        # THEN
        assert len(made) == 1

    def test_expires_what_is_overdue(self) -> None:
        """Without the service, the rescue ends what has no retry left, rather than sending it late."""
        # GIVEN
        queue(NotificationKind.CRY, 3600)
        Delivery.objects.update(attempts=3, next_attempt_at=NOW - timedelta(seconds=60))
        sender = FakePushSender()
        # WHEN
        tick(sender)
        # THEN
        assert sender.sent == []
        assert Delivery.objects.get().status == DeliveryStatus.EXPIRED

    def test_closes_the_connection_of_its_thread(self) -> None:
        """The thread of the send is not the one of Django's requests: nobody else closes its connection."""
        # GIVEN
        used: list[BaseDatabaseWrapper] = []

        def build() -> FakePushSender:
            used.append(connections["default"])
            return FakePushSender()

        # WHEN
        asyncio.run(QueueRescue(lambda: True, build, lambda: NOW).tick())
        # THEN
        assert used[0] is not connections["default"]
        assert used[0].connection is None

    def test_closes_the_connections_of_the_sends(self) -> None:
        """Each send runs in a thread of the pool, with a connection of its own."""
        # GIVEN
        queue(NotificationKind.CRY, 5)
        used: list[BaseDatabaseWrapper] = []

        class Notes(FakePushSender):
            def send(self, target: PushTarget, message: PushMessage) -> SendResult:
                used.append(connections["default"])
                return super().send(target, message)

        # WHEN
        tick(Notes())
        # THEN
        assert used[0] is not connections["default"]
        assert used[0].connection is None

    def test_no_double_when_the_service_comes_back(self) -> None:
        """The service claims while the web sends: the delivery leaves once."""
        # GIVEN
        queue(NotificationKind.CRY, 5)
        service = FakePushSender()
        taken: list[int] = []

        class ServiceComesBack(FakePushSender):
            def send(self, target: PushTarget, message: PushMessage) -> SendResult:
                taken.append(process_due(service, Claimant.SERVICE, lambda: NOW))
                return super().send(target, message)

        web = ServiceComesBack()
        # WHEN
        tick(web)
        # THEN
        assert (len(web.sent), service.sent, taken) == (1, [], [0])
