import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from datetime import datetime

import pytest
from django.db import connections
from django.utils import timezone

from marmotte.base.tests.log_lines import log_lines
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.phones.utils.recipients import launch_refusal
from marmotte.phones.utils.recipients import set_receives_alerts
from marmotte.phones.utils.recipients import take_alerts

LOGGER = "marmotte.phones"
"""The logger the rules of the recipients write to, and the ones below it."""

NOW = datetime(2026, 11, 30, 14, 32, tzinfo=UTC)
"""The instant given to the functions, which a test never waits for."""


def _launch(service: Service) -> None:
    """Put the babyphone in service, as if the parents had launched ``service``."""
    state = ModeState.load()
    state.service = service.value
    state.save()


def _kill_subscription(phone: Phone) -> None:
    """The push service ended the subscription of ``phone``."""
    PushSubscription.objects.filter(phone=phone).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")


def _sent(kind: NotificationKind) -> list[tuple[int, ...]]:
    """Return, for each queued notification of ``kind``, the identifiers of the phones it is queued for."""
    result = []
    for notification in Notification.objects.filter(kind=kind).order_by("created_at", "id"):
        deliveries = Delivery.objects.filter(notification=notification).order_by("subscription__phone_id")
        result.append(tuple(deliveries.values_list("subscription__phone_id", flat=True)))
    return result


@pytest.mark.django_db
class TestSetReceivesAlerts:
    def test_removing_twice_sends_one_message(self) -> None:
        """Muting a phone that is already muted does nothing: its parents get one « Alertes coupées » only."""
        # GIVEN
        phone = make_phone("iPhone")
        other = make_phone("Pixel")
        # WHEN
        set_receives_alerts(phone, False, now=NOW)
        again = set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert again.receives_alerts is False
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(phone.pk,)]
        other.refresh_from_db()
        assert other.receives_alerts is True

    def test_removing_uses_the_state_of_the_database(self) -> None:
        """A phone object read before another request muted the phone does not send the message again."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel")
        stale = Phone.objects.get(pk=phone.pk)
        set_receives_alerts(phone, False, now=NOW)
        # WHEN
        set_receives_alerts(stale, False, now=NOW)
        # THEN
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(phone.pk,)]

    def test_last_recipient_cannot_be_removed_in_service(self) -> None:
        """In service, the only phone that receives the alerts cannot be muted: nothing changes, nothing is queued."""
        # GIVEN
        phone = make_phone("iPhone")
        _launch(Service.SIESTE)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            set_receives_alerts(phone, False, now=NOW)
        assert refusal.value.code is RefusalCode.LAST_RECIPIENT
        phone.refresh_from_db()
        assert phone.receives_alerts is True
        assert Notification.objects.count() == 0

    def test_the_last_reachable_recipient_cannot_be_removed_in_service(self) -> None:
        """A recipient whose subscription is invalid reaches nobody: it does not let the last reachable one go."""
        # GIVEN
        phone = make_phone("iPhone")
        _kill_subscription(make_phone("Pixel"))
        _launch(Service.SILENT)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            set_receives_alerts(phone, False, now=NOW)
        assert refusal.value.code is RefusalCode.LAST_RECIPIENT
        phone.refresh_from_db()
        assert phone.receives_alerts is True

    @pytest.mark.parametrize("reachable_elsewhere", [False, True])
    def test_a_dead_subscription_can_always_be_muted(self, reachable_elsewhere: bool) -> None:
        """A device that cannot be reached takes nothing away when muted, even with nobody else to alert."""
        # GIVEN
        phone = make_phone("iPhone")
        _kill_subscription(phone)
        make_phone("Pixel", receives_alerts=reachable_elsewhere)
        _launch(Service.SIESTE)
        # WHEN
        result = set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert result.receives_alerts is False

    def test_not_a_last_recipient_can_be_removed_in_service(self) -> None:
        """In service, a phone can be muted while another one still receives the alerts."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel")
        _launch(Service.SIESTE)
        # WHEN
        result = set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert result.receives_alerts is False
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(phone.pk,)]

    def test_last_recipient_can_be_removed_in_setup(self) -> None:
        """Outside a service, the only recipient can be muted: the babyphone is not watching anyway."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        result = set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert result.receives_alerts is False
        phone.refresh_from_db()
        assert phone.receives_alerts is False
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(phone.pk,)]

    def test_adding_sends_recipient_added(self) -> None:
        """Turning the alerts on queues « Alertes activées » for this phone only."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        make_phone("Pixel")
        # WHEN
        result = set_receives_alerts(phone, True, now=NOW)
        # THEN
        assert result.receives_alerts is True
        phone.refresh_from_db()
        assert phone.receives_alerts is True
        assert _sent(NotificationKind.RECIPIENT_ADDED) == [(phone.pk,)]
        assert Notification.objects.count() == 1

    def test_adding_twice_sends_one_message(self) -> None:
        """Turning the alerts on for a phone that already receives them does nothing."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        set_receives_alerts(phone, True, now=NOW)
        # WHEN
        set_receives_alerts(phone, True, now=NOW)
        # THEN
        assert _sent(NotificationKind.RECIPIENT_ADDED) == [(phone.pk,)]

    def test_adding_and_removing_log_the_phone_by_its_id(self, caplog: pytest.LogCaptureFixture) -> None:
        """Turning the alerts on, then off, writes one INFO line each, with the id of the phone and not its name."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        make_phone("Pixel")
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            set_receives_alerts(phone, True, now=NOW)
            set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [
            (logging.INFO, f"Recipient added: phone={phone.pk}"),
            (logging.INFO, f"Recipient removed: phone={phone.pk}"),
        ]

    def test_no_change_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """A phone already in the requested state is left alone: no line."""
        # GIVEN
        phone = make_phone("iPhone")
        muted = make_phone("Pixel", receives_alerts=False)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            set_receives_alerts(phone, True, now=NOW)
            set_receives_alerts(muted, False, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_refusal_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """Muting the last recipient in service is an expected answer, not an event: no line."""
        # GIVEN
        phone = make_phone("iPhone")
        _launch(Service.SILENT)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            set_receives_alerts(phone, False, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_unknown_phone_is_refused_by_the_database(self) -> None:
        """A phone deleted in the meantime raises ``Phone.DoesNotExist`` instead of being written again."""
        # GIVEN
        phone = make_phone("iPhone")
        Phone.objects.filter(pk=phone.pk).delete()
        # WHEN / THEN
        with pytest.raises(Phone.DoesNotExist):
            set_receives_alerts(phone, True, now=NOW)
        assert Phone.objects.count() == 0


@pytest.mark.django_db
class TestTakeAlerts:
    def test_makes_this_phone_the_only_recipient(self) -> None:
        """The other phones are muted and told so; this phone, already a recipient, is told nothing."""
        # GIVEN
        phone = make_phone("iPhone")
        other = make_phone("Pixel")
        muted = make_phone("iPad", receives_alerts=False)
        # WHEN
        phones = take_alerts(phone, now=NOW)
        # THEN
        assert [(each.pk, each.receives_alerts) for each in phones] == [
            (phone.pk, True),
            (other.pk, False),
            (muted.pk, False),
        ]
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(other.pk,)]
        assert _sent(NotificationKind.RECIPIENT_ADDED) == []

    def test_adds_this_phone_if_it_was_not_a_recipient(self) -> None:
        """A muted phone that takes the alerts is told « Alertes activées »; the recipient it replaces is muted."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        other = make_phone("Pixel")
        # WHEN
        phones = take_alerts(phone, now=NOW)
        # THEN
        assert [(each.pk, each.receives_alerts) for each in phones] == [(phone.pk, True), (other.pk, False)]
        assert _sent(NotificationKind.RECIPIENT_ADDED) == [(phone.pk,)]
        assert _sent(NotificationKind.RECIPIENT_REMOVED) == [(other.pk,)]

    def test_logs_the_phone_and_the_phones_removed(self, caplog: pytest.LogCaptureFixture) -> None:
        """Taking the alerts writes one INFO line: the phone, whether it was added, the ids of the phones removed."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        other = make_phone("Pixel")
        third = make_phone("iPad")
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            take_alerts(phone, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [
            (logging.INFO, f"Alerts taken: phone={phone.pk} added=True removed_phones={[other.pk, third.pk]}")
        ]

    def test_taking_again_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """A phone that is already the only recipient changes nothing: no line."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel", receives_alerts=False)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            take_alerts(phone, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_works_in_service(self) -> None:
        """In service, taking the alerts is allowed: this phone stays a recipient, so there is always one."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel")
        _launch(Service.SIESTE)
        # WHEN
        phones = take_alerts(phone, now=NOW)
        # THEN
        assert [each.receives_alerts for each in phones] == [True, False]

    def test_a_dead_subscription_takes_the_alerts_from_nobody_in_service(self) -> None:
        """In service, a device that cannot be reached does not mute one that can."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        _kill_subscription(phone)
        other = make_phone("Pixel")
        _launch(Service.SIESTE)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            take_alerts(phone, now=NOW)
        assert refusal.value.code is RefusalCode.LAST_RECIPIENT
        other.refresh_from_db()
        assert other.receives_alerts is True

    @pytest.mark.parametrize("service", [None, Service.SIESTE], ids=["out-of-service", "nobody-reachable"])
    def test_a_dead_subscription_takes_the_alerts_otherwise(self, service: Service | None) -> None:
        """Out of service, or when nobody can be reached anyway, the rule does not hold anything back."""
        # GIVEN
        phone = make_phone("iPhone", receives_alerts=False)
        _kill_subscription(phone)
        other = make_phone("Pixel")
        if service is not None:
            _kill_subscription(other)
            _launch(service)
        # WHEN
        take_alerts(phone, now=NOW)
        # THEN
        other.refresh_from_db()
        assert other.receives_alerts is False

    def test_taking_twice_sends_nothing_more(self) -> None:
        """Taking the alerts again, as the only recipient, queues no message."""
        # GIVEN
        phone = make_phone("iPhone")
        make_phone("Pixel")
        take_alerts(phone, now=NOW)
        # WHEN
        take_alerts(phone, now=NOW)
        # THEN
        assert Notification.objects.count() == 1

    def test_unknown_phone_changes_nothing(self) -> None:
        """A phone deleted in the meantime raises ``Phone.DoesNotExist``, and no other phone is muted."""
        # GIVEN
        phone = make_phone("iPhone")
        other = make_phone("Pixel")
        Phone.objects.filter(pk=phone.pk).delete()
        # WHEN / THEN
        with pytest.raises(Phone.DoesNotExist):
            take_alerts(phone, now=NOW)
        other.refresh_from_db()
        assert other.receives_alerts is True
        assert Notification.objects.count() == 0


@pytest.mark.django_db
class TestLaunchRefusal:
    def test_no_recipient(self) -> None:
        """Without any phone that receives the alerts, a mode cannot be launched."""
        # GIVEN
        make_phone("iPhone", receives_alerts=False)
        # WHEN
        refusal = launch_refusal()
        # THEN
        assert refusal is RefusalCode.NO_RECIPIENT

    def test_no_phone_at_all(self) -> None:
        """Without any phone, there is no recipient either."""
        # WHEN
        refusal = launch_refusal()
        # THEN
        assert refusal is RefusalCode.NO_RECIPIENT

    def test_no_valid_recipient(self) -> None:
        """A recipient whose subscription is invalid cannot receive: the parents must open the app on it again."""
        # GIVEN
        phone = make_phone("iPhone")
        PushSubscription.objects.filter(phone=phone).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        make_phone("Pixel", receives_alerts=False)
        # WHEN
        refusal = launch_refusal()
        # THEN
        assert refusal is RefusalCode.NO_VALID_RECIPIENT

    def test_ok(self) -> None:
        """One recipient with a valid subscription is enough, whatever the other phones are."""
        # GIVEN
        make_phone("iPhone")
        invalid = make_phone("Pixel")
        PushSubscription.objects.filter(phone=invalid).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        refusal = launch_refusal()
        # THEN
        assert refusal is None


@pytest.mark.django_db(transaction=True)
class TestConcurrentRemovals:
    def test_concurrent_removals_keep_one_recipient(self) -> None:
        """In service, two requests that each mute the other phone at the same time cannot mute both."""
        # GIVEN
        first = make_phone("iPhone")
        second = make_phone("Pixel")
        _launch(Service.SIESTE)
        barrier = threading.Barrier(2)

        def remove(phone_id: int) -> RefusalCode | None:
            """Mute a phone as a request would, in a thread of its own, once both threads are ready."""
            try:
                phone = Phone.objects.get(pk=phone_id)
                barrier.wait(timeout=10)
                set_receives_alerts(phone, False)
            except ActionRefused as refusal:
                return refusal.code
            finally:
                connections.close_all()
            return None

        # WHEN
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(remove, first.pk), pool.submit(remove, second.pk)]
            results = [future.result(timeout=30) for future in futures]
        # THEN
        assert sorted(results, key=str) == [None, RefusalCode.LAST_RECIPIENT]
        assert Phone.objects.filter(receives_alerts=True).count() == 1
        assert Notification.objects.filter(kind=NotificationKind.RECIPIENT_REMOVED).count() == 1
