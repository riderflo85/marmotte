import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from marmotte.common.enums import Service

BEFORE = [
    ("phones", "0001_initial"),
    ("notifications", "0003_alter_notification_kind"),
    ("modes", "0002_create_mode_state"),
]
"""The database of lot 7, before the devices had to be paired."""


@pytest.mark.django_db(transaction=True)
class TestForgetUnpairedPhones:
    def test_old_phones_are_deleted_and_the_service_ends(self) -> None:
        """The update forgets the devices paired with nothing, and nothing stays launched without recipients."""
        # GIVEN
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([BEFORE[0]])
            apps = MigrationExecutor(connection).loader.project_state(BEFORE).apps
            phone = apps.get_model("phones", "Phone").objects.create(name="iPhone")
            subscription = apps.get_model("notifications", "PushSubscription").objects.create(
                phone=phone, endpoint="https://web.push.apple.com/old", p256dh="key", auth="auth"
            )
            now = timezone.now()
            notification = apps.get_model("notifications", "Notification").objects.create(
                kind="test",
                title="t",
                body="b",
                navigate_path="/",
                urgency="normal",
                ttl_s=60,
                event_at=now,
                deadline_at=now,
            )
            apps.get_model("notifications", "Delivery").objects.create(
                notification=notification, subscription=subscription, next_attempt_at=now
            )
            apps.get_model("modes", "ModeState").objects.update_or_create(
                pk=1, defaults={"service": Service.SIESTE.value, "countdown_ends_at_s": 30.0}
            )
            # WHEN
            MigrationExecutor(connection).migrate(leaves)
            # THEN
            apps = MigrationExecutor(connection).loader.project_state(leaves).apps
            for app_label, model in [
                ("phones", "Phone"),
                ("notifications", "PushSubscription"),
                ("notifications", "Delivery"),
            ]:
                assert apps.get_model(app_label, model)._default_manager.count() == 0
            state = apps.get_model("modes", "ModeState").objects.get(pk=1)
            assert state.service == Service.NONE.value
            assert state.countdown_ends_at_s is None
        finally:
            MigrationExecutor(connection).migrate(leaves)
