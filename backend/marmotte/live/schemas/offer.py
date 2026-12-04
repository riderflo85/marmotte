from ninja import Field
from ninja import Schema


class LiveOfferIn(Schema):
    sdp: str = Field(min_length=1)
    """The WebRTC offer of the phone, as SDP text."""


class LiveOfferOut(Schema):
    sdp: str
    """The WebRTC answer of go2rtc, as SDP text."""
    video: bool
    """Whether the answer brings a video: ``false`` is sound only, the camera does not work or is not free yet."""
