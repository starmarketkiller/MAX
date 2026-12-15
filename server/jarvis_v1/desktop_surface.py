"""Jarvis desktop window for an already persisted conversation.

The window only renders present_conversation. It does not call a model,
does not ask a question, and does not record an Owner confirmation unless
the person actually uses the control. This process does not use that control.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import tkinter as tk

from jarvis_v1.conversational_delivery import present_conversation

_ROOT = None


def _hidden_root():
    """One Tcl interpreter per process. A second Tk() fails on this install."""
    global _ROOT
    if _ROOT is None:
        _ROOT = tk.Tk()
        _ROOT.withdraw()
    return _ROOT


def acknowledge_reading(service, message, task_ids, *, attested=False, actor="unspecified"):
    """Prepare a read confirmation. It is not approval of a mission.

    actor="owner" is reserved for the person using the control. A harness
    call does not write and does not set owner_acknowledged.
    """
    refused = {"owner_acknowledged": False, "written": False, "mission_approved": False,
               "reason": "NOT_OWNER_ACTION"}
    if not attested or actor != "owner":
        return refused
    user_id = str(message["user_id"])
    conversation_id = message["conversation_id"]
    stored = str(service.conversation_store.get(conversation_id).get("user_id") or "")
    if stored != user_id:
        return {**refused, "reason": "IDENTITY"}
    # COG-03: a confirmation needs persistent proof of an actual delivery IN THIS conversation (a RESULT_DELIVERED event). An empty list, an unknown
    # task, a task never delivered, or one delivered elsewhere confirms nothing and writes nothing.
    accepted, rejected = [], []
    unique = []
    for task_id in (task_ids if isinstance(task_ids, (list, tuple)) else []):
        if task_id not in unique:                 # no hashing: an unhashable id is simply not a delivered task
            unique.append(task_id)
    for task_id in unique:
        delivered = isinstance(task_id, str) and any(
            (event.get("payload") or {}).get("conversation_id") == conversation_id
            for event in service.ledger.read_for_task(task_id) if event.get("event_type") == "RESULT_DELIVERED")
        (accepted if delivered else rejected).append(task_id)
    if not accepted:
        return {**refused, "reason": "NO_DELIVERED_RESULT", "rejected": rejected}
    created = 0
    for task_id in accepted:
        _, new = service.ledger.append_once(
            "OWNER_READ_CONFIRMED", task_id,
            {"conversation_id": conversation_id, "user_id": user_id, "mission_approved": False},
            actor="desktop_surface", dedupe_key="owner-read:%s:%s:%s" % (conversation_id, user_id, task_id),
            legacy_match=lambda e: ((e.get("payload") or {}).get("conversation_id") == conversation_id
                                    and (e.get("payload") or {}).get("user_id") == user_id))
        created += 1 if new else 0
    return {"owner_acknowledged": True, "written": created > 0, "mission_approved": False,
            "reason": "OWNER_CONFIRMED" if created else "ALREADY_CONFIRMED", "confirmed": accepted, "rejected": rejected}


class DesktopSurface:
    def __init__(self, service, message):
        self.service = service
        self.message = message
        self.projection = present_conversation(service, message)
        self.clicked = False
        self.root = tk.Toplevel(_hidden_root())
        self.root.title("Jarvis")
        self.root.geometry("720x620+24+24")
        self.root.configure(bg="#1a3c34")
        self.root.attributes("-alpha", 1.0)
        self.frame = tk.Frame(self.root, bg="#1a3c34")
        self.frame.pack(fill="both", expand=True)
        self.labels = []
        self._build()
        self.root.update_idletasks()
        self.root.update()

    def _add(self, text, size=14):
        label = tk.Label(self.frame, text=text, fg="#f4f1ea", bg="#1a3c34",
                         font=("Segoe UI", size), anchor="w", justify="left")
        label.pack(fill="x", padx=28, pady=4)
        self.labels.append(label)
        return label

    def _build(self):
        self._add("Jarvis", 22)
        self._add(f"Conversazione {self.message['conversation_id']}", 12)
        self._add(f"Identità {self.message['user_id']}", 12)
        items = self.projection.get("items") or []
        if self.projection.get("reason") == "IDENTITY":
            self._add("IDENTITY", 16)
        elif not items:
            self._add("Nessun risultato verificato", 16)
        for item in items:
            self._add(item["task_id"], 12)
            self._add(item["summary"], 18)
        self._add("Conferma dell'Owner: non registrata", 12)
        button = tk.Button(self.frame, text="Ho letto", command=self._on_read)
        button.pack(anchor="w", padx=28, pady=16)
        self.button = button

    def texts(self) -> list[str]:
        self.root.update()
        return [str(label.cget("text")) for label in self.labels]

    def capture(self, path: Path) -> dict:
        import time
        from PIL import ImageGrab
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        image = None
        origin = (0, 0, 0, 0)
        for _ in range(8):
            self.root.update()
            origin_x = int(self.root.winfo_rootx())
            origin_y = int(self.root.winfo_rooty())
            width = int(self.root.winfo_width())
            height = int(self.root.winfo_height())
            origin = (origin_x, origin_y, width, height)
            image = ImageGrab.grab(
                bbox=(origin_x, origin_y, origin_x + width, origin_y + height), all_screens=True)
            pixels = list(image.getdata())
            own = sum(1 for red, green, blue in pixels
                      if green > red + 15 and green > blue + 5 and 40 < green < 120)
            if pixels and own / len(pixels) > 0.45:
                break
            time.sleep(0.15)
        else:
            raise RuntimeError("the window text was not in the capture")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
        self.root.attributes("-topmost", False)
        return {"hwnd": int(self.root.winfo_id()), "pid": os.getpid(),
                "bbox": list(origin), "png": str(path), "size": list(image.size),
                "clicked": self.clicked}

    def _on_read(self):
        self.clicked = True
        acknowledge_reading(
            self.service, self.message,
            [item["task_id"] for item in self.projection.get("items") or []
             if item.get("technical_receipt") == "RESULT_DELIVERED"],
            attested=True, actor="owner")

    def close(self):
        self.root.destroy()
