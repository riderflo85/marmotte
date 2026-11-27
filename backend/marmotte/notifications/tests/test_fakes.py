import threading
from uuid import uuid4

from django.conf import settings
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import sent_result
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.texts import notification_content

IPHONE = PushTarget("https://web.push.apple.com/iphone", "client-key", "auth-secret")
"""A subscription of an iPhone."""
PIXEL = PushTarget("https://fcm.googleapis.com/fcm/send/pixel", "client-key", "auth-secret")
"""A subscription of an Android phone."""
MESSAGE = build_message(uuid4(), notification_content(NotificationKind.TEST, timezone.now()), settings.APP_URL)
"""Any message."""


class TestFakePushSender:
    def test_answers_in_order_then_201(self) -> None:
        """The dictated answers come back in order for their endpoint only, then every send succeeds."""
        # GIVEN
        sender = FakePushSender()
        sender.respond(IPHONE.endpoint, status_result(503, retry_after_s=30), status_result(410))
        # WHEN
        outcomes = [sender.send(IPHONE, MESSAGE), sender.send(PIXEL, MESSAGE), sender.send(IPHONE, MESSAGE)]
        outcomes.append(sender.send(IPHONE, MESSAGE))
        # THEN
        assert outcomes == [status_result(503, retry_after_s=30), sent_result(), status_result(410), sent_result()]
        assert outcomes[0].outcome == SendOutcome.RETRY
        assert sender.sent == [(IPHONE, MESSAGE), (PIXEL, MESSAGE), (IPHONE, MESSAGE), (IPHONE, MESSAGE)]

    def test_block_holds_the_send_until_released(self) -> None:
        """A blocked endpoint waits for its event, while the other endpoints go through."""
        # GIVEN
        sender = FakePushSender()
        release = sender.block(IPHONE.endpoint)
        blocked = threading.Thread(target=sender.send, args=(IPHONE, MESSAGE))
        blocked.start()
        # WHEN
        other = sender.send(PIXEL, MESSAGE)
        # THEN
        assert other == sent_result()
        assert blocked.is_alive()
        release.set()
        blocked.join(timeout=5)
        assert not blocked.is_alive()
