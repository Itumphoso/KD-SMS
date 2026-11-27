"""Minimal CustomTkinter interface for KD SMS."""

from __future__ import annotations

import math
import queue
import tkinter as tk
from datetime import datetime
from typing import Any, Callable

import customtkinter as ctk


class SMSApp(ctk.CTk):
    """Desktop conversation UI; modem operations are supplied as callbacks."""

    def __init__(
        self,
        database: Any,
        modem: Any,
        async_loop: Any,
        on_new_message: Callable[[str, str], None],
        notification: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__()
        self.database = database
        self.modem = modem
        self.async_loop = async_loop
        self.on_new_message = on_new_message
        self.notification = notification
        self.active_phone: str | None = None
        self._future_queue: queue.Queue[tuple[str, Any, Any]] = queue.Queue()
        self.title("KD SMS")
        self.geometry("1050x720")
        self.minsize(800, 560)
        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")
        self.configure(fg_color=("#f4f6fa", "#101318"))
        self._build_layout()
        self.refresh_conversations()
        self.after(150, self._poll_background)
        self.after(250, self._poll_incoming)
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(self, height=62, corner_radius=0)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(header, text="KD SMS", font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=(20, 18), pady=14)
        self.status_label = ctk.CTkLabel(header, text="● Modem initializing…", text_color="#c58b1b")
        self.status_label.grid(row=0, column=1, padx=4)
        self.account_label = ctk.CTkLabel(header, text="", text_color="gray")
        self.account_label.grid(row=0, column=2, sticky="w", padx=12)
        self.sync_button = ctk.CTkButton(header, text="Sync SIM", width=100, command=self.sync_sim)
        self.sync_button.grid(row=0, column=3, padx=18, pady=12)

        sidebar = ctk.CTkFrame(self, width=260, corner_radius=0)
        sidebar.grid(row=1, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(3, weight=1)
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_conversations())
        ctk.CTkEntry(sidebar, textvariable=self.search_var, placeholder_text="Search conversations…").grid(row=0, column=0, padx=14, pady=(16, 10), sticky="ew")
        ctk.CTkButton(sidebar, text="＋  New Message", command=self.new_message).grid(row=1, column=0, padx=14, pady=(0, 12), sticky="ew")
        ctk.CTkLabel(sidebar, text="MESSAGES", anchor="w", text_color="gray", font=ctk.CTkFont(size=11, weight="bold")).grid(row=2, column=0, padx=16, pady=(4, 6), sticky="ew")
        self.conversation_list = ctk.CTkScrollableFrame(sidebar, fg_color="transparent")
        self.conversation_list.grid(row=3, column=0, padx=8, pady=(0, 8), sticky="nsew")

        chat = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        chat.grid(row=1, column=1, sticky="nsew", padx=0, pady=0)
        chat.grid_rowconfigure(1, weight=1)
        chat.grid_columnconfigure(0, weight=1)
        self.chat_heading = ctk.CTkLabel(chat, text="Select a conversation", anchor="w", font=ctk.CTkFont(size=17, weight="bold"))
        self.chat_heading.grid(row=0, column=0, sticky="ew", padx=24, pady=18)
        self.message_list = ctk.CTkScrollableFrame(chat, fg_color="transparent")
        self.message_list.grid(row=1, column=0, sticky="nsew", padx=14)
        compose = ctk.CTkFrame(chat, fg_color="transparent")
        compose.grid(row=2, column=0, sticky="ew", padx=18, pady=(8, 16))
        compose.grid_columnconfigure(0, weight=1)
        self.text_box = ctk.CTkTextbox(compose, height=76, wrap="word")
        self.text_box.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.text_box.bind("<KeyRelease>", self._update_counter)
        self.text_box.bind("<Return>", self._handle_return)
        self.counter_label = ctk.CTkLabel(compose, text="0 / 160 · 1 SMS", text_color="gray")
        self.counter_label.grid(row=1, column=0, sticky="w", pady=(5, 0))
        self.send_button = ctk.CTkButton(compose, text="Send", width=92, command=self.send_message)
        self.send_button.grid(row=0, column=1, rowspan=2, sticky="e")

    def set_modem_status(self, text: str, ready: bool = False, account: str = "") -> None:
        """Update the modem status indicator and optional SIM account number."""
        self.status_label.configure(text=f"● {text}", text_color="#25845b" if ready else "#c58b1b")
        self.account_label.configure(text=account)

    def refresh_conversations(self) -> None:
        """Reload the sidebar from the local database."""
        for child in self.conversation_list.winfo_children():
            child.destroy()
        for conversation in self.database.list_conversations(self.search_var.get()):
            phone = conversation["phone_number"]
            body = (conversation.get("last_body") or "")[:38]
            stamp = self._short_time(conversation.get("last_timestamp") or "")
            button = ctk.CTkButton(
                self.conversation_list,
                text=f"{phone}\n{body}\n{stamp}",
                anchor="w",
                height=72,
                fg_color="transparent",
                text_color=("#20242b", "#e8ebf0"),
                hover_color=("#e7ebf2", "#202630"),
                command=lambda number=phone: self.open_conversation(number),
            )
            button.pack(fill="x", padx=2, pady=3)

    def open_conversation(self, phone_number: str) -> None:
        """Display one conversation in the chat pane."""
        self.active_phone = phone_number
        self.chat_heading.configure(text=phone_number)
        self._render_messages()

    def _render_messages(self) -> None:
        for child in self.message_list.winfo_children():
            child.destroy()
        if not self.active_phone:
            return
        messages = self.database.get_messages(self.active_phone)
        for message in messages:
            outgoing = message["direction"] == "out"
            row = ctk.CTkFrame(self.message_list, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=5)
            bubble = ctk.CTkFrame(row, corner_radius=14, fg_color="#2778d4" if outgoing else ("#e5e9ef", "#252b35"))
            bubble.pack(side="right" if outgoing else "left", padx=5)
            ctk.CTkLabel(bubble, text=message["body"], wraplength=480, justify="left", text_color="white" if outgoing else ("#20242b", "#e8ebf0")).pack(padx=13, pady=(9, 3))
            ctk.CTkLabel(bubble, text=self._short_time(message["timestamp"]), font=ctk.CTkFont(size=10), text_color="#dcecff" if outgoing else "gray").pack(anchor="e", padx=10, pady=(0, 6))
        self.message_list.after(50, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        """Scroll chat history to its newest message."""
        try:
            self.message_list._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    @staticmethod
    def _short_time(value: str) -> str:
        """Format an ISO timestamp for the compact conversation UI."""
        if not value:
            return ""
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return stamp.astimezone().strftime("%H:%M")
        except (ValueError, TypeError):
            return value[:16]

    def _update_counter(self, _event: Any = None) -> None:
        """Show a basic GSM-length SMS count for the current text."""
        length = len(self.text_box.get("1.0", "end-1c"))
        segments = max(1, math.ceil(length / 160))
        remainder = length if length <= 160 else length % 153 or 153
        self.counter_label.configure(text=f"{remainder} / {160 if segments == 1 else 153} · {segments} SMS")

    def _handle_return(self, event: Any) -> str | None:
        """Enter sends; Shift+Enter keeps the normal newline behavior."""
        if event.state & 0x0001:
            return None
        self.send_message()
        return "break"

    def new_message(self) -> None:
        """Prompt for a recipient and open an empty conversation."""
        phone = ctk.CTkInputDialog(text="Enter the recipient phone number:", title="New message").get_input()
        if phone and phone.strip():
            self.active_phone = phone.strip()
            self.chat_heading.configure(text=self.active_phone)
            self._render_messages()
            self.text_box.focus_set()

    def sync_sim(self) -> None:
        """Fetch stored SIM messages without blocking Tk's event loop."""
        self.sync_button.configure(state="disabled", text="Syncing…")
        future = self.async_loop.submit(self.modem.fetch_all_messages())
        self._future_queue.put(("sync", future, None))

    def send_message(self) -> None:
        """Send the composed text asynchronously and persist it on success."""
        phone = self.active_phone
        if not phone:
            self.set_modem_status("Choose a conversation first")
            return
        text = self.text_box.get("1.0", "end-1c").strip()
        if not text:
            return
        self.send_button.configure(state="disabled", text="Sending…")
        future = self.async_loop.submit(self.modem.send_sms(phone, text))
        self._future_queue.put(("send", future, (phone, text)))

    def _poll_background(self) -> None:
        """Apply completed modem operations on the Tk thread."""
        while True:
            try:
                operation, future, context = self._future_queue.get_nowait()
            except queue.Empty:
                break
            if not future.done():
                self._future_queue.put((operation, future, context))
                break
            try:
                result = future.result()
                if operation == "sync":
                    for item in result:
                        self.database.add_message(item["phone_number"], item["body"], item["timestamp"], "in", "received")
                    self.set_modem_status(f"Synced {len(result)} messages", ready=self.modem.device is not None)
                    self.refresh_conversations()
                    self._render_messages()
                elif operation == "send":
                    phone, text = context
                    self.database.add_message(phone, text, direction="out", status="sent")
                    if self.active_phone == phone:
                        self.text_box.delete("1.0", "end")
                        self._update_counter()
                        self._render_messages()
                    self.refresh_conversations()
                    self.set_modem_status("Modem Ready", ready=True)
            except Exception as exc:
                self.set_modem_status(str(exc)[:65])
            finally:
                if operation == "sync":
                    self.sync_button.configure(state="normal", text="Sync SIM")
                if operation == "send":
                    self.send_button.configure(state="normal", text="Send")
        self.after(150, self._poll_background)

    def _poll_incoming(self) -> None:
        """Drain incoming message events and update local state and notifications."""
        while True:
            try:
                item = self.modem.incoming.get_nowait()
            except queue.Empty:
                break
            inserted = self.database.add_message(
                item["phone_number"], item["body"], item["timestamp"], "in", "received"
            )
            if inserted is None:
                continue
            self.refresh_conversations()
            if self.active_phone == item["phone_number"]:
                self._render_messages()
            if self.notification:
                self.notification(item["phone_number"], item["body"])
            self.on_new_message(item["phone_number"], item["body"])
        self.after(250, self._poll_incoming)

    def _close(self) -> None:
        """Release modem, asyncio, and database resources before closing."""
        self.modem.close()
        self.async_loop.stop()
        self.database.close()
        self.destroy()
