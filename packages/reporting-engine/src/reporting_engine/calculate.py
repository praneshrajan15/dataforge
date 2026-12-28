"""Run under Ubuntu's UNO-enabled interpreter on prevalidated generated XLSX files."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    # PyUNO exposes the remote office API dynamically through its import hook.
    class PropertyValue:
        Name: str
        Value: object

    class ConnectionUnavailableError(Exception):
        pass

    uno: Any
else:
    import uno
    from com.sun.star.beans import PropertyValue
    from com.sun.star.connection import NoConnectException as ConnectionUnavailableError


def option(name: str, value: object) -> PropertyValue:
    item = PropertyValue()
    item.Name, item.Value = name, value
    return item


def recalculate(files: list[str]) -> None:
    """Calculate, save to XLSX, close and reopen with all external updates disabled."""
    with tempfile.TemporaryDirectory() as profile:
        pipe = "pipe,name=" + uuid4().hex
        process = subprocess.Popen(
            [
                "/usr/bin/soffice",
                "-env:UserInstallation=" + Path(profile).as_uri(),
                "--headless",
                "--norestore",
                "--nodefault",
                "--nolockcheck",
                "--accept=" + pipe + ";urp;StarOffice.ComponentContext",
            ]
        )
        try:
            ctx = uno.getComponentContext()
            resolver = ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.bridge.UnoUrlResolver", ctx
            )
            for _ in range(100):
                try:
                    remote = resolver.resolve("uno:" + pipe + ";urp;StarOffice.ComponentContext")
                    break
                except ConnectionUnavailableError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Calc unavailable")
            desktop = remote.ServiceManager.createInstanceWithContext(
                "com.sun.star.frame.Desktop", remote
            )
            flags = (
                option("Hidden", True),
                option("MacroExecutionMode", 0),
                option("UpdateDocMode", 0),
            )
            for path in files:
                url = Path(path).resolve().as_uri()
                doc = desktop.loadComponentFromURL(url, "_blank", 0, flags)
                doc.calculateAll()
                doc.store()
                doc.close(True)
                reopened = desktop.loadComponentFromURL(url, "_blank", 0, flags)
                if reopened.Sheets.getCount() != 2:
                    raise RuntimeError("unexpected sheet count")
                reopened.close(True)
            desktop.terminate()
            process.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    recalculate(sys.argv[1:])
