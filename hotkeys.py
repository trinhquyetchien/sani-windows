"""Windows global-hotkey parsing helpers."""


MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008


def parse_hotkey(shortcut: str) -> tuple[int, int]:
    """Convert a shortcut such as Ctrl+Shift+Space into modifiers and a VK code."""
    parts = [part.strip().upper() for part in shortcut.split("+") if part.strip()]
    if len(parts) < 2:
        raise ValueError("A global shortcut needs a modifier and a key.")

    modifier_values = {
        "CTRL": MOD_CONTROL,
        "CONTROL": MOD_CONTROL,
        "ALT": MOD_ALT,
        "SHIFT": MOD_SHIFT,
        "WIN": MOD_WIN,
        "WINDOWS": MOD_WIN,
    }
    modifiers = 0
    for modifier in parts[:-1]:
        if modifier not in modifier_values or modifiers & modifier_values[modifier]:
            raise ValueError(f"Unknown or repeated hotkey modifier: {modifier}")
        modifiers |= modifier_values[modifier]

    key = parts[-1]
    key_values = {
        "SPACE": 0x20,
        "ENTER": 0x0D,
        "TAB": 0x09,
        "ESC": 0x1B,
        "ESCAPE": 0x1B,
        "DELETE": 0x2E,
        "INSERT": 0x2D,
        "HOME": 0x24,
        "END": 0x23,
        "PAGEUP": 0x21,
        "PAGEDOWN": 0x22,
        "UP": 0x26,
        "DOWN": 0x28,
        "LEFT": 0x25,
        "RIGHT": 0x27,
    }
    if key in key_values:
        virtual_key = key_values[key]
    elif len(key) == 1 and key.isalnum():
        virtual_key = ord(key)
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        virtual_key = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"Unsupported hotkey key: {key}")
    return modifiers, virtual_key
