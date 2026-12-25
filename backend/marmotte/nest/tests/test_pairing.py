import threading
from collections.abc import Callable
from datetime import datetime
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import make_password
from django.db import OperationalError
from django.db import connection
from django.db import connections
from django.utils import timezone
from pytest_django import DjangoCaptureOnCommitCallbacks
from pytest_django import Settings

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.nest.utils import label
from marmotte.nest.utils import pairing
from marmotte.nest.utils.codes import hash_token
from marmotte.nest.utils.label import create_label_code
from marmotte.nest.utils.pairing import create_invitation
from marmotte.nest.utils.pairing import create_nest
from marmotte.nest.utils.pairing import join_nest
from marmotte.nest.utils.pairing import recover_admin
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.service import NotificationService
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.phones.models import Phone
from marmotte.status.tests.fakes import install_runtime

NEST_NAME = "Test burrow"
SECURITY_CODE = "test-security-code"
NOW = timezone.now()


@pytest.fixture
def label_code(settings: Settings, tmp_path: Path) -> str:
    """A label code in a data folder of the test."""
    settings.DATA_DIR = tmp_path
    return create_label_code()


def _nest() -> None:
    Nest.objects.create(name=NEST_NAME, security_code_hash=make_password(SECURITY_CODE))


def _admin(name: str = "Admin phone") -> Phone:
    """A device of the super admin, created once, with its subscription."""
    person = Person.objects.filter(is_admin=True).first() or make_person("Parent A", is_admin=True)
    return make_phone(name, person=person)


def _member(name: str = "Member phone", receives_alerts: bool = True, key: str | None = None) -> Phone:
    return make_phone(name, receives_alerts=receives_alerts, person=make_person("Parent B"), key=key)


def _person_id(phone: Phone) -> int:
    assert phone.person is not None
    return phone.person.pk


def _fill(count: int) -> list[Phone]:
    """Add ``count`` devices of other persons, seen more recently than any made before."""
    return [_member(f"Extra {number}") for number in range(count)]


def _invite(inviter: Phone, person_id: int | None = None, replaces_id: int | None = None) -> str:
    """Return the code of an invitation made at ``NOW``, for ``person_id`` or else a new person."""
    person_name = "Parent C" if person_id is None else None
    return create_invitation(inviter, person_id=person_id, person_name=person_name, replaces_id=replaces_id, now=NOW)[1]


def _join(
    code: str, now: datetime = NOW, nest_name: str = NEST_NAME, security_code: str = SECURITY_CODE
) -> tuple[Phone, str]:
    return join_nest(nest_name, security_code, code, "New device", now=now)


def _refusal(action: Callable[[], object]) -> ActionRefused:
    with pytest.raises(ActionRefused) as refusal:
        action()
    return refusal.value


def _told(kind: NotificationKind) -> list[str]:
    """Names of the devices a notification of ``kind`` is queued for, sorted."""
    deliveries = Delivery.objects.filter(notification__kind=kind).select_related("subscription__phone")
    return sorted(delivery.subscription.phone.name for delivery in deliveries)


def _no_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("slow hashing must not happen")

    monkeypatch.setattr(pairing, "make_password", refuse)
    monkeypatch.setattr(pairing, "check_password", refuse)


def _together(joins: list[Callable[[], object]], monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Run ``joins`` in threads that all pass the first look at their invitation before any of them writes."""
    all_checked = threading.Barrier(len(joins), timeout=10)

    def checked_together(typed: str, hashed: str) -> bool:
        all_checked.wait()
        return check_password(typed, hashed)

    monkeypatch.setattr(pairing, "check_password", checked_together)
    outcomes: list[object] = []

    def enter(join: Callable[[], object]) -> None:
        try:
            join()
            outcomes.append("in")
        except Exception as error:
            outcomes.append(getattr(error, "code", error))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=enter, args=(join,)) for join in joins]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return sorted(outcomes, key=str)


def _create(label_code: str) -> tuple[Phone, str]:
    return create_nest(label_code, NEST_NAME, SECURITY_CODE, "Parent A", "Admin phone", now=NOW)


@pytest.mark.django_db
class TestCreateNest:
    def test_creates_the_nest_and_its_admin(self, label_code: str) -> None:
        """The label code makes the nest, its super admin and a first device, known by the hash of its key."""
        # WHEN
        phone, key = _create(label_code)
        # THEN
        nest = Nest.current()
        assert nest is not None
        assert nest.name == NEST_NAME
        assert check_password(SECURITY_CODE, nest.security_code_hash)
        assert phone.person is not None
        assert (phone.person.name, phone.person.is_admin, phone.name) == ("Parent A", True, "Admin phone")
        assert phone.key_hash == hash_token(key)
        assert phone.receives_alerts is False

    def test_wrong_label_code_is_refused(self, label_code: str) -> None:
        """A wrong label code creates nothing."""
        # WHEN
        refusal = _refusal(lambda: _create("AAAAAAAAAA"))
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED
        assert Nest.current() is None
        assert not Person.objects.exists()

    def test_an_existing_nest_is_refused_before_any_hashing(
        self, label_code: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With a nest, nothing is hashed, not even the label code."""
        # GIVEN
        _nest()
        _no_hashing(monkeypatch)
        monkeypatch.setattr(pairing, "check_label_code", lambda typed: pytest.fail("label code checked"))
        # WHEN
        refusal = _refusal(lambda: _create(label_code))
        # THEN
        assert refusal.code == RefusalCode.NEST_EXISTS

    def test_a_nest_created_meanwhile_is_refused(self, label_code: str, monkeypatch: pytest.MonkeyPatch) -> None:
        """A nest that appears during the hashing is not replaced."""
        # GIVEN
        monkeypatch.setattr(pairing, "make_password", lambda code: _nest() or "hash")
        # WHEN
        refusal = _refusal(lambda: _create(label_code))
        # THEN
        assert refusal.code == RefusalCode.NEST_EXISTS
        assert not Person.objects.exists()


@pytest.mark.django_db
class TestCreateInvitation:
    def test_gives_a_code_kept_as_a_hash_for_five_minutes(self) -> None:
        """The code has 6 signs, only its hash is written, and it ends 5 minutes later."""
        # GIVEN
        inviter = _admin()
        # WHEN
        invitation, code = create_invitation(inviter, person_id=None, person_name="Parent C", replaces_id=None, now=NOW)
        # THEN
        assert len(code) == 6
        assert invitation.code_hash == hash_token(code)
        assert invitation.expires_at == NOW + timedelta(minutes=5)

    def test_a_second_one_cancels_the_first(self) -> None:
        """A device has one invitation at a time."""
        # GIVEN
        _nest()
        inviter = _admin()
        first = _invite(inviter)
        # WHEN
        second = _invite(inviter)
        # THEN
        assert Invitation.objects.get().code_hash == hash_token(second)
        assert _refusal(lambda: _join(first)).code == RefusalCode.PAIRING_REFUSED

    @pytest.mark.parametrize("target", ["person", "device", "device under another person"])
    def test_a_member_cannot_touch_the_super_admin(self, target: str) -> None:
        """A member invites neither under the name of the super admin nor in place of one of their devices."""
        # GIVEN
        admin = _admin()
        member = _member()
        person_id = _person_id(member if target == "device under another person" else admin)
        replaces_id = None if target == "person" else admin.pk
        # WHEN
        refusal = _refusal(lambda: _invite(member, person_id, replaces_id))
        # THEN
        assert refusal.code == RefusalCode.ADMIN_ONLY
        assert not Invitation.objects.exists()

    def test_the_super_admin_invites_under_their_name(self) -> None:
        """The super admin adds a device of their own."""
        # GIVEN
        admin = _admin()
        # WHEN
        _invite(admin, _person_id(admin))
        # THEN
        assert Invitation.objects.get().person == admin.person

    @pytest.mark.parametrize("case", ["other person", "new person"])
    def test_the_replaced_device_belongs_to_the_person(self, case: str) -> None:
        """A device of someone else cannot be replaced."""
        # GIVEN
        admin = _admin()
        member = _member()
        other = _member("Other phone")
        person_id = _person_id(member) if case == "other person" else None
        person_name = "Parent C" if person_id is None else None
        # WHEN / THEN
        with pytest.raises(Phone.DoesNotExist):
            create_invitation(admin, person_id=person_id, person_name=person_name, replaces_id=other.pk)

    def test_a_full_nest_is_refused_with_the_longest_unseen_device(self) -> None:
        """With 6 devices, the refusal names the one unused for the longest time."""
        # GIVEN
        admin = _admin()
        unseen = _fill(5)[2]
        Phone.objects.filter(pk=unseen.pk).update(last_seen_at=NOW - timedelta(days=30))
        # WHEN
        refusal = _refusal(lambda: _invite(admin))
        # THEN
        assert (refusal.code, refusal.phone_name) == (RefusalCode.NEST_FULL, unseen.name)

    def test_a_full_nest_allows_a_replacement(self) -> None:
        """A replacement takes no place."""
        # GIVEN
        admin = _admin()
        replaced = _fill(5)[0]
        # WHEN
        _invite(admin, _person_id(replaced), replaced.pk)
        # THEN
        assert Invitation.objects.get().replaces == replaced

    @pytest.mark.parametrize(
        ("taken", "typed", "suggested"),
        [
            (["Parent B"], "Parent B", "Parent B (1)"),
            (["Parent B", "Parent B (1)"], "Parent B", "Parent B (2)"),
            ([" Parent B "], "PARENT b", "PARENT b (1)"),
            (["Parent B (1)"], "Parent B (1)", "Parent B (1) (1)"),
            (["P" * 40], "P" * 40, "P" * 36 + " (1)"),
            (["P" * 35 + " Long"], "P" * 35 + " Long", "P" * 35 + " (1)"),
        ],
    )
    def test_a_taken_name_is_refused_with_a_free_one(self, taken: list[str], typed: str, suggested: str) -> None:
        """Two persons never share a name, whatever its case: the first free number is offered, within 40 signs."""
        # GIVEN
        inviter = _admin()
        for name in taken:
            make_person(name)
        earlier = _invite(inviter)
        # WHEN
        refusal = _refusal(
            lambda: create_invitation(inviter, person_id=None, person_name=typed, replaces_id=None, now=NOW)
        )
        # THEN
        assert (refusal.code, refusal.suggested_name) == (RefusalCode.NAME_TAKEN, suggested)
        assert Invitation.objects.get().code_hash == hash_token(earlier)

    def test_a_person_of_the_nest_gets_another_device(self) -> None:
        """A person chosen by identifier is not a second person of that name."""
        # GIVEN
        inviter = _member()
        # WHEN
        code = _invite(inviter, person_id=_person_id(inviter))
        # THEN
        assert Invitation.objects.get().code_hash == hash_token(code)

    def test_a_removed_inviter_is_refused(self) -> None:
        """A device removed since it was authenticated invites nobody."""
        # GIVEN
        member = _member()
        Phone.objects.filter(pk=member.pk).update(revoked_at=NOW)
        # WHEN
        refusal = _refusal(lambda: _invite(member))
        # THEN
        assert refusal.code == RefusalCode.NOT_PAIRED
        assert not Invitation.objects.exists()


@pytest.mark.django_db
class TestJoinNest:
    def test_lets_a_new_person_in(self) -> None:
        """The device and its person are created, without alerts, and the invitation is consumed."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        # WHEN
        phone, key = _join(f" {code[:3].lower()}-{code[3:]} ", nest_name="  TËST burrow ")
        # THEN
        assert phone.person is not None
        assert (phone.person.name, phone.person.is_admin) == ("Parent C", False)
        assert phone.key_hash == hash_token(key)
        assert phone.receives_alerts is False
        assert not Invitation.objects.exists()

    @pytest.mark.parametrize("wrong", [{"nest_name": "Other"}, {"code": "222222"}, {"security_code": "x" * 8}])
    def test_every_wrong_element_gives_the_same_refusal(self, wrong: dict[str, str]) -> None:
        """Nothing says which element is wrong, and the invitation is kept."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        # WHEN
        refusal = _refusal(
            lambda: _join(
                wrong.get("code", code),
                nest_name=wrong.get("nest_name", NEST_NAME),
                security_code=wrong.get("security_code", SECURITY_CODE),
            )
        )
        # THEN
        assert (refusal.code, refusal.detail) == (RefusalCode.PAIRING_REFUSED, pairing.REFUSED_DETAIL)
        assert Invitation.objects.count() == 1
        assert Phone.objects.count() == 1

    @pytest.mark.parametrize("wrong", [{"nest_name": "Other"}, {"code": "222222"}])
    def test_no_slow_hashing_for_a_wrong_name_or_invitation(
        self, wrong: dict[str, str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The security code is only checked when what comes with it is right."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        _no_hashing(monkeypatch)
        # WHEN
        refusal = _refusal(
            lambda: _join(
                wrong.get("code", code),
                nest_name=wrong.get("nest_name", NEST_NAME),
                security_code=wrong.get("security_code", SECURITY_CODE),
            )
        )
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED

    @pytest.mark.parametrize(("age", "accepted"), [(299, True), (300, False)])
    def test_an_invitation_ends_after_five_minutes(self, age: int, accepted: bool) -> None:
        """At exactly 5 minutes, the code is refused."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        later = NOW + timedelta(seconds=age)
        # WHEN / THEN
        if accepted:
            _join(code, now=later)
        else:
            assert _refusal(lambda: _join(code, now=later)).code == RefusalCode.PAIRING_REFUSED

    def test_a_used_invitation_is_refused(self) -> None:
        """A code serves once."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        _join(code)
        # WHEN
        refusal = _refusal(lambda: _join(code))
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED

    def test_a_security_code_changed_meanwhile_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The code checked must still be the one of the nest when the device is written."""
        # GIVEN
        _nest()
        code = _invite(_admin())

        def change(typed: str, hashed: str) -> bool:
            Nest.objects.update(security_code_hash="other")
            return True

        monkeypatch.setattr(pairing, "check_password", change)
        # WHEN
        refusal = _refusal(lambda: _join(code))
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED

    def test_a_full_nest_is_refused_at_the_door(self) -> None:
        """A place taken since the invitation refuses the entry, names a device and keeps the invitation."""
        # GIVEN
        _nest()
        admin = _admin()
        Phone.objects.filter(pk=admin.pk).update(last_seen_at=NOW - timedelta(days=30))
        code = _invite(admin)
        _fill(5)
        # WHEN
        refusal = _refusal(lambda: _join(code))
        # THEN
        assert (refusal.code, refusal.phone_name) == (RefusalCode.NEST_FULL, "Admin phone")
        assert Invitation.objects.count() == 1
        assert not Person.objects.filter(name="Parent C").exists()

    def test_a_full_nest_tells_nothing_to_a_wrong_code(self) -> None:
        """The name of a device is only given when the three elements are right."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        _fill(5)
        # WHEN
        refusal = _refusal(lambda: _join(code, security_code="x" * 8))
        # THEN
        assert (refusal.code, refusal.phone_name) == (RefusalCode.PAIRING_REFUSED, None)

    @pytest.mark.parametrize("alerts", [True, False])
    def test_a_replacement_takes_the_place_and_the_alerts(self, alerts: bool) -> None:
        """The old device is removed and told so; the new one receives the alerts if the old one did."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _member("Old phone", receives_alerts=alerts)
        _fill(4)
        code = _invite(admin, _person_id(old), old.pk)
        # WHEN
        phone, _ = _join(code)
        # THEN
        assert phone.receives_alerts is alerts
        assert phone.person == old.person
        assert Phone.all_objects.get(pk=old.pk).revoked_at == NOW
        assert Phone.objects.count() == 6
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Old phone"]

    def test_a_name_taken_since_the_invitation_is_numbered(self) -> None:
        """Of two pending invitations of one name, the second device to join creates the numbered person."""
        # GIVEN
        _nest()
        codes = [_invite(_admin()), _invite(_member())]
        # WHEN
        phones = [_join(code)[0] for code in codes]
        # THEN
        assert [phone.person.name for phone in phones if phone.person] == ["Parent C", "Parent C (1)"]

    def test_tells_the_inviter_and_the_super_admin(self) -> None:
        """The inviter and each device of the super admin are told once, the other members not."""
        # GIVEN
        _nest()
        _admin()
        _admin("Admin tablet")
        inviter = _member("Inviter")
        _member("Bystander")
        code = _invite(inviter)
        # WHEN
        _join(code)
        # THEN
        assert _told(NotificationKind.DEVICE_PAIRED) == ["Admin phone", "Admin tablet", "Inviter"]

    @pytest.mark.parametrize("by_itself", [False, True], ids=["another-invites", "it-invites"])
    def test_tells_the_replaced_device(self, by_itself: bool) -> None:
        """A replaced device gets one message, that it was removed, even when it is the one that invited."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _member()
        code = _invite(old if by_itself else admin, _person_id(old), old.pk)
        # WHEN
        _join(code)
        # THEN
        assert _told(NotificationKind.DEVICE_PAIRED) == ["Admin phone"]
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Member phone"]

    @pytest.mark.parametrize("by_itself", [False, True], ids=["another-invites", "it-invites"])
    def test_tells_a_replaced_device_of_the_super_admin(self, by_itself: bool) -> None:
        """A replaced device of the super admin is told it was removed only; their other device of the new one."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _admin("Admin tablet")
        code = _invite(old if by_itself else admin, _person_id(old), old.pk)
        # WHEN
        _join(code)
        # THEN
        assert _told(NotificationKind.DEVICE_PAIRED) == ["Admin phone"]
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Admin tablet"]

    def test_replacing_the_only_device_of_the_super_admin_tells_it(self) -> None:
        """Nobody else is left to tell: the replaced device still is."""
        # GIVEN
        _nest()
        admin = _admin()
        code = _invite(admin, _person_id(admin), admin.pk)
        # WHEN
        _join(code)
        # THEN
        assert _told(NotificationKind.DEVICE_PAIRED) == []
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Admin phone"]

    def test_the_message_to_the_replaced_device_leaves(self) -> None:
        """The service sends it, and keeps it through its purge, although the device is out of the nest."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _member()
        _join(_invite(admin, _person_id(old), old.pk))
        sender = FakePushSender()
        # WHEN
        NotificationService(sender).run_once()
        # THEN
        endpoint = PushSubscription.objects.get(phone=old).endpoint
        sent = [message for target, message in sender.sent if target.endpoint == endpoint]
        assert len(sent) == 1
        assert "Il ne reçoit plus les alertes du babyphone" in sent[0].payload

    def test_tells_once_an_inviter_of_the_super_admin(self) -> None:
        """A super admin who invites under their name is told once."""
        # GIVEN
        _nest()
        admin = _admin()
        code = _invite(admin, _person_id(admin))
        # WHEN
        _join(code)
        # THEN
        assert _told(NotificationKind.DEVICE_PAIRED) == ["Admin phone"]


@pytest.mark.django_db(transaction=True)
class TestConcurrentJoin:
    def test_an_invitation_lets_one_device_in(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Two devices send the same invitation at the same moment: one gets in."""
        # GIVEN
        _nest()
        code = _invite(_admin())
        # WHEN
        outcomes = _together([lambda: _join(code), lambda: _join(code)], monkeypatch)
        # THEN
        assert outcomes == ["in", RefusalCode.PAIRING_REFUSED]
        assert Phone.objects.count() == 2

    def test_the_last_place_goes_to_one_of_two_invitations(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Two devices with their own invitation compete for the sixth place: one gets in."""
        # GIVEN
        _nest()
        admin = _admin()
        first = _invite(admin)
        second = _invite(_fill(4)[0])
        # WHEN
        outcomes = _together([lambda: _join(first), lambda: _join(second)], monkeypatch)
        # THEN
        assert outcomes == ["in", RefusalCode.NEST_FULL]
        assert Phone.objects.count() == 6


@pytest.mark.django_db(transaction=True)
class TestSlowHashing:
    @pytest.mark.parametrize("way_in", ["create", "join", "recover"])
    def test_runs_outside_the_write_transaction(
        self, way_in: str, label_code: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No slow hash is computed while the database is locked for writing."""
        # GIVEN
        code = ""
        if way_in != "create":
            _nest()
            code = _invite(_admin())
        in_transaction: list[bool] = []

        def watch(module: object, name: str) -> None:
            real = getattr(module, name)

            def watched(*args: str) -> object:
                in_transaction.append(connection.in_atomic_block)
                return real(*args)

            monkeypatch.setattr(module, name, watched)

        watch(pairing, "make_password")
        watch(pairing, "check_password")
        watch(label, "check_password")
        # WHEN
        if way_in == "create":
            _create(label_code)
        elif way_in == "join":
            _join(code)
        else:
            recover_admin(label_code, SECURITY_CODE, "Recovered")
        # THEN
        assert in_transaction == [False] * (1 if way_in == "join" else 2)


@pytest.mark.django_db
class TestRecoverAdmin:
    def _recover(self, label: str, security_code: str = SECURITY_CODE) -> tuple[Phone, str]:
        return recover_admin(label, security_code, "Recovered", now=NOW)

    def test_a_security_code_changed_meanwhile_is_refused(
        self, label_code: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The code checked must still be the one of the nest when the device is written."""
        # GIVEN
        _nest()
        _admin()

        def change(typed: str, hashed: str) -> bool:
            Nest.objects.update(security_code_hash="other")
            return True

        monkeypatch.setattr(pairing, "check_password", change)
        # WHEN
        refusal = _refusal(lambda: self._recover(label_code))
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED
        assert Phone.objects.count() == 1

    def test_replaces_the_only_device(self, label_code: str) -> None:
        """A single device of the super admin is replaced, with its alerts."""
        # GIVEN
        _nest()
        old = _admin()
        # WHEN
        phone, key = self._recover(label_code)
        # THEN
        assert phone.person == old.person
        assert phone.key_hash == hash_token(key)
        assert phone.receives_alerts is True
        assert list(Phone.objects.all()) == [phone]

    def test_adds_to_several_devices(self, label_code: str) -> None:
        """With several devices, the new one is added, without alerts."""
        # GIVEN
        _nest()
        _admin()
        _admin("Admin tablet")
        # WHEN
        phone, _ = self._recover(label_code)
        # THEN
        assert Phone.objects.count() == 3
        assert phone.receives_alerts is False

    def test_in_a_full_nest_replaces_their_longest_unseen_device(self, label_code: str) -> None:
        """A full nest takes back the place of the device of the super admin unused for the longest time."""
        # GIVEN
        _nest()
        _admin()
        unseen = _admin("Admin tablet")
        member = _fill(4)[0]
        Phone.objects.filter(pk=unseen.pk).update(last_seen_at=NOW - timedelta(days=30))
        Phone.objects.filter(pk=member.pk).update(last_seen_at=NOW - timedelta(days=60))
        # WHEN
        self._recover(label_code)
        # THEN
        assert Phone.all_objects.get(pk=unseen.pk).revoked_at == NOW
        assert Phone.objects.count() == 6

    def test_tells_every_other_device_the_replaced_one_included(self, label_code: str) -> None:
        """The devices left in the nest are told, and the replaced one too: it must not lose its alerts silently."""
        # GIVEN
        _nest()
        _admin()
        _member()
        # WHEN
        self._recover(label_code)
        # THEN
        assert _told(NotificationKind.ADMIN_RECOVERED) == ["Admin phone", "Member phone"]

    def test_the_messages_to_the_replaced_device_leave(self, label_code: str) -> None:
        """It is told that it was removed, and why: the service sends both, although it is out of the nest."""
        # GIVEN
        _nest()
        old = _admin()
        self._recover(label_code)
        sender = FakePushSender()
        # WHEN
        NotificationService(sender).run_once()
        # THEN
        endpoint = PushSubscription.objects.get(phone=old).endpoint
        assert [target.endpoint for target, _ in sender.sent] == [endpoint, endpoint]
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Admin phone"]
        assert _told(NotificationKind.ADMIN_RECOVERED) == ["Admin phone"]

    @pytest.mark.parametrize("wrong", ["label", "security"])
    def test_a_wrong_code_is_refused_alike(self, label_code: str, wrong: str) -> None:
        """Nothing says which code is wrong."""
        # GIVEN
        _nest()
        _admin()
        label = "AAAAAAAAAA" if wrong == "label" else label_code
        security_code = "x" * 8 if wrong == "security" else SECURITY_CODE
        # WHEN
        refusal = _refusal(lambda: self._recover(label, security_code))
        # THEN
        assert (refusal.code, refusal.detail) == (RefusalCode.PAIRING_REFUSED, pairing.REFUSED_DETAIL)
        assert Phone.objects.count() == 1

    def test_without_a_nest_is_refused(self, label_code: str) -> None:
        """Without a nest there is nothing to recover."""
        # WHEN
        refusal = _refusal(lambda: self._recover(label_code))
        # THEN
        assert refusal.code == RefusalCode.PAIRING_REFUSED


@pytest.mark.django_db
class TestReplacedDeviceLive:
    """A replaced device keeps image and sound until go2rtc restarts; ``django_db`` commits nothing by itself."""

    @pytest.fixture
    def cuts(self, monkeypatch: pytest.MonkeyPatch) -> list[list[int]]:
        """The devices whose live was cut, one entry per call."""
        cuts: list[list[int]] = []
        monkeypatch.setattr(install_runtime().live_sessions, "cut", lambda ids: cuts.append(list(ids)))
        return cuts

    def test_a_replacement_at_a_join_cuts_its_live_once_committed(
        self, cuts: list[list[int]], django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks
    ) -> None:
        """The device replaced by an invitation has its live cut, only after the commit."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _member()
        code = _invite(admin, person_id=_person_id(old), replaces_id=old.pk)
        # WHEN
        with django_capture_on_commit_callbacks(execute=True):
            _join(code)
            assert cuts == []
        # THEN
        assert cuts == [[old.pk]]

    def test_the_return_of_the_super_admin_cuts_the_live_of_the_replaced_device(
        self,
        cuts: list[list[int]],
        label_code: str,
        django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
    ) -> None:
        """A stolen phone replaced by the return of the super admin has its live cut."""
        # GIVEN
        _nest()
        stolen = _admin()
        # WHEN
        with django_capture_on_commit_callbacks(execute=True):
            recover_admin(label_code, SECURITY_CODE, "New device", now=NOW)
        # THEN
        assert cuts == [[stolen.pk]]

    def test_a_cut_that_fails_does_not_lose_the_new_device(
        self,
        label_code: str,
        monkeypatch: pytest.MonkeyPatch,
        django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
    ) -> None:
        """The pairing is committed: its key must reach the new device, whatever the cut does."""

        # GIVEN
        def fail(ids: object) -> None:
            raise OSError("no runtime")

        monkeypatch.setattr(install_runtime().live_sessions, "cut", fail)
        _nest()
        _admin()
        # WHEN
        with django_capture_on_commit_callbacks(execute=True):
            _, key = recover_admin(label_code, SECURITY_CODE, "New device", now=NOW)
        # THEN
        assert key

    @pytest.mark.parametrize("revoked", [False, True], ids=["refused", "rolled-back-after-the-removal"])
    def test_a_join_that_fails_cuts_nothing(
        self,
        cuts: list[list[int]],
        revoked: bool,
        monkeypatch: pytest.MonkeyPatch,
        django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
    ) -> None:
        """Nothing is cut by a join that is refused, or undone after the old device was removed."""
        # GIVEN
        _nest()
        admin = _admin()
        old = _member()
        code = _invite(admin, person_id=_person_id(old), replaces_id=old.pk)

        def fail(*args: object, **kwargs: object) -> None:
            raise OperationalError("database is locked")

        if revoked:
            monkeypatch.setattr(pairing, "enqueue", fail)
        # WHEN
        with django_capture_on_commit_callbacks(execute=True):
            if revoked:
                with pytest.raises(OperationalError):
                    _join(code)
            else:
                _refusal(lambda: _join(code, security_code="wrong-code"))
        # THEN
        assert cuts == []
        assert Phone.objects.filter(pk=old.pk).exists()


@pytest.mark.django_db
class TestRevokePhone:
    def test_removes_the_device_and_what_it_opened(self) -> None:
        """Key, alerts and invitations go, the last notification is queued for it alone."""
        # GIVEN
        admin = _admin()
        phone = _member(key="test-key")
        _invite(phone)
        _invite(admin, _person_id(phone), phone.pk)
        # WHEN
        revoke_phone(phone, NOW, notify=NotificationKind.DEVICE_REMOVED)
        # THEN
        row = Phone.all_objects.get(pk=phone.pk)
        assert (row.revoked_at, row.key_hash, row.receives_alerts) == (NOW, None, False)
        assert not Invitation.objects.exists()
        assert _told(NotificationKind.DEVICE_REMOVED) == ["Member phone"]

    def test_the_person_leaves_with_their_last_device_and_the_row_stays(self) -> None:
        """The person is deleted; the removed device keeps its row and its last delivery."""
        # GIVEN
        phone = _member()
        # WHEN
        revoke_phone(phone, NOW, notify=NotificationKind.DEVICE_REMOVED)
        # THEN
        assert not Person.objects.exists()
        assert Phone.all_objects.get(pk=phone.pk).person is None
        assert Delivery.objects.count() == 1

    def test_a_person_with_another_device_stays(self) -> None:
        """A person keeps their place while one device is left."""
        # GIVEN
        phone = _member()
        make_phone("Tablet", person=phone.person)
        # WHEN
        revoke_phone(phone, NOW, notify=None)
        # THEN
        assert Person.objects.count() == 1
        assert not Notification.objects.exists()

    def test_the_super_admin_never_leaves(self) -> None:
        """The super admin stays even without a device."""
        # GIVEN
        phone = _admin()
        # WHEN
        revoke_phone(phone, NOW, notify=None)
        # THEN
        assert Person.objects.get().is_admin
