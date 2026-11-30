from uuid import UUID

from ninja import Schema


class TestNotificationOut(Schema):
    # Not a test class: pytest collects this module (test_*.py) and every importer of this name, and would warn.
    __test__ = False

    notification_id: UUID
    """Identifier of the queued notification."""
    recipients: int
    """Number of phones the notification is queued for; 0 means that no phone will receive it."""
