# Keystroke Anonymizer

A cross-platform desktop tool that protects journalists and other high-risk users from **keystroke dynamics / behavioral biometrics fingerprinting**.

When active, it intercepts every keystroke before it reaches the operating system and replays it with randomized timing driven by a probabilistic three-state rhythm model (burst / cruise / slow). The resulting timing pattern cannot be linked back to your natural typing rhythm.

---

## How it works

1. A floating overlay sits in the corner of your screen.
2. Press **Ctrl + Shift + Space** to toggle anonymization on/off.
3. While active, keystrokes are absorbed by the tool and re-injected with humanized but randomized timing. No keystroke is dropped — only the timing changes.

### Three-state rhythm model

| State  | Typical delay | Description |
|--------|--------------|-------------|
| Burst  | 40 – 100 ms  | Fast sprint through familiar words |
| Cruise | 100 – 220 ms | Normal comfortable typing pace |
| Slow   | 220 – 550 ms | Hesitation, thinking, complex words |

Transitions between states follow a Markov chain, producing natural-looking variation. Additional pauses are added after sentence-ending punctuation (`.!?`) and random micro-pauses (~5% of keystrokes) simulate natural hesitation.

---

## Installation

### 1. Clone / download

```bash
git clone <your-repo-url>
cd keystroke-anonymizer
```

### 2. Create a virtual environment (recommended)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Run

```bash
python keystroke_anonymizer.py
```

---

## Platform-specific notes

### macOS

macOS requires two permissions before pynput can intercept global keystrokes:

1. **Accessibility** — `System Settings → Privacy & Security → Accessibility` — add your terminal app (or Python) to the allowed list.
2. **Input Monitoring** — `System Settings → Privacy & Security → Input Monitoring` — same process.

If either permission is missing the listener will start silently but capture nothing. After granting permissions, restart the tool.

> On newer macOS you may need to grant permission to the specific binary running Python (e.g. `/usr/local/bin/python3` or the venv's `python`). Adding the terminal emulator (iTerm2, Terminal.app) is usually sufficient.

### Windows 10 / 11

No administrator rights are required. pynput uses `SendInput` via `ctypes` which works at the user session level.

**Known quirk — transparency on frameless windows:** On Windows, calling `overrideredirect(True)` on a tkinter window strips the `WS_EX_LAYERED` extended window style, which breaks `-alpha`. The tool works around this by re-applying `-alpha` 50 ms after each change via a delayed Tkinter callback.

If the window appears opaque after launch, drag the opacity slider once to trigger the fix.

### Linux — X11

Install `python-xlib` for full support:

```bash
pip install python-xlib
```

pynput uses XRecord to intercept events globally on X11. Ensure your user is in the `input` group if you encounter permission errors:

```bash
sudo usermod -aG input $USER
# then log out and back in
```

### Linux — Wayland

Full global keystroke interception is **not possible** under Wayland's security model without a privileged helper. The tool falls back to XWayland if your compositor supports it (most do by default). Set `GDK_BACKEND=x11` before launching:

```bash
GDK_BACKEND=x11 python keystroke_anonymizer.py
```

For native Wayland support, a libinput-based daemon with `evdev` access would be required — outside the scope of this tool.

---

## UI controls

| Control | Function |
|---------|----------|
| **Ctrl+Shift+Space** | Toggle anonymization on / off |
| **Opacity slider** | Adjust overlay window transparency (20% – 100%) |
| **✕ button** | Quit the application |
| **Title bar drag** | Move the overlay anywhere on screen |

The status dot turns **green** when active and **red** when inactive. The current rhythm state (burst / cruise / slow) is shown below the status.

---

## Security model

- Keystrokes are held in an **in-process queue** and never written to disk.
- The tool re-injects keys using the OS input API — no network communication occurs.
- Source code is intentionally small (<300 lines) and auditable.

---

## Threat model

This tool defends against passive keystroke dynamics fingerprinting — e.g., browser-based JavaScript timing attacks or desktop monitoring software that records key event timestamps. It does **not** protect against:

- Screen recording or video surveillance
- Memory-scanning malware with kernel access
- Clipboard monitoring
- Network-level metadata analysis

---

## License

MIT — see source file header.
