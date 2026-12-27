from datetime import datetime

from marmotte.network.schemas.network import JoinFailureOut
from marmotte.network.schemas.network import NearbyOut


class SetupWifiOut(NearbyOut):
    joining: str | None
    """Name of the network being tried."""
    last_failure: JoinFailureOut | None
    """The last failed choice."""
    app_url: str
    """Address of the app, to open once back on the network."""
    certificate_ends_at: datetime | None
    """End of the certificate that is served, for the clock of the phone to judge; ``None`` when not known."""
