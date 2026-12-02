from .camera import router as camera_router
from .events import router as events_router
from .mic_test import router as mic_test_router
from .state import router as state_router

__all__ = ["camera_router", "events_router", "mic_test_router", "state_router"]
