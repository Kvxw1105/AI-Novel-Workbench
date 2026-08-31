"""Novel Acquisition Core."""

from .discovery import DiscoveryResult, DiscoveryService
from .models import Book, Chapter, SourceRef
from .orchestration import BookNameAcquisitionResult, BookNameAcquisitionService
from .service import AcquisitionService

__all__ = [
    "AcquisitionService",
    "BookNameAcquisitionResult",
    "BookNameAcquisitionService",
    "DiscoveryResult",
    "DiscoveryService",
    "Book",
    "Chapter",
    "SourceRef",
]
__version__ = "1.0.0"
