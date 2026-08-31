"""Novel Acquisition Core."""

from .discovery import DiscoveryResult, DiscoveryService
from .models import Book, Chapter, SourceRef
from .service import AcquisitionService

__all__ = ["AcquisitionService", "DiscoveryResult", "DiscoveryService", "Book", "Chapter", "SourceRef"]
__version__ = "0.3.0"
