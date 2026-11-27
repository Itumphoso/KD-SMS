"""Async backend for Windows SMS and a best-effort serial diagnostic fallback."""

from __future__ import annotations

import asyncio
import queue
import threading
from datetime import datetime, timezone
from typing import Any


class ModemAccessDenied(PermissionError):
    """Raised when Windows denies cellular messaging access to this package."""


class ModemHandler:
    """Wrap SmsDevice2 and expose incoming messages through a thread-safe queue."""

    def __init__(self) -> None:
        self.device: Any | None = None
        self.account_phone_number = ""
        self.cellular_class = "Unknown"
        self.device_information: Any | None = None
        self.incoming: queue.Queue[dict[str, str]] = queue.Queue()
        self.last_error = ""
        self._received_token: Any | None = None
        self._received_event: Any | None = None

    async def initialize(self) -> dict[str, Any]:
        """Open the default Windows SMS device and register its receive event."""
        try:
            from winrt.windows.devices.sms import SmsDevice2

            self.device = await SmsDevice2.get_default_async()
            if self.device is None:
                raise RuntimeError("Windows did not return a default SMS device")
            self.device_information = getattr(self.device, "device_information", None)
            self.account_phone_number = str(getattr(self.device, "account_phone_number", "") or "")
            self.cellular_class = str(getattr(self.device, "cellular_class", "Unknown"))
            self._received_event = self.device.sms_message_received
            self._received_token = self._received_event.add_handler(self._on_message_received)
            self.last_error = ""
            return {
                "device_information": self.device_information,
                "account_phone_number": self.account_phone_number,
                "cellular_class": self.cellular_class,
            }
        except Exception as exc:
            if self._is_access_denied(exc):
                self.last_error = "Access denied. Windows requires the cellularMessaging capability in a packaged app."
                raise ModemAccessDenied(self.last_error) from exc
            self.last_error = str(exc)
            raise

    @staticmethod
    def _is_access_denied(exc: BaseException) -> bool:
        """Recognize common HRESULT and WinRT access-denied error forms."""
        text = f"{type(exc).__name__} {exc}".lower()
        return "accessdenied" in text or "access denied" in text or "0x80070005" in text

    def _on_message_received(self, _sender: Any, event_args: Any) -> None:
        """Convert a WinRT receive event into a plain dict for the UI thread."""
        try:
            message = getattr(event_args, "message", event_args)
            phone = str(
                getattr(message, "from_", "")
                or getattr(message, "from", "")
                or getattr(message, "phone_number", "")
            )
            body = str(getattr(message, "body", "") or "")
            timestamp = getattr(message, "timestamp", None)
            timestamp_text = (
                timestamp.isoformat()
                if hasattr(timestamp, "isoformat")
                else datetime.now(timezone.utc).isoformat()
            )
            if phone and body:
                self.incoming.put(
                    {"phone_number": phone, "body": body, "timestamp": timestamp_text}
                )
        except Exception as exc:  # Event callbacks must not propagate into WinRT.
            self.last_error = f"Could not decode incoming SMS: {exc}"

    async def fetch_all_messages(self) -> list[dict[str, str]]:
        """Read existing messages from the modem/SIM message store."""
        if self.device is None:
            raise RuntimeError("Modem is not initialized")
        from winrt.windows.devices.sms import SmsMessageFilter

        try:
            messages = await self.device.message_store.get_messages_async(SmsMessageFilter.ALL)
        except Exception as exc:
            if self._is_access_denied(exc):
                raise ModemAccessDenied(
                    "Access denied while reading the SMS store; package with cellularMessaging."
                ) from exc
            raise
        result: list[dict[str, str]] = []
        for message in messages:
            phone = str(
                getattr(message, "from_", "")
                or getattr(message, "from", "")
                or getattr(message, "phone_number", "")
                or ""
            )
            body = str(getattr(message, "body", "") or "")
            timestamp = getattr(message, "timestamp", None)
            stamp = (
                timestamp.isoformat()
                if hasattr(timestamp, "isoformat")
                else datetime.now(timezone.utc).isoformat()
            )
            if phone and body:
                result.append({"phone_number": phone, "body": body, "timestamp": stamp})
        return result

    async def send_sms(self, recipient: str, text: str) -> Any:
        """Send one SMS to a recipient using the default Windows SMS device."""
        if self.device is None:
            raise RuntimeError("Modem is not initialized")
        if not recipient.strip() or not text.strip():
            raise ValueError("Recipient and message text are required")
        from winrt.windows.devices.sms import SmsTextMessage2

        message = SmsTextMessage2()
        message.phone_number = recipient.strip()
        message.body = text
        try:
            return await self.device.send_message_and_get_result_async(message)
        except Exception as exc:
            if self._is_access_denied(exc):
                raise ModemAccessDenied("Access denied while sending; package with cellularMessaging.") from exc
            raise

    async def diagnose_serial_ports(self, baudrate: int = 115200) -> list[dict[str, str]]:
        """Try a read-only AT+CMGL diagnostic on available serial ports."""
        return await asyncio.to_thread(self._scan_serial_ports, baudrate)

    @staticmethod
    def _scan_serial_ports(baudrate: int) -> list[dict[str, str]]:
        """Probe COM ports for SMS store access; diagnostic only, never sends SMS."""
        try:
            import serial
            from serial.tools import list_ports
        except ImportError as exc:
            return [{"port": "", "error": f"pyserial is unavailable: {exc}"}]

        findings: list[dict[str, str]] = []
        for port_info in list_ports.comports():
            try:
                with serial.Serial(
                    port_info.device,
                    baudrate=baudrate,
                    timeout=1.5,
                    write_timeout=1.5,
                ) as port:
                    port.reset_input_buffer()
                    port.write(b"AT+CMGF=1\r")
                    port.flush()
                    mode_response = port.read_until(b"OK").decode("ascii", errors="replace")
                    if "OK" not in mode_response:
                        continue
                    port.write(b'AT+CMGL="ALL"\r')
                    port.flush()
                    response = port.read_until(b"OK").decode("utf-8", errors="replace")
                    if "+CMGL:" in response:
                        findings.append({"port": port_info.device, "messages": response.strip()})
            except Exception as exc:
                # Most laptop modem COM ports are control/GNSS ports or busy.
                findings.append({"port": port_info.device, "error": str(exc)})
        return findings

    def close(self) -> None:
        """Unregister the event handler when supported by the WinRT projection."""
        if self._received_event is not None and self._received_token is not None:
            try:
                self._received_event.remove_handler(self._received_token)
            except Exception:
                pass
        self._received_event = None
        self._received_token = None
        self.device = None


class AsyncLoopThread:
    """Own an asyncio loop on a daemon thread for responsive desktop UIs."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="kd-sms-asyncio", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coroutine: Any) -> Any:
        """Schedule a coroutine and return its concurrent.futures.Future."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    def stop(self) -> None:
        """Stop the loop and wait briefly for its worker thread."""
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=3)
