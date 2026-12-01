"""Test helpers that put the single mode state in a given situation and read what was queued."""

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.notifications.models import Notification


def set_mode_state(
    service: Service = Service.NONE,
    *,
    boot_id: str = "b",
    countdown_ends_at_s: float | None = None,
    countdown_s: int = 30,
    maintenance: bool = False,
    mic_failure_notified: bool = False,
) -> ModeState:
    """Write the single mode state, by default with the start of the boot ``b`` done and nothing in service."""
    state = ModeState.load()
    state.service = service.value
    state.boot_id = boot_id
    state.countdown_ends_at_s = countdown_ends_at_s
    state.countdown_s = countdown_s
    state.maintenance = maintenance
    state.mic_failure_notified = mic_failure_notified
    state.save()
    return state


def queued_kinds() -> list[NotificationKind]:
    """Return the kind of each queued notification, ordered by kind: the queue keeps no order between equal instants."""
    kinds = Notification.objects.order_by("kind").values_list("kind", flat=True)
    return [NotificationKind(kind) for kind in kinds]
