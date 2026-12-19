#!/usr/bin/env python3
"""Windows tray application and global-hotkey launcher for Sani."""

import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from tkinter import ttk

if sys.platform != "win32":
    raise SystemExit("Sani for Windows can only run on Windows.")

from hotkeys import parse_hotkey
from furigana import format_furigana
from pinyin import pinyin_line
from translation import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_URL,
    LANGUAGES,
    list_ollama_models,
    preload_ollama_model,
    translate_all,
    unload_ollama_models,
)


APP_NAME = "Sani"
DEFAULT_HOTKEY = "Ctrl+Shift+Space"
CONFIG_PATH = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME / "config.json"
HOTKEY_ID = 1
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_NOREPEAT = 0x4000
WAIT_OBJECT_0 = 0
EVENT_MODIFY_STATE = 0x0002
MUTEX_NAME = "Local\\SaniWindowsSingleInstance"
SHOW_EVENT_NAME = "Local\\SaniWindowsShow"
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CreateEventW.argtypes = [
    wintypes.LPVOID,
    wintypes.BOOL,
    wintypes.BOOL,
    wintypes.LPCWSTR,
]
_kernel32.CreateEventW.restype = wintypes.HANDLE
_kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenEventW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetLastError.restype = wintypes.DWORD
_kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
_kernel32.ReleaseMutex.restype = wintypes.BOOL
_kernel32.SetEvent.argtypes = [wintypes.HANDLE]
_kernel32.SetEvent.restype = wintypes.BOOL
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_user32.RegisterHotKey.argtypes = [
    wintypes.HWND,
    ctypes.c_int,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL
_user32.GetMessageW.argtypes = [
    ctypes.POINTER(MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.GetMessageW.restype = wintypes.BOOL
_user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
_user32.PostThreadMessageW.restype = wintypes.BOOL


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


_user32.PeekMessageW.argtypes = [
    ctypes.POINTER(MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(config: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def acquire_single_instance():
    mutex = _kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if not mutex:
        raise OSError("Could not create the Sani application mutex.")
    if _kernel32.GetLastError() == 183:
        for _attempt in range(10):
            event = _kernel32.OpenEventW(EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
            if event:
                _kernel32.SetEvent(event)
                _kernel32.CloseHandle(event)
                break
            time.sleep(0.1)
        _kernel32.CloseHandle(mutex)
        return None, None

    show_event = _kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
    if not show_event:
        _kernel32.ReleaseMutex(mutex)
        _kernel32.CloseHandle(mutex)
        raise OSError("Could not create the Sani window event.")
    return mutex, show_event


class HotkeyListener:
    def __init__(self, shortcut: str, events: queue.Queue):
        self.shortcut = shortcut
        self.events = events
        self.thread = None
        self.thread_id = 0
        self.ready = threading.Event()

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(timeout=2)

    def _run(self):
        self.thread_id = _kernel32.GetCurrentThreadId()
        message = MSG()
        _user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        try:
            modifiers, virtual_key = parse_hotkey(self.shortcut)
        except ValueError as error:
            self.events.put(("hotkey_error", str(error)))
            self.ready.set()
            return

        if not _user32.RegisterHotKey(
            None,
            HOTKEY_ID,
            modifiers | WM_NOREPEAT,
            virtual_key,
        ):
            self.events.put(
                ("hotkey_error", f"Could not register {self.shortcut}; it may be in use.")
            )
            self.ready.set()
            return

        self.events.put(("hotkey_ready", self.shortcut))
        self.ready.set()
        while True:
            result = _user32.GetMessageW(ctypes.byref(message), None, 0, 0)
            if result <= 0:
                break
            if message.message == WM_HOTKEY:
                self.events.put(("toggle", None))
        _user32.UnregisterHotKey(None, HOTKEY_ID)

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            _user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(timeout=2)


class SaniWindowsApp:
    def __init__(self, root: tk.Tk, mutex, show_event, start_hidden=False):
        self.root = root
        self.mutex = mutex
        self.show_event = show_event
        self.events = queue.Queue()
        self.config = load_config()
        self.request_id = 0
        self.settings_window = None
        self.settings_busy = False
        self.closing = False
        self.ollama_unload_pending = False
        self.tray_icon = None
        self.hotkey = self.config.get("hotkey", DEFAULT_HOTKEY)
        self.translations = {}
        self._settings_callbacks = {}
        self._settings_widgets = {}
        self.hotkey_listener = HotkeyListener(self.hotkey, self.events)
        self._build_window()
        self._start_tray()
        self.hotkey_listener.start()
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)
        self.root.bind("<Escape>", lambda _event: self.hide_window())
        self.root.bind("<Control-q>", lambda _event: self.quit())
        self.root.after(100, self._poll_events)
        if start_hidden:
            self.root.withdraw()
        else:
            self.show_window()

    def _build_window(self):
        self.root.title("Sani")
        self.root.geometry("680x720")
        self.root.minsize(580, 600)
        self.root.configure(bg="#f5f6fa")

        style = ttk.Style(self.root)
        style.configure("TFrame", background="#f5f6fa")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("Title.TLabel", background="#f5f6fa", font=("Segoe UI", 18, "bold"))
        style.configure("Hint.TLabel", background="#f5f6fa", foreground="#5d6472")
        style.configure("Language.TLabel", background="#ffffff", font=("Segoe UI", 10, "bold"))
        style.configure("Result.TLabel", background="#ffffff", wraplength=500)
        style.configure("Reading.TLabel", background="#ffffff", foreground="#656b78")

        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        heading = ttk.Frame(outer)
        heading.pack(fill="x", pady=(0, 10))
        ttk.Label(heading, text="Sani", style="Title.TLabel").pack(side="left")
        ttk.Button(heading, text="Settings", command=self.open_settings).pack(side="right")

        ttk.Label(
            outer,
            text="Enter text to translate into Japanese, English, Chinese, Korean, and Vietnamese.",
            style="Hint.TLabel",
            wraplength=620,
        ).pack(anchor="w", pady=(0, 8))

        self.input = tk.Text(
            outer,
            height=5,
            wrap="word",
            font=("Segoe UI", 11),
            relief="solid",
            borderwidth=1,
            padx=8,
            pady=8,
        )
        self.input.pack(fill="x")
        self.input.bind("<Return>", self._on_enter)

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=8)
        self.translate_button = ttk.Button(
            actions,
            text="Translate",
            command=self.start_translation,
        )
        self.translate_button.pack(side="right")
        self.hotkey_label = ttk.Label(
            actions,
            text=f"{self.hotkey} toggles this window · Shift+Enter for a new line",
            style="Hint.TLabel",
        )
        self.hotkey_label.pack(side="left")

        self.results = {}
        self.readings = {}
        for code, name in LANGUAGES:
            card = ttk.Frame(outer, style="Card.TFrame", padding=(10, 7))
            card.pack(fill="x", pady=4)
            card.columnconfigure(0, weight=1)
            ttk.Label(card, text=name, style="Language.TLabel").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Button(
                card,
                text="Copy",
                command=lambda language=code: self.copy_result(language),
            ).grid(row=0, column=1, sticky="e")
            result = ttk.Label(card, text="—", style="Result.TLabel")
            result.grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 0))
            self.results[code] = result
            reading = ttk.Label(card, text="", style="Reading.TLabel", wraplength=500)
            reading.grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 0))
            self.readings[code] = reading

        self.status = tk.StringVar(value="Ready")
        ttk.Label(outer, textvariable=self.status, style="Hint.TLabel").pack(
            fill="x", pady=(9, 0), anchor="w"
        )
        self.input.focus_set()

    def _start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            self.status.set("Tray icon unavailable; keep this window open to use the hotkey.")
            return

        image = Image.new("RGBA", (64, 64), "#5546d7")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((5, 5, 59, 59), radius=13, fill="#5546d7")
        draw.text((17, 8), "S", fill="white", stroke_width=1)
        menu = pystray.Menu(
            pystray.MenuItem("Show Sani", self._tray_show, default=True),
            pystray.MenuItem("Settings", self._tray_settings),
            pystray.MenuItem("Quit", self._tray_quit),
        )
        self.tray_icon = pystray.Icon("Sani", image, "Sani", menu)
        self.tray_icon.run_detached()

    def _tray_show(self, _icon, _item):
        self.events.put(("tray_show", None))

    def _tray_settings(self, _icon, _item):
        self.events.put(("tray_settings", None))

    def _tray_quit(self, _icon, _item):
        self.events.put(("tray_quit", None))

    def _on_enter(self, event):
        if event.state & 0x0001:
            return None
        self.start_translation()
        return "break"

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.input.focus_set()

    def hide_window(self):
        if not self.settings_busy:
            self.root.withdraw()

    def toggle_window(self):
        if self.root.state() == "withdrawn":
            self.show_window()
        else:
            self.hide_window()

    def start_translation(self):
        text = self.input.get("1.0", "end-1c").strip()
        if not text:
            self.status.set("Enter text to translate.")
            return

        self.request_id += 1
        self.translations = {}
        request_id = self.request_id
        config = dict(self.config)
        provider = config.get("provider", "ollama")
        provider_name = "Ollama" if provider == "ollama" else "Google Translate"
        model = config.get("ollama_model", DEFAULT_OLLAMA_MODEL)
        self.status.set(
            f"Translating with Ollama ({model})…"
            if provider == "ollama"
            else "Translating with Google Translate…"
        )
        self.translate_button.configure(state="disabled")
        for label in self.results.values():
            label.configure(text="Translating…")
        for reading in self.readings.values():
            reading.configure(text="")

        def translate():
            try:
                results, errors = translate_all(
                    text,
                    provider,
                    ollama_url=config.get("ollama_url", DEFAULT_OLLAMA_URL),
                    ollama_model=model,
                    gemini_api_key=config.get("gemini_api_key", ""),
                    gemini_model=config.get("gemini_model", DEFAULT_GEMINI_MODEL),
                )
                readings = {}
                if "ja" in results:
                    readings["ja"] = format_furigana(results["ja"])
                if "zh-CN" in results:
                    readings["zh-CN"] = pinyin_line(results["zh-CN"])
                self.events.put(
                    ("translation", request_id, provider_name, results, errors, readings)
                )
            except RuntimeError as error:
                self.events.put(("translation_error", request_id, str(error)))

        threading.Thread(target=translate, daemon=True).start()

    def _poll_events(self):
        if self.closing:
            return
        if self.show_event and _kernel32.WaitForSingleObject(self.show_event, 0) == WAIT_OBJECT_0:
            self.show_window()
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "toggle":
                self.toggle_window()
            elif kind == "tray_show":
                self.show_window()
            elif kind == "tray_settings":
                self.show_window()
                self.open_settings()
            elif kind == "tray_quit":
                self.quit()
                return
            elif kind == "hotkey_error":
                self.status.set(event[1])
            elif kind == "hotkey_ready":
                self.status.set(f"Ready · {event[1]} toggles this window")
            elif kind == "translation":
                _, request_id, provider_name, results, errors, readings = event
                if request_id == self.request_id:
                    self._show_translations(provider_name, results, errors, readings)
            elif kind == "translation_error":
                _, request_id, error = event
                if request_id == self.request_id:
                    self.translate_button.configure(state="normal")
                    self.status.set(f"Translation failed: {error}")
            elif kind == "models":
                _, settings_window, models, error = event
                if settings_window is self.settings_window:
                    self._show_models(models, error)
            elif kind == "preload_finished":
                _, settings_window, config, hotkey, error = event
                if settings_window is self.settings_window:
                    self._finish_preload(config, hotkey, error)
            elif kind == "unload_finished":
                _, settings_window, error = event
                if settings_window is self.settings_window:
                    self._finish_unload(error)
        self.root.after(100, self._poll_events)

    def _show_translations(self, provider_name, results, errors, readings):
        self.translations = results
        for code, _name in LANGUAGES:
            value = results.get(code)
            if value:
                self.results[code].configure(text=value, foreground="#202431")
            else:
                self.results[code].configure(
                    text=errors.get(code, "No translation returned"),
                    foreground="#b42318",
                )
            reading = readings.get(code, "")
            if code == "ja" and reading and reading != value:
                self.readings[code].configure(text=f"Furigana: {reading}")
            elif code == "zh-CN" and reading:
                self.readings[code].configure(text=f"Pinyin: {reading}")
            else:
                self.readings[code].configure(text="")
        self.translate_button.configure(state="normal")
        self.status.set(f"Finished with {provider_name}.")

    def copy_result(self, code):
        text = self.translations.get(code)
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.status.set(f"Copied {dict(LANGUAGES)[code]} translation.")

    def open_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("Sani Settings")
        win.transient(self.root)
        win.resizable(False, False)
        self.settings_window = win
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)

        provider_var = tk.StringVar(
            value=(
                "Ollama"
                if self.config.get("provider", "ollama") == "ollama"
                else "Google Translate"
            )
        )
        ollama_url_var = tk.StringVar(value=self.config.get("ollama_url", DEFAULT_OLLAMA_URL))
        model_var = tk.StringVar(value=self.config.get("ollama_model", DEFAULT_OLLAMA_MODEL))
        gemini_key_var = tk.StringVar(value=self.config.get("gemini_api_key", ""))
        gemini_model_var = tk.StringVar(
            value=self.config.get("gemini_model", DEFAULT_GEMINI_MODEL)
        )
        hotkey_var = tk.StringVar(value=self.hotkey)

        def add_row(label, variable, row, *, show=None, widget_type=ttk.Entry):
            ttk.Label(body, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=5)
            widget = widget_type(body, textvariable=variable)
            if show:
                widget.configure(show=show)
            widget.grid(row=row, column=1, sticky="ew", pady=5)
            return widget

        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Provider").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=5)
        provider_box = ttk.Combobox(
            body,
            textvariable=provider_var,
            values=("Ollama", "Google Translate"),
            state="readonly",
            width=30,
        )
        provider_box.grid(row=0, column=1, sticky="ew", pady=5)
        url_entry = add_row("Ollama URL", ollama_url_var, 1)
        model_box = ttk.Combobox(body, textvariable=model_var, state="normal", width=28)
        ttk.Label(body, text="Ollama model").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=5)
        model_box.grid(row=2, column=1, sticky="ew", pady=5)
        scan_button = ttk.Button(
            body,
            text="Scan models",
            command=lambda: self._scan_models(win, ollama_url_var.get(), scan_button),
        )
        scan_button.grid(row=2, column=2, padx=(8, 0))
        key_entry = add_row("Gemini API key", gemini_key_var, 3, show="•")
        gemini_entry = add_row("Gemini model", gemini_model_var, 4)
        hotkey_entry = add_row("Global hotkey", hotkey_var, 5)

        status_var = tk.StringVar(value="Google Translate falls back to Gemini on HTTP 429.")
        ttk.Label(body, textvariable=status_var, wraplength=480).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(8, 5)
        )
        progress = ttk.Progressbar(body, mode="indeterminate")
        progress.grid(row=7, column=0, columnspan=3, sticky="ew", pady=5)
        progress.grid_remove()
        controls = [
            provider_box,
            url_entry,
            model_box,
            scan_button,
            key_entry,
            gemini_entry,
            hotkey_entry,
        ]
        buttons = ttk.Frame(body)
        buttons.grid(row=8, column=0, columnspan=3, sticky="e", pady=(8, 0))
        cancel = ttk.Button(buttons, text="Cancel")
        cancel.pack(side="right", padx=(8, 0))
        save = ttk.Button(buttons, text="Save")
        save.pack(side="right")
        controls.extend([cancel, save])

        def close_settings():
            if not self.settings_busy:
                self.settings_window = None
                win.destroy()

        cancel.configure(command=close_settings)
        win.protocol("WM_DELETE_WINDOW", close_settings)
        win.bind("<Escape>", lambda _event: close_settings())

        def set_waiting(message):
            self.settings_busy = True
            status_var.set(message)
            progress.grid()
            progress.start(10)
            for control in controls:
                control.configure(state="disabled")

        def restore_controls():
            self.settings_busy = False
            progress.stop()
            progress.grid_remove()
            provider_box.configure(state="readonly")
            for control in controls:
                if control is provider_box:
                    continue
                control.configure(state="normal")
            cancel.configure(state="normal")
            save.configure(state="normal")
            scan_button.configure(state="normal")
            model_box.configure(state="normal")
            hotkey_entry.configure(state="normal")
            key_entry.configure(state="normal")
            gemini_entry.configure(state="normal")
            url_entry.configure(state="normal")

        def persist(config, new_hotkey):
            try:
                save_config(config)
            except OSError as error:
                status_var.set(f"Could not save settings: {error}")
                return False
            self.config = config
            self.request_id += 1
            if new_hotkey != self.hotkey:
                self.hotkey_listener.stop()
                self.hotkey = new_hotkey
                self.hotkey_label.configure(
                    text=f"{self.hotkey} toggles this window · Shift+Enter for a new line"
                )
                self.hotkey_listener = HotkeyListener(self.hotkey, self.events)
                self.hotkey_listener.start()
            return True

        def finish_preload(config, new_hotkey, error):
            restore_controls()
            if error:
                status_var.set(f"Could not load Ollama model: {error}")
                return
            if persist(config, new_hotkey):
                self.settings_window = None
                win.destroy()

        def finish_unload(error):
            restore_controls()
            if error:
                self.ollama_unload_pending = True
                status_var.set(f"Settings saved, but could not unload Ollama models: {error}")
            else:
                self.ollama_unload_pending = False
                self.settings_window = None
                win.destroy()

        self._settings_callbacks = {
            "finish_preload": finish_preload,
            "finish_unload": finish_unload,
        }
        self._settings_widgets = {
            "window": win,
            "model_box": model_box,
            "scan_button": scan_button,
            "status_var": status_var,
        }

        def on_save():
            try:
                parse_hotkey(hotkey_var.get())
            except ValueError as error:
                status_var.set(str(error))
                return
            config = dict(self.config)
            old_provider = config.get("provider", "ollama")
            old_url = config.get("ollama_url", DEFAULT_OLLAMA_URL)
            new_provider = "ollama" if provider_var.get() == "Ollama" else "google"
            new_hotkey = hotkey_var.get().strip()
            config.update(
                {
                    "provider": new_provider,
                    "ollama_url": ollama_url_var.get().strip().rstrip("/")
                    or DEFAULT_OLLAMA_URL,
                    "ollama_model": model_var.get().strip() or DEFAULT_OLLAMA_MODEL,
                    "gemini_api_key": gemini_key_var.get().strip(),
                    "gemini_model": gemini_model_var.get().strip() or DEFAULT_GEMINI_MODEL,
                    "hotkey": new_hotkey,
                }
            )

            if new_provider == "ollama":
                set_waiting(f"Loading {config['ollama_model']} from Ollama…")

                def preload():
                    try:
                        preload_ollama_model(
                            config["ollama_url"],
                            config["ollama_model"],
                        )
                        error = None
                    except RuntimeError as err:
                        error = str(err)
                    self.events.put(
                        ("preload_finished", win, config, new_hotkey, error)
                    )

                threading.Thread(target=preload, daemon=True).start()
                return

            if not persist(config, new_hotkey):
                return
            if old_provider != "ollama" and not self.ollama_unload_pending:
                self.settings_window = None
                win.destroy()
                return

            set_waiting("Unloading Ollama models to free memory…")

            def unload():
                try:
                    unload_ollama_models(old_url)
                    error = None
                except RuntimeError as err:
                    error = str(err)
                self.events.put(("unload_finished", win, error))

            threading.Thread(target=unload, daemon=True).start()

        save.configure(command=on_save)
        self._scan_models(win, ollama_url_var.get(), scan_button)
        return win

    def _scan_models(self, win, url, button):
        button.configure(state="disabled")

        def scan():
            try:
                models = list_ollama_models(url.strip().rstrip("/") or DEFAULT_OLLAMA_URL)
                error = None
            except RuntimeError as err:
                models = []
                error = str(err)
            self.events.put(("models", win, models, error))

        threading.Thread(target=scan, daemon=True).start()

    def _show_models(self, models, error):
        widgets = self._settings_widgets
        win = widgets.get("window")
        if not win or not win.winfo_exists():
            return
        widgets["model_box"].configure(values=tuple(models))
        widgets["scan_button"].configure(state="normal")
        if error:
            widgets["status_var"].set(f"Ollama scan failed: {error}")
        elif not models:
            widgets["status_var"].set("No installed local Ollama models found.")
        else:
            widgets["status_var"].set(f"Found {len(models)} local model(s).")

    def _finish_preload(self, config, new_hotkey, error):
        self._settings_callbacks["finish_preload"](config, new_hotkey, error)

    def _finish_unload(self, error):
        self._settings_callbacks["finish_unload"](error)

    def quit(self):
        if self.closing:
            return
        self.closing = True
        self.hotkey_listener.stop()
        if self.tray_icon:
            self.tray_icon.stop()
        if self.show_event:
            _kernel32.CloseHandle(self.show_event)
        if self.mutex:
            _kernel32.ReleaseMutex(self.mutex)
            _kernel32.CloseHandle(self.mutex)
        self.root.destroy()


def main():
    mutex, show_event = acquire_single_instance()
    if mutex is None:
        return
    root = tk.Tk()
    app = SaniWindowsApp(
        root,
        mutex,
        show_event,
        start_hidden="--background" in sys.argv[1:],
    )
    root.mainloop()


if __name__ == "__main__":
    main()
