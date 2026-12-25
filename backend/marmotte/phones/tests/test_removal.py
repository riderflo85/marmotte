import logging
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.contrib.auth.hashers import make_password

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.service import NotificationService
from marmotte.notifications.service import purge_old
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.subscriptions import subscribe
from marmotte.phones.models import Phone
from marmotte.phones.utils import removal
from marmotte.phones.utils.removal import remove_phone

CODE = "correct-horse"
"""Security code of the nest of the tests."""
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
"""When the tests remove a device."""


@pytest.fixture
def nest(db: None) -> Nest:
    """The nest, whose security code is ``CODE``."""
    return Nest.objects.create(name="Test burrow", security_code_hash=make_password(CODE))


def _admin(name: str = "Admin phone", **options: object) -> Phone:
    """A device of the super admin, without alerts unless asked."""
    person = Person.objects.filter(is_admin=True).first() or make_person("Parent A", is_admin=True)
    return make_phone(name, person=person, receives_alerts=bool(options.get("receives_alerts", False)))


def _refusal(caller: Phone, target_id: int, security_code: str | None = None) -> RefusalCode:
    with pytest.raises(ActionRefused) as refused:
        remove_phone(caller, target_id, security_code, now=NOW)
    return refused.value.code


def _active(phone: Phone) -> bool:
    return Phone.objects.filter(pk=phone.pk).exists()


@pytest.mark.django_db
@pytest.mark.usefixtures("nest")
class TestRemovePhone:
    @pytest.mark.parametrize(
        ("caller_is_admin", "own", "code", "refusal"),
        [
            (False, True, None, None),
            (False, False, CODE, None),
            (False, False, None, RefusalCode.WRONG_SECURITY_CODE),
            (False, False, "wrong-code", RefusalCode.WRONG_SECURITY_CODE),
            (True, True, None, None),
            (True, False, None, None),
        ],
        ids=[
            "member-own",
            "member-other-with-code",
            "member-other-without-code",
            "member-other-wrong-code",
            "admin-own",
            "admin-other",
        ],
    )
    def test_rights(self, caller_is_admin: bool, own: bool, code: str | None, refusal: RefusalCode | None) -> None:
        """Each removes their own devices; another's needs the security code, except for the super admin."""
        # GIVEN
        admin = _admin()
        member = make_person("Parent B")
        caller = _admin("Second") if caller_is_admin else make_phone("Member phone", person=member)
        person = caller.person if own else make_person("Parent C")
        target = make_phone("Target", person=person, receives_alerts=False)
        # WHEN
        if refusal is None:
            remove_phone(caller, target.pk, code, now=NOW)
        else:
            assert _refusal(caller, target.pk, code) == refusal
        # THEN
        assert _active(target) is (refusal is not None)
        assert _active(admin)

    def test_removal_takes_the_key_the_alerts_and_the_waiting_messages(self) -> None:
        """A removed device keeps only its goodbye: no key, no alerts, no delivery still waiting; a sent one stays."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", key="target-key")
        enqueue(NotificationKind.CRY, NOW, now=NOW, to=[target])
        sent = enqueue(NotificationKind.TEST, NOW, now=NOW, to=[target])
        Delivery.objects.filter(notification=sent).update(status=DeliveryStatus.SENT)
        # WHEN
        remove_phone(admin, target.pk, None, now=NOW)
        # THEN
        removed = Phone.all_objects.get(pk=target.pk)
        assert (removed.revoked_at, removed.key_hash, removed.receives_alerts) == (NOW, None, False)
        kinds = Delivery.objects.filter(subscription__phone=removed).values_list("notification__kind", flat=True)
        assert sorted(kinds) == sorted([NotificationKind.DEVICE_REMOVED, NotificationKind.TEST])

    def test_unknown_or_removed_target(self) -> None:
        """A device that is not in the nest, or no longer, is unknown."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", receives_alerts=False)
        remove_phone(admin, target.pk, None, now=NOW)
        # WHEN / THEN
        for unknown in (target.pk, 9999):
            with pytest.raises(Phone.DoesNotExist):
                remove_phone(admin, unknown, None, now=NOW)

    def test_the_last_admin_device_stays(self) -> None:
        """The last device of the super admin is refused to everyone, itself included, before any code is tried."""
        # GIVEN
        admin = _admin()
        member = make_phone("Member phone")
        # WHEN / THEN
        assert _refusal(admin, admin.pk) == RefusalCode.LAST_ADMIN_DEVICE
        assert _refusal(member, admin.pk, "wrong-code") == RefusalCode.LAST_ADMIN_DEVICE
        assert _active(admin)

    def test_two_admin_devices_cannot_remove_each_other(self) -> None:
        """The second of two removals that cross finds its caller gone: one admin device always stays."""
        # GIVEN
        first = _admin()
        second = _admin("Second")
        remove_phone(first, second.pk, None, now=NOW)
        # WHEN / THEN
        assert _refusal(second, first.pk) == RefusalCode.NOT_PAIRED
        assert _active(first)

    @pytest.mark.parametrize(
        ("service", "countdown", "refused"),
        [
            (Service.SIESTE, False, True),
            (Service.SIESTE, True, True),
            (Service.SILENT, False, True),
            (Service.NONE, False, False),
        ],
        ids=["sieste", "countdown", "silent", "out-of-service"],
    )
    def test_the_last_recipient_stays_in_service(self, service: Service, countdown: bool, refused: bool) -> None:
        """In service, the last subscribed recipient cannot be removed; out of service it can."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target")
        row = ModeState.load()
        row.service = service
        if countdown:
            row.boot_id = "b"
            row.countdown_ends_at_s = 30.0
        row.save()
        # WHEN
        if refused:
            assert _refusal(admin, target.pk) == RefusalCode.LAST_RECIPIENT
        else:
            remove_phone(admin, target.pk, None, now=NOW)
        # THEN
        assert _active(target) is refused

    @pytest.mark.parametrize("dead", ["the-target", "the-other"])
    def test_a_dead_subscription_reaches_nobody(self, dead: str) -> None:
        """In service, a dead device can be removed, and does not let the last reachable one be removed."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target")
        other = make_phone("Other")
        broken = target if dead == "the-target" else other
        PushSubscription.objects.filter(phone=broken).update(invalid_at=NOW, invalid_reason="HTTP 410")
        row = ModeState.load()
        row.service = Service.SILENT
        row.save()
        # WHEN
        if dead == "the-target":
            remove_phone(admin, target.pk, None, now=NOW)
        else:
            assert _refusal(admin, target.pk) == RefusalCode.LAST_RECIPIENT
        # THEN
        assert _active(target) is (dead == "the-other")

    def test_a_wrong_code_blocks_that_device_only(self) -> None:
        """Five wrong codes make the calling device wait, not another one; no check() by hand."""
        # GIVEN
        _admin()
        caller = make_phone("Member phone")
        other = make_phone("Other phone")
        target = make_phone("Target", receives_alerts=False)
        for _ in range(5):
            assert _refusal(caller, target.pk, "wrong-code") == RefusalCode.WRONG_SECURITY_CODE
        # WHEN / THEN
        assert _refusal(caller, target.pk, CODE) == RefusalCode.TOO_MANY_ATTEMPTS
        remove_phone(other, target.pk, CODE, now=NOW)
        assert not _active(target)

    def test_a_code_changed_during_the_check_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The code is checked outside the write transaction, which looks again at what may have changed."""
        # GIVEN
        _admin()
        caller = make_phone("Member phone")
        target = make_phone("Target", receives_alerts=False)
        check = removal.check_security_code

        def then_changes(phone: Phone, code: str | None) -> str:
            checked = check(phone, code)
            Nest.objects.update(security_code_hash=make_password("another-code"))
            return checked

        monkeypatch.setattr(removal, "check_security_code", then_changes)
        # WHEN / THEN
        assert _refusal(caller, target.pk, CODE) == RefusalCode.WRONG_SECURITY_CODE
        assert _active(target)

    def test_a_sieste_started_during_the_check_keeps_the_last_recipient(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The write transaction checks again that a recipient is left."""
        # GIVEN
        _admin()
        caller = make_phone("Member phone", receives_alerts=False)
        target = make_phone("Target")
        check = removal.check_security_code

        def then_a_sieste_starts(phone: Phone, code: str | None) -> str:
            checked = check(phone, code)
            ModeState.load()
            ModeState.objects.update(service=Service.SIESTE)
            return checked

        monkeypatch.setattr(removal, "check_security_code", then_a_sieste_starts)
        # WHEN / THEN
        assert _refusal(caller, target.pk, CODE) == RefusalCode.LAST_RECIPIENT
        assert _active(target)

    def test_the_log_counts_the_waiting_messages_dropped(self, caplog: pytest.LogCaptureFixture) -> None:
        """The line of a removal says how many waiting deliveries were dropped."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", receives_alerts=False)
        for _ in range(2):
            enqueue(NotificationKind.TEST, NOW, now=NOW, to=[target])
        # WHEN
        with caplog.at_level(logging.INFO, logger=removal.__name__):
            remove_phone(admin, target.pk, None, now=NOW)
        # THEN
        assert f"Device removed: phone={target.pk} by_phone={admin.pk} dropped_deliveries=2" in caplog.messages


@pytest.mark.django_db
@pytest.mark.usefixtures("nest")
class TestGoodbye:
    def test_goodbye_is_delivered_after_the_removal(self) -> None:
        """The goodbye is sent after the removal, and the row goes at the next purge only."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", receives_alerts=False)
        remove_phone(admin, target.pk, None, now=NOW)
        sender = FakePushSender()
        now = [NOW]
        service = NotificationService(sender, clock=lambda: now[0])
        # WHEN
        service.run_once()
        # THEN
        assert [push.endpoint for push, _ in sender.sent] == [PushSubscription.objects.get(phone=target).endpoint]
        assert Phone.all_objects.filter(pk=target.pk).exists()
        # WHEN
        purge_old(NOW + timedelta(days=1))
        # THEN
        assert not Phone.all_objects.filter(pk=target.pk).exists()
        assert not PushSubscription.objects.filter(phone_id=target.pk).exists()
        assert _active(admin)
        assert Notification.objects.filter(kind=NotificationKind.DEVICE_REMOVED).exists()

    def test_a_row_with_a_waiting_delivery_is_not_purged(self) -> None:
        """The goodbye not yet sent keeps the row of the removed device."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", receives_alerts=False)
        remove_phone(admin, target.pk, None, now=NOW)
        # WHEN
        purge_old(NOW + timedelta(days=30))
        # THEN
        assert Phone.all_objects.filter(pk=target.pk).exists()

    @pytest.mark.parametrize("purged", [False, True])
    def test_the_browser_of_a_removed_device_can_be_paired_again(self, purged: bool) -> None:
        """Before or after the purge, the same endpoint subscribes under a new device, without the goodbye."""
        # GIVEN
        admin = _admin()
        target = make_phone("Target", endpoint="https://web.push.apple.com/again", receives_alerts=False)
        remove_phone(admin, target.pk, None, now=NOW)
        if purged:
            Delivery.objects.update(status=DeliveryStatus.SENT)
            purge_old(NOW)
        new = Phone.objects.create(name="Paired again", person=make_person("Parent C"))
        # WHEN
        subscribe(new, "https://web.push.apple.com/again", "client-key", "auth-secret")
        purge_old(NOW)
        # THEN
        assert PushSubscription.objects.get(endpoint="https://web.push.apple.com/again").phone_id == new.pk
        assert not Delivery.objects.filter(notification__kind=NotificationKind.DEVICE_REMOVED).exists() or purged

    def test_a_dead_subscription_of_a_revoked_phone_tells_nobody(self, caplog: pytest.LogCaptureFixture) -> None:
        """A goodbye refused as gone (410) does not tell the others that this device no longer gets the alerts."""
        # GIVEN
        admin = _admin(receives_alerts=True)
        target = make_phone("Target", endpoint="https://web.push.apple.com/dead")
        remove_phone(admin, target.pk, None, now=NOW)
        sender = FakePushSender()
        sender.respond("https://web.push.apple.com/dead", status_result(410))
        # WHEN
        with caplog.at_level(logging.WARNING):
            NotificationService(sender, clock=lambda: NOW).run_once()
        # THEN
        assert Delivery.objects.get(subscription__phone_id=target.pk).status == DeliveryStatus.GONE
        assert not Notification.objects.filter(kind=NotificationKind.SUBSCRIPTION_INVALID).exists()
        assert "no phone receives" not in caplog.text
