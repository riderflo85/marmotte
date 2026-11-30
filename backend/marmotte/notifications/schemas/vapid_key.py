from ninja import Schema


class VapidKeyOut(Schema):
    public_key: str
    """VAPID public key: uncompressed P-256 point, base64url without ``=``, as ``applicationServerKey`` expects."""
