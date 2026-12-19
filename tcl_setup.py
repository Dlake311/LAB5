"""Support Windows Python builds that ship Tcl/Tk scripts as ZIP files."""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

_temporary_runtime = None


def configure_tcl():
    global _temporary_runtime
    if os.name != "nt" or _temporary_runtime is not None:
        return
    if os.environ.get("TCL_LIBRARY") and os.environ.get("TK_LIBRARY"):
        return
    folder = Path(sys.base_prefix) / "tcl"
    tcl = sorted(folder.glob("libtcl*.zip"))
    tk = sorted(folder.glob("libtk*.zip"))
    if not tcl or not tk:
        return  # Standard installations locate Tcl/Tk automatically.
    _temporary_runtime = tempfile.TemporaryDirectory(prefix="lab_sql_tcl_")
    root = Path(_temporary_runtime.name)
    for archive in (tcl[-1], tk[-1]):
        with zipfile.ZipFile(archive) as source:
            source.extractall(root)
    os.environ.setdefault("TCL_LIBRARY", str(root / "tcl_library"))
    os.environ.setdefault("TK_LIBRARY", str(root / "tk_library"))
