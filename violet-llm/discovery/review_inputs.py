"""Review inputs are kept in the private snapshot, outside the source tree."""
import os
from pathlib import Path
from snapshot import DEFAULT

REVIEW = Path(os.environ.get('VIOLET_REVIEW_DIR', DEFAULT/'review'))
