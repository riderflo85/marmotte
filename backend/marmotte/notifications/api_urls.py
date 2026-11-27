"""Routes of the notifications module, mounted under /api/notifications by marmotte/api.py."""

from ninja import Router

from marmotte.notifications.views import subscription_router
from marmotte.notifications.views import test_notification_router
from marmotte.notifications.views import vapid_key_router

router = Router()
router.add_router("", vapid_key_router)
router.add_router("", subscription_router)
router.add_router("", test_notification_router)
