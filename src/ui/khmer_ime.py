"""
Bilingual (Khmer NiDA & English) Input Handler for Windows Tkinter/CustomTkinter.
Supports simultaneous typing in English and Khmer (NiDA Keyboard Layout),
ensuring Khmer characters never turn into '?' while all English characters,
numbers, spaces, backspace, delete, and copy/paste work 100% smoothly.
"""
import sys
import ctypes
from ctypes import wintypes
import tkinter as tk
import customtkinter as ctk

# Windows Messages
WM_CHAR = 0x0102
WM_IME_CHAR = 0x0286
WM_UNICHAR = 0x0109
GWLP_WNDPROC = -4

# WINFUNCTYPE only exists on Windows; the Win32 hook below is skipped elsewhere.
if sys.platform == "win32":
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
else:
    WNDPROC = None

_hooked_roots = {}

def _translate_vk_to_unicode(keycode: int) -> str:
    """Translates a virtual key code into Unicode character using active Windows keyboard layout."""
    if sys.platform != "win32" or not keycode:
        return ""
    try:
        user32 = ctypes.windll.user32
        keystate = (ctypes.c_byte * 256)()
        user32.GetKeyboardState(keystate)
        sc = user32.MapVirtualKeyW(keycode, 0)
        buf = ctypes.create_unicode_buffer(10)
        res = user32.ToUnicode(keycode, sc, keystate, buf, 10, 0)
        if res > 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return ""

def _insert_text(w, text: str):
    """Inserts text at cursor position in Text or Entry widgets."""
    try:
        if isinstance(w, tk.Text):
            w.insert("insert", text)
            w.see("insert")
        elif isinstance(w, tk.Entry):
            w.insert("insert", text)
        elif hasattr(w, "insert"):
            w.insert("insert", text)
    except Exception:
        pass

def on_bilingual_keypress(event):
    """
    Unified KeyPress handler for both Khmer (NIDA) and English.
    - Navigation and editing keys (BackSpace, Delete, Enter, Tab, Arrows) pass through.
    - Ctrl shortcuts (Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+Z) pass through.
    - If event.char is '?' (Khmer NiDA keystroke converted to ANSI by Tkinter):
      Translates keycode via Windows ToUnicode and inserts genuine Khmer character.
    - If event.char is a normal printable English/ASCII character:
      Inserts it directly.
    """
    # 1. Allow navigation, cursor movement, and editing keys to behave natively
    nav_keys = (
        "BackSpace", "Delete", "Return", "Tab", 
        "Left", "Right", "Up", "Down", 
        "Home", "End", "Prior", "Next", "Escape"
    )
    if event.keysym in nav_keys:
        return None

    # 2. Allow Control shortcuts (Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+Z, Ctrl+X) to pass through
    state = getattr(event, "state", 0)
    if state & 4:  # Control key held
        return None

    # 3. Intercept Khmer NiDA typing (where Tkinter received '?')
    if event.char == "?":
        translated = _translate_vk_to_unicode(event.keycode)
        if translated:
            _insert_text(event.widget, translated)
            return "break"

    # 4. Handle English letters, numbers, spaces, and printable symbols
    if event.char and event.char.isprintable():
        _insert_text(event.widget, event.char)
        return "break"

    return None

def enable_khmer_typing_on_root(root_window):
    """
    Hooks both Tkinter class-level bindings and Win32 toplevel window messages
    so all Entry and Textbox widgets natively accept Khmer (NIDA) and English typing.
    """
    if sys.platform != "win32":
        return

    try:
        # 1. Global Tkinter Class-level Bindings for all Text and Entry widgets
        root_window.bind_class("Text", "<KeyPress>", on_bilingual_keypress)
        root_window.bind_class("Entry", "<KeyPress>", on_bilingual_keypress)
    except Exception:
        pass

    try:
        # 2. Win32 Root Window Procedure Hook (for WM_CHAR and WM_IME_CHAR)
        user32 = ctypes.windll.user32
        SetWindowLongPtr = user32.SetWindowLongPtrW
        SetWindowLongPtr.argtypes = [wintypes.HWND, ctypes.c_int, WNDPROC]
        SetWindowLongPtr.restype = ctypes.c_void_p
        CallWindowProc = user32.CallWindowProcW
        CallWindowProc.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        CallWindowProc.restype = ctypes.c_longlong

        root_window.update_idletasks()
        hwnd = root_window.winfo_id()
        if not hwnd or hwnd in _hooked_roots:
            return

        def _root_wndproc(h, msg, wparam, lparam):
            if msg in (WM_CHAR, WM_IME_CHAR, WM_UNICHAR):
                if wparam > 127:
                    try:
                        focused = root_window.focus_get()
                        if focused:
                            _insert_text(focused, chr(wparam))
                            return 0
                    except Exception:
                        pass

            old_proc = _hooked_roots.get(hwnd, {}).get("old_proc")
            if old_proc:
                return CallWindowProc(old_proc, h, msg, wparam, lparam)
            return user32.DefWindowProcW(h, msg, wparam, lparam)

        cb = WNDPROC(_root_wndproc)
        old_proc = SetWindowLongPtr(hwnd, GWLP_WNDPROC, cb)
        _hooked_roots[hwnd] = {
            "proc": cb,
            "old_proc": old_proc,
            "window": root_window
        }
    except Exception:
        pass

def enable_khmer_typing(widget):
    """Binds directly to specific widget and ensures root hook is active."""
    if sys.platform != "win32":
        # Tk on macOS/Linux already receives Khmer input natively; the custom
        # handler would also swallow Cmd+C/V/A shortcuts there.
        return
    try:
        target = widget
        if hasattr(widget, "_textbox"):
            target = widget._textbox
        elif hasattr(widget, "_entry"):
            target = widget._entry

        target.bind("<KeyPress>", on_bilingual_keypress)
        toplevel = widget.winfo_toplevel()
        if toplevel:
            enable_khmer_typing_on_root(toplevel)
    except Exception:
        pass

def attach_khmer_typing_recursive(root_widget):
    """Enables bilingual typing across root and all descendant widgets."""
    try:
        toplevel = root_widget.winfo_toplevel()
        if toplevel:
            enable_khmer_typing_on_root(toplevel)
    except Exception:
        pass
