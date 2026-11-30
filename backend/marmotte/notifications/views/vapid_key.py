from django.conf import settings
from django.http import HttpRequest
from ninja import Router

from marmotte.notifications.schemas import VapidKeyOut
from marmotte.notifications.utils.vapid import load_or_create_vapid_key

router = Router(tags=["notifications"])


@router.get("/vapid-key", response=VapidKeyOut)
def get_vapid_key(request: HttpRequest) -> VapidKeyOut:
    """Give the public VAPID key a phone needs to subscribe; the key is created on first use.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    return VapidKeyOut(public_key=load_or_create_vapid_key(settings.DATA_DIR).public_key)
