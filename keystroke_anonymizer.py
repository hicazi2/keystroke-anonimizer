"""
Keystroke Anonymizer — protects journalists from behavioral biometrics fingerprinting.

Intercepts real keystrokes, absorbs them, and replays them with randomized timing
using a three-state rhythm model (burst / cruise / slow) so the resulting timing
pattern cannot be linked back to the author's natural keystroke dynamics.

Platform support:
  macOS   — requires Accessibility + Input Monitoring permissions
  Windows — no admin rights needed (uses SendInput via pynput)
  Linux   — X11 via python-xlib; Wayland partial (XWayland fallback)
"""

import sys
import time
import random
import threading
import queue
import string
from typing import Optional

import tkinter as tk
from tkinter import ttk

try:
    from pynput import keyboard as kb_module
    from pynput.keyboard import Key, KeyCode, Controller
except ImportError:
    print("pynput not found. Install with: pip install pynput")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

HOTKEY = {kb_module.Key.ctrl, kb_module.Key.shift, kb_module.KeyCode.from_char(' ')}

PUNCTUATION_PAUSE = {'.', '!', '?', ',', ';', ':'}
SPACE_SCATTER_RANGE = (0.04, 0.14)   # seconds of extra scatter after space
THINKING_PAUSE_CHARS = {'.', '!', '?'}

# State transition matrix  [from_state][to_state] = probability
# States: 0=burst, 1=cruise, 2=slow
TRANSITIONS = [
    [0.60, 0.30, 0.10],   # from burst
    [0.20, 0.55, 0.25],   # from cruise
    [0.10, 0.40, 0.50],   # from slow
]

# Base inter-key delay ranges per state (seconds)
STATE_DELAYS = {
    0: (0.04, 0.10),   # burst
    1: (0.10, 0.22),   # cruise
    2: (0.22, 0.55),   # slow
}

STATE_NAMES = {0: "burst", 1: "cruise", 2: "slow"}

# How many keystrokes to stay in each state before possibly transitioning
STATE_DWELL = {0: (3, 8), 1: (5, 15), 2: (2, 6)}

# ---------------------------------------------------------------------------
# Rhythm engine
# ---------------------------------------------------------------------------

class RhythmEngine:
    """Generates humanised inter-key delays using a probabilistic state machine."""

    def __init__(self):
        self.state = 1          # start in cruise
        self.dwell_left = self._new_dwell(1)

    def _new_dwell(self, state: int) -> int:
        lo, hi = STATE_DWELL[state]
        return random.randint(lo, hi)

    def _transition(self):
        row = TRANSITIONS[self.state]
        r = random.random()
        cumulative = 0.0
        for next_state, prob in enumerate(row):
            cumulative += prob
            if r < cumulative:
                self.state = next_state
                self.dwell_left = self._new_dwell(next_state)
                return

    def next_delay(self, char: Optional[str] = None) -> float:
        """Return the next inter-key delay in seconds for the given character."""
        self.dwell_left -= 1
        if self.dwell_left <= 0:
            self._transition()

        lo, hi = STATE_DELAYS[self.state]
        delay = random.uniform(lo, hi)

        # Jitter: occasional micro-pause
        if random.random() < 0.05:
            delay += random.uniform(0.08, 0.25)

        if char is not None:
            # Extra pause after sentence-ending punctuation
            if char in THINKING_PAUSE_CHARS:
                delay += random.uniform(0.15, 0.60)
            elif char in PUNCTUATION_PAUSE:
                delay += random.uniform(0.05, 0.18)
            # Space scatter
            elif char == ' ':
                delay += random.uniform(*SPACE_SCATTER_RANGE)

        return delay

    @property
    def state_name(self) -> str:
        return STATE_NAMES[self.state]


# ---------------------------------------------------------------------------
# Keystroke interceptor + replayer
# ---------------------------------------------------------------------------

class KeystrokeAnonymizer:
    """
    Captures keystrokes, queues them, and replays them with anonymised timing.
    Active only while self.active is True.
    """

    def __init__(self, on_state_change=None):
        self.active = False
        self._queue: queue.Queue = queue.Queue()
        self._controller = Controller()
        self._rhythm = RhythmEngine()
        self._on_state_change = on_state_change

        self._replay_thread = threading.Thread(target=self._replay_loop, daemon=True)
        self._replay_thread.start()

        self._listener: Optional[kb_module.Listener] = None
        self._hotkey_state: set = set()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start_listener(self):
        """Start the global keyboard listener (non-blocking)."""
        self._listener = kb_module.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
            suppress=False,   # switched to True when active
        )
        self._listener.start()

    def stop_listener(self):
        if self._listener:
            self._listener.stop()
            self._listener = None

    def toggle(self):
        self.active = not self.active
        # Restart listener with correct suppress flag
        self.stop_listener()
        self._listener = kb_module.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
            suppress=self.active,
        )
        self._listener.start()
        if self._on_state_change:
            self._on_state_change(self.active)

    # ------------------------------------------------------------------
    # Listener callbacks
    # ------------------------------------------------------------------

    def _is_hotkey(self) -> bool:
        needed = {kb_module.Key.ctrl, kb_module.Key.shift}
        for k in self._hotkey_state:
            if isinstance(k, KeyCode) and k.char == ' ':
                return needed.issubset(self._hotkey_state)
        return False

    def _on_press(self, key):
        self._hotkey_state.add(key)
        if self._is_hotkey():
            self.toggle()
            return

        if not self.active:
            return  # pass through

        # Enqueue the keystroke; listener has suppress=True so it won't reach the OS
        self._queue.put(('press', key))

    def _on_release(self, key):
        self._hotkey_state.discard(key)
        if not self.active:
            return
        self._queue.put(('release', key))

    # ------------------------------------------------------------------
    # Replay loop
    # ------------------------------------------------------------------

    def _replay_loop(self):
        pending_releases: dict = {}

        while True:
            try:
                event_type, key = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if event_type == 'press':
                char = key.char if isinstance(key, KeyCode) else None
                delay = self._rhythm.next_delay(char)
                time.sleep(delay)
                self._controller.press(key)
                pending_releases[key] = time.time()

            elif event_type == 'release':
                # Ensure a minimum hold time so the key-up isn't instant
                pressed_at = pending_releases.pop(key, None)
                if pressed_at is not None:
                    held = time.time() - pressed_at
                    min_hold = random.uniform(0.04, 0.09)
                    if held < min_hold:
                        time.sleep(min_hold - held)
                self._controller.release(key)


# ---------------------------------------------------------------------------
# Overlay UI
# ---------------------------------------------------------------------------

class OverlayWindow:
    """Floating, semi-transparent status overlay."""

    ACTIVE_COLOR   = "#00FF88"
    INACTIVE_COLOR = "#FF4444"
    BG_COLOR       = "#1a1a2e"
    TEXT_COLOR     = "#e0e0e0"

    def __init__(self, anonymizer: KeystrokeAnonymizer):
        self.anonymizer = anonymizer
        self.root = tk.Tk()
        self._build_ui()
        self._setup_window()
        self._poll_state()

    # ------------------------------------------------------------------

    def _build_ui(self):
        root = self.root
        root.title("Keystroke Anonymizer")
        root.configure(bg=self.BG_COLOR)
        root.resizable(False, False)

        pad = dict(padx=8, pady=4)

        # Title bar drag
        self._drag_x = 0
        self._drag_y = 0

        title_frame = tk.Frame(root, bg="#0f0f1e", cursor="fleur")
        title_frame.pack(fill=tk.X)
        title_frame.bind("<ButtonPress-1>",   self._drag_start)
        title_frame.bind("<B1-Motion>",       self._drag_motion)

        tk.Label(
            title_frame, text="Keystroke Anonymizer",
            bg="#0f0f1e", fg=self.TEXT_COLOR, font=("Helvetica", 10, "bold")
        ).pack(side=tk.LEFT, **pad)

        tk.Button(
            title_frame, text="✕", command=self._quit,
            bg="#0f0f1e", fg="#888", relief=tk.FLAT, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=4)

        # Status indicator
        status_frame = tk.Frame(root, bg=self.BG_COLOR)
        status_frame.pack(fill=tk.X, padx=10, pady=6)

        self._dot = tk.Label(status_frame, text="●", font=("Helvetica", 14),
                             bg=self.BG_COLOR, fg=self.INACTIVE_COLOR)
        self._dot.pack(side=tk.LEFT)

        self._status_label = tk.Label(
            status_frame, text="INACTIVE", font=("Helvetica", 10, "bold"),
            bg=self.BG_COLOR, fg=self.TEXT_COLOR
        )
        self._status_label.pack(side=tk.LEFT, padx=6)

        # Rhythm state
        rhythm_frame = tk.Frame(root, bg=self.BG_COLOR)
        rhythm_frame.pack(fill=tk.X, padx=10)
        tk.Label(rhythm_frame, text="Rhythm:", bg=self.BG_COLOR,
                 fg="#888", font=("Helvetica", 9)).pack(side=tk.LEFT)
        self._rhythm_label = tk.Label(
            rhythm_frame, text="—", bg=self.BG_COLOR,
            fg="#aaa", font=("Helvetica", 9, "italic")
        )
        self._rhythm_label.pack(side=tk.LEFT, padx=4)

        # Hotkey hint
        tk.Label(
            root, text="Ctrl+Shift+Space to toggle",
            bg=self.BG_COLOR, fg="#555", font=("Helvetica", 8)
        ).pack(pady=(2, 6))

        # Opacity slider
        slider_frame = tk.Frame(root, bg=self.BG_COLOR)
        slider_frame.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Label(slider_frame, text="Opacity:", bg=self.BG_COLOR,
                 fg="#888", font=("Helvetica", 9)).pack(side=tk.LEFT)

        self._opacity_var = tk.DoubleVar(value=0.88)
        slider = ttk.Scale(
            slider_frame, from_=0.2, to=1.0, variable=self._opacity_var,
            orient=tk.HORIZONTAL, length=120, command=self._on_opacity_change
        )
        slider.pack(side=tk.LEFT, padx=6)

        self._opacity_pct = tk.Label(
            slider_frame, text="88%", bg=self.BG_COLOR,
            fg="#aaa", font=("Helvetica", 8), width=4
        )
        self._opacity_pct.pack(side=tk.LEFT)

    def _setup_window(self):
        root = self.root
        root.overrideredirect(True)   # frameless
        root.attributes("-topmost", True)

        # Initial position: top-right area
        sw = root.winfo_screenwidth()
        root.geometry(f"+{sw - 280}+40")

        # Transparency
        self._apply_alpha(0.88)

    def _apply_alpha(self, value: float):
        """Apply window transparency — handles the Windows overrideredirect quirk."""
        try:
            self.root.attributes("-alpha", value)
        except tk.TclError:
            pass

        if sys.platform == "win32":
            # On Windows, overrideredirect removes WS_EX_LAYERED; re-add via delayed call
            self.root.after(50, lambda: self._win32_reapply_alpha(value))

    def _win32_reapply_alpha(self, value: float):
        try:
            self.root.attributes("-alpha", value)
        except tk.TclError:
            pass

    def _on_opacity_change(self, val):
        v = float(val)
        self._apply_alpha(v)
        self._opacity_pct.config(text=f"{int(v * 100)}%")

    # ------------------------------------------------------------------
    # Drag support

    def _drag_start(self, event):
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _drag_motion(self, event):
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    # ------------------------------------------------------------------
    # State polling

    def _poll_state(self):
        active = self.anonymizer.active
        if active:
            self._dot.config(fg=self.ACTIVE_COLOR)
            self._status_label.config(text="ACTIVE", fg=self.ACTIVE_COLOR)
            self._rhythm_label.config(text=self.anonymizer._rhythm.state_name)
        else:
            self._dot.config(fg=self.INACTIVE_COLOR)
            self._status_label.config(text="INACTIVE", fg=self.INACTIVE_COLOR)
            self._rhythm_label.config(text="—")

        self.root.after(300, self._poll_state)

    # ------------------------------------------------------------------

    def _quit(self):
        self.anonymizer.stop_listener()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    anonymizer = KeystrokeAnonymizer()
    anonymizer.start_listener()

    overlay = OverlayWindow(anonymizer)
    overlay.run()


if __name__ == "__main__":
    main()
