from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.db import transaction
from django.utils import timezone

from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone


@pytest.mark.django_db
class TestModels:
    def test_only_one_nest(self) -> None:
        """The database refuses a second nest, whatever its key."""
        # GIVEN
        assert Nest.current() is None
        nest = Nest.objects.create(name="Test burrow", security_code_hash="hash")
        # WHEN / THEN
        for extra in ({}, {"id": 2}):
            with pytest.raises(IntegrityError), transaction.atomic():
                Nest.objects.create(name="Other burrow", security_code_hash="hash", **extra)
        assert Nest.current() == nest

    def test_a_nest_can_be_created_again_once_erased(self) -> None:
        """After the reset, a new nest takes the single place."""
        # GIVEN
        Nest.objects.create(name="Test burrow", security_code_hash="hash")
        Nest.objects.all().delete()
        # WHEN
        nest = Nest.objects.create(name="Test burrow", security_code_hash="hash")
        # THEN
        assert Nest.current() == nest

    def test_only_one_super_admin(self) -> None:
        """Several members, but the database refuses a second super admin."""
        # GIVEN
        make_person("Parent A", is_admin=True)
        make_person("Parent B")
        make_person("Parent C")
        # WHEN / THEN
        with pytest.raises(IntegrityError), transaction.atomic():
            make_person("Parent D", is_admin=True)

    @pytest.mark.parametrize(("has_person", "person_name"), [(False, ""), (True, "Parent B")])
    def test_invitation_needs_a_person_or_a_name_not_both(self, has_person: bool, person_name: str) -> None:
        """An invitation aims at a known person or names a new one: neither none nor both."""
        # GIVEN
        person = make_person() if has_person else None
        inviter = make_phone()
        # WHEN / THEN
        with pytest.raises(IntegrityError), transaction.atomic():
            Invitation.objects.create(
                code_hash="hash",
                expires_at=timezone.now() + timedelta(minutes=5),
                inviter=inviter,
                person=person,
                person_name=person_name,
            )

    def test_person_gives_only_its_active_devices(self) -> None:
        """The devices of a person are reached without the removed ones."""
        # GIVEN
        person = make_person()
        active = make_phone("iPhone", person=person)
        removed = make_phone("iPad", person=person)
        removed.revoked_at = timezone.now()
        removed.save(update_fields=["revoked_at"])
        # WHEN / THEN
        assert list(person.phones.all()) == [active]  # pyright: ignore[reportAttributeAccessIssue]
        assert str(Person.objects.get(pk=person.pk)) == "Parent A"
