import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="spacast-test-")
os.environ["SPA_DATA"] = _tmp
os.environ["SPA_NO_BACKGROUND"] = "1"
os.environ["SPA_ADMIN_CMD"] = "/bin/false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
