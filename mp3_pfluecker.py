"""MP3-Pflücker: Lieblingssongs von YouTube als MP3 speichern.

Eine bewusst einfache Oberfläche: Songname (oder YouTube-Link) eintippen,
Enter drücken, Song aus der Liste wählen, "Als MP3 speichern" klicken.

Die eigentliche Arbeit machen drei bewährte Werkzeuge, die die App beim
ersten Start selbst herunterlädt und aktuell hält:
  - yt-dlp   (lädt von YouTube)
  - ffmpeg   (wandelt in MP3 um)
  - deno     (wird von yt-dlp seit Ende 2025 für YouTube benötigt)
"""

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import tkinter as tk
from tkinter import ttk

APP_NAME = "MP3-Pflücker"
IS_WINDOWS = sys.platform == "win32"

# Hier landen die fertigen MP3s: Musik\MP3-Pflücker
MUSIC_DIR = Path.home() / "Music" / APP_NAME

# Hier liegen die Hilfsprogramme (nur Windows; sonst werden sie im PATH gesucht)
if IS_WINDOWS:
    TOOLS_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MP3-Pfluecker" / "bin"
else:
    TOOLS_DIR = Path.home() / ".local" / "share" / "mp3-pfluecker" / "bin"

EXE = ".exe" if IS_WINDOWS else ""
TOOL_DOWNLOADS = {
    # Dateiname -> (Download-URL, Pfad innerhalb des ZIPs oder None)
    "yt-dlp" + EXE: ("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", None),
    "ffmpeg" + EXE: (
        "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
        "bin/ffmpeg.exe",
    ),
    "ffprobe" + EXE: (
        "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
        "bin/ffprobe.exe",
    ),
    "deno" + EXE: (
        "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip",
        "deno.exe",
    ),
}
UPDATE_STAMP = TOOLS_DIR / "letztes_update.txt"
UPDATE_EVERY_SECONDS = 24 * 3600

FONT = ("Segoe UI", 15) if IS_WINDOWS else ("DejaVu Sans", 14)
FONT_BIG = (FONT[0], 20, "bold")
FONT_SMALL = (FONT[0], 12)

URL_RE = re.compile(r"^(https?://)?(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/", re.I)
PROGRESS_RE = re.compile(r"\[download\]\s+([\d.]+)%")


# --------------------------------------------------------------------------
# Hilfsprogramme finden, herunterladen, aktualisieren
# --------------------------------------------------------------------------

def tool_path(name: str) -> str:
    """Pfad zu einem Hilfsprogramm: erst unser Ordner, dann der PATH."""
    local = TOOLS_DIR / (name + EXE)
    if local.exists():
        return str(local)
    found = shutil.which(name)
    return found or str(local)


def missing_tools() -> list:
    if not IS_WINDOWS:
        # Außerhalb von Windows erwarten wir die Programme im System (für Tests).
        return [n for n in ("yt-dlp", "ffmpeg", "deno") if not shutil.which(n)]
    return [n for n in TOOL_DOWNLOADS if not (TOOLS_DIR / n).exists()]


def download_file(url: str, target: Path, report) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "MP3-Pfluecker"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        tmp = target.with_suffix(target.suffix + ".part")
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    report(done * 100 / total)
        tmp.replace(target)


def install_tools(report_status, report_progress) -> None:
    """Lädt fehlende Hilfsprogramme (nur Windows) in TOOLS_DIR."""
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    zips = {}  # URL -> lokaler ZIP-Pfad, damit ffmpeg-ZIP nur einmal geladen wird
    for name in missing_tools():
        url, inner = TOOL_DOWNLOADS[name]
        report_status(f"Einmalige Einrichtung: lade {name.replace(EXE, '')} …")
        if inner is None:
            download_file(url, TOOLS_DIR / name, report_progress)
            continue
        if url not in zips:
            zpath = TOOLS_DIR / ("_tmp_" + url.rsplit("/", 1)[-1])
            download_file(url, zpath, report_progress)
            zips[url] = zpath
        with zipfile.ZipFile(zips[url]) as zf:
            member = next(m for m in zf.namelist() if m.endswith(inner))
            with zf.open(member) as src, open(TOOLS_DIR / name, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for zpath in zips.values():
        zpath.unlink(missing_ok=True)


def update_ytdlp_if_due(report_status) -> None:
    """yt-dlp muss regelmäßig aktualisiert werden, weil YouTube sich oft ändert."""
    if not IS_WINDOWS:
        return
    try:
        last = float(UPDATE_STAMP.read_text())
    except (OSError, ValueError):
        last = 0
    if time.time() - last < UPDATE_EVERY_SECONDS:
        return
    report_status("Suche nach Updates …")
    try:
        run_tool(["yt-dlp", "-U"], timeout=120)
        UPDATE_STAMP.write_text(str(time.time()))
    except Exception:
        pass  # kein Internet o. ä. – beim nächsten Start erneut versuchen


def tool_env() -> dict:
    env = os.environ.copy()
    # Damit yt-dlp deno und ffmpeg in unserem Ordner findet:
    env["PATH"] = str(TOOLS_DIR) + os.pathsep + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def popen_kwargs() -> dict:
    kw = dict(env=tool_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
              text=True, encoding="utf-8", errors="replace")
    if IS_WINDOWS:
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW  # kein schwarzes Fenster
    return kw


def run_tool(args: list, timeout=None) -> str:
    cmd = [tool_path(args[0])] + args[1:]
    p = subprocess.run(cmd, timeout=timeout, **popen_kwargs())
    if p.returncode != 0:
        raise RuntimeError(p.stdout[-2000:])
    return p.stdout


# --------------------------------------------------------------------------
# Suchen und Herunterladen
# --------------------------------------------------------------------------

def search(query: str, count: int = 8) -> list:
    out = run_tool(["yt-dlp", "--flat-playlist", "--dump-single-json", "--no-warnings",
                    f"ytsearch{count}:{query}"], timeout=60)
    data = json.loads(out[out.index("{"):])
    results = []
    for e in data.get("entries") or []:
        vid = e.get("id")
        if not vid:
            continue
        results.append({
            "title": e.get("title") or "(ohne Titel)",
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration"),
            "url": f"https://www.youtube.com/watch?v={vid}",
        })
    return results


def format_duration(seconds) -> str:
    if not seconds:
        return ""
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def download_mp3(url: str, report_progress, report_status) -> str:
    """Lädt einen Song als MP3. Gibt den Dateinamen zurück."""
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    args = [
        tool_path("yt-dlp"), url,
        "--no-playlist",
        "-x", "--audio-format", "mp3", "--audio-quality", "0",
        "--embed-metadata", "--embed-thumbnail", "--convert-thumbnails", "jpg",
        "--ffmpeg-location", str(Path(tool_path("ffmpeg")).parent),
        "--windows-filenames", "--no-overwrites",
        "--newline", "--no-colors",
        "-P", str(MUSIC_DIR),
        "-o", "%(title)s.%(ext)s",
        "--print", "after_move:filepath",
    ]
    proc = subprocess.Popen(args, **popen_kwargs())
    last_lines = []
    filepath = ""
    for line in proc.stdout:
        line = line.rstrip()
        last_lines = (last_lines + [line])[-30:]
        m = PROGRESS_RE.search(line)
        if m:
            report_progress(float(m.group(1)))
        elif "[ExtractAudio]" in line:
            report_status("Wandle in MP3 um …")
            report_progress(100)
        elif line and not line.startswith("[") and line.lower().endswith(".mp3"):
            filepath = line
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("\n".join(last_lines))
    return Path(filepath).name if filepath else ""


def explain_error(text: str) -> str:
    t = text.lower()
    if "getaddrinfo" in t or "network" in t or "timed out" in t or "urlopen error" in t:
        return "Keine Internetverbindung. Bitte prüfen und noch einmal versuchen."
    if "sign in to confirm your age" in t or "age" in t and "restricted" in t:
        return "Dieses Video ist altersbeschränkt und kann nicht geladen werden."
    if "private video" in t or "video unavailable" in t:
        return "Dieses Video ist nicht verfügbar. Bitte einen anderen Treffer wählen."
    return ("Das hat leider nicht geklappt. Bitte einen anderen Treffer wählen "
            "oder die App morgen noch einmal starten (sie aktualisiert sich dann).")


# --------------------------------------------------------------------------
# Oberfläche
# --------------------------------------------------------------------------

class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.events = queue.Queue()
        self.results = []
        self.busy = False

        root.title(APP_NAME)
        root.geometry("820x680")
        root.minsize(640, 480)
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TButton", font=FONT, padding=(14, 8))
        style.configure("Big.TButton", font=(FONT[0], 16, "bold"), padding=(18, 12))
        style.configure("Treeview", font=FONT, rowheight=38)
        style.configure("Treeview.Heading", font=FONT_SMALL)
        style.configure("Horizontal.TProgressbar", thickness=22)

        pad = {"padx": 20}
        tk.Label(root, text="🎵 " + APP_NAME, font=FONT_BIG).pack(anchor="w", pady=(18, 4), **pad)
        tk.Label(root, text="Songname oder YouTube-Link eingeben und Enter drücken:",
                 font=FONT).pack(anchor="w", **pad)

        row = tk.Frame(root)
        row.pack(fill="x", pady=8, **pad)
        self.entry = tk.Entry(row, font=(FONT[0], 17), relief="solid", bd=1)
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda e: self.on_search())
        self.search_btn = ttk.Button(row, text="🔍 Suchen", command=self.on_search)
        self.search_btn.pack(side="left", padx=(10, 0))

        tk.Label(root, text="Treffer (den richtigen Song anklicken):", font=FONT_SMALL,
                 fg="#555").pack(anchor="w", pady=(6, 0), **pad)
        frame = tk.Frame(root)
        frame.pack(fill="both", expand=True, pady=4, **pad)
        self.tree = ttk.Treeview(frame, columns=("title", "duration"), show="headings", height=5,
                                 selectmode="browse")
        self.tree.heading("title", text="Titel")
        self.tree.heading("duration", text="Länge")
        self.tree.column("title", anchor="w", stretch=True)
        self.tree.column("duration", anchor="e", width=90, stretch=False)
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda e: self.on_download())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())

        btns = tk.Frame(root)
        btns.pack(fill="x", pady=8, **pad)
        self.dl_btn = ttk.Button(btns, text="⬇  Als MP3 speichern", style="Big.TButton",
                                 command=self.on_download)
        self.dl_btn.pack(side="left")
        ttk.Button(btns, text="📂 Meine Musik öffnen", command=self.open_folder).pack(side="right")

        self.progress = ttk.Progressbar(root, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(6, 4), **pad)
        self.status = tk.Label(root, text="", font=FONT, anchor="w", justify="left",
                               wraplength=760)
        self.status.pack(fill="x", pady=(0, 16), **pad)
        root.bind("<Configure>", lambda e: self.status.configure(
            wraplength=max(300, root.winfo_width() - 60)))

        self.update_buttons()
        self.root.after(100, self.poll_events)
        self.run_in_background(self.startup)
        self.entry.focus_set()

    # --- Hintergrundarbeit -------------------------------------------------

    def run_in_background(self, func, *args):
        self.busy = True
        self.update_buttons()

        def worker():
            try:
                func(*args)
            except Exception as exc:  # Fehler freundlich anzeigen
                self.events.put(("error", str(exc)))
            finally:
                self.events.put(("done", None))
        threading.Thread(target=worker, daemon=True).start()

    def poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.configure(text=value, fg="black")
                elif kind == "progress":
                    self.progress["value"] = value
                elif kind == "results":
                    self.show_results(value)
                elif kind == "success":
                    self.status.configure(text=value, fg="#1a7f37")
                elif kind == "error":
                    self.status.configure(text=explain_error(value), fg="#b42318")
                    self.progress["value"] = 0
                    if os.environ.get("MP3_PFLUECKER_DEBUG"):
                        print(value, file=sys.stderr)
                elif kind == "done":
                    self.busy = False
                    self.update_buttons()
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)

    def set_status(self, text):
        self.events.put(("status", text))

    def set_progress(self, value):
        self.events.put(("progress", value))

    # --- Abläufe -----------------------------------------------------------

    def startup(self):
        if missing_tools():
            if not IS_WINDOWS:
                raise RuntimeError("Fehlende Programme: " + ", ".join(missing_tools()))
            install_tools(self.set_status, self.set_progress)
            UPDATE_STAMP.write_text(str(time.time()))
        else:
            update_ytdlp_if_due(self.set_status)
        self.set_progress(0)
        self.set_status("Bereit. Tippen Sie oben einen Songnamen ein.")

    def on_search(self):
        if self.busy:
            return
        text = self.entry.get().strip()
        if not text:
            self.status.configure(text="Bitte zuerst einen Songnamen eingeben.", fg="#b42318")
            return
        self.tree.delete(*self.tree.get_children())
        self.results = []
        if URL_RE.match(text):
            # Direkter Link: gleich herunterladen
            self.run_in_background(self.do_download, text if text.startswith("http") else "https://" + text, "")
            return
        self.set_status(f"Suche nach „{text}“ …")
        self.run_in_background(self.do_search, text)

    def do_search(self, text):
        results = search(text)
        self.events.put(("results", results))
        if results:
            self.set_status("Bitte den richtigen Song anklicken und auf „Als MP3 speichern“ drücken.")
        else:
            self.set_status("Nichts gefunden. Bitte anders schreiben und erneut suchen.")

    def show_results(self, results):
        self.results = results
        for i, r in enumerate(results):
            title = r["title"] + (f"   ·  {r['channel']}" if r["channel"] else "")
            self.tree.insert("", "end", iid=str(i), values=(title, format_duration(r["duration"])))
        if results:
            self.tree.selection_set("0")
            self.tree.focus("0")
        self.update_buttons()

    def on_download(self):
        if self.busy:
            return
        sel = self.tree.selection()
        if not sel:
            self.status.configure(text="Bitte zuerst einen Song in der Liste anklicken.", fg="#b42318")
            return
        r = self.results[int(sel[0])]
        self.run_in_background(self.do_download, r["url"], r["title"])

    def do_download(self, url, title):
        self.set_progress(0)
        self.set_status(f"Lade „{title}“ …" if title else "Lade Song …")
        name = download_mp3(url, self.set_progress, self.set_status)
        self.set_progress(100)
        self.events.put(("success", f"✔ Fertig! „{name or title}“ liegt jetzt in „Meine Musik“."))

    def open_folder(self):
        MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        if IS_WINDOWS:
            os.startfile(MUSIC_DIR)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(MUSIC_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(MUSIC_DIR)])

    def update_buttons(self):
        state = "disabled" if self.busy else "normal"
        self.search_btn.configure(state=state)
        has_sel = bool(self.tree.selection())
        self.dl_btn.configure(state="normal" if (has_sel and not self.busy) else "disabled")
        if self.busy:
            self.root.configure(cursor="watch")
        else:
            self.root.configure(cursor="")


def main():
    if IS_WINDOWS:
        try:  # scharfe Schrift auf hochauflösenden Bildschirmen
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
