from ninja import Field
from ninja import Schema


class SubscriptionKeysIn(Schema):
    p256dh: str = Field(max_length=128)
    """Public key of the browser, in base64url."""
    auth: str = Field(max_length=64)
    """Authentication secret of the browser, in base64url."""


class SubscriptionIn(Schema):
    """What ``PushSubscription.toJSON()`` gives in the browser, plus the name of the phone."""

    name: str = Field(min_length=1, max_length=40)
    """Short name of the phone shown to the parents."""
    endpoint: str = Field(max_length=2048)
    """Address of the push service for this phone."""
    keys: SubscriptionKeysIn


class SubscriptionOut(Schema):
    phone_id: int
    """Identifier of the phone that subscribed."""
    receives_alerts: bool
    """Whether the phone is a recipient of the alerts (a phone that subscribes again keeps its choice)."""
