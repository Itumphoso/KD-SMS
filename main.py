"""KD SMS desktop application entry point."""

from __future__ import annotations

import argparse
import logging
import queue
import tkinter as tk

from database import Database
from modem_handler import AsyncLoopThread, ModemAccessDenied, ModemHandler
from ui import SMSApp

LOGGER = logging.getLogger("kd_sms")


def show_notification(phone_number: str, body: str) -> None:
    """Display a native Windows toast when winotify is installed and available."""
    try:
        from winotify import Notification

        Notification(app_id="KD SMS", title=f"SMS from {phone_number}", msg=body[:240]).show()
    except Exception:
        LOGGER.debug("Native notification is unavailable", exc_info=True)


def main() -> None:
    """Start the UI in preview mode, or connect to a packaged Windows modem."""
    parser = argparse.ArgumentParser(description="KD SMS desktop client")
    parser.add_argument("--diagnostic", action="store_true", help="also scan serial COM ports when WinRT access is blocked")
    parser.add_argument("--preview", action="store_true", help="start the UI without initializing the Windows SMS API")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    database = Database()
    modem = ModemHandler()
    async_loop = AsyncLoopThread()
    app = SMSApp(database, modem, async_loop, lambda _phone, _body: None, show_notification)

    if args.preview:
        app.set_modem_status("Preview mode · modem not connected")
    else:
        future = async_loop.submit(modem.initialize())

        def check_initialization() -> None:
            if not future.done():
                app.after(150, check_initialization)
                return
            try:
                info = future.result()
                device = info.get("device_information")
                app.set_modem_status("Modem Ready", ready=True, account=info.get("account_phone_number", ""))
                if device:
                    LOGGER.info("Connected cellular class: %s", info.get("cellular_class"))
            except ModemAccessDenied as exc:
                app.set_modem_status("Access Denied - Needs MSIX")
                LOGGER.warning("%s", exc)
                if args.diagnostic:
                    scan = async_loop.submit(modem.diagnose_serial_ports())
                    def report_scan() -> None:
                        if scan.done():
                            try:
                                LOGGER.info("Serial diagnostics: %s", scan.result())
                            except Exception:
                                LOGGER.exception("Serial diagnostic failed")
                        else:
                            app.after(250, report_scan)
                    app.after(250, report_scan)
            except Exception as exc:
                app.set_modem_status("Modem unavailable · preview available")
                LOGGER.warning("Could not initialize modem: %s", exc)
                if args.diagnostic:
                    scan = async_loop.submit(modem.diagnose_serial_ports())
                    def report_scan() -> None:
                        if scan.done():
                            try:
                                LOGGER.info("Serial diagnostics: %s", scan.result())
                            except Exception:
                                LOGGER.exception("Serial diagnostic failed")
                        else:
                            app.after(250, report_scan)
                    app.after(250, report_scan)

        app.after(150, check_initialization)
    app.mainloop()


if __name__ == "__main__":
    main()
