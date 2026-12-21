"""MP3-Pflücker: Lieblingssongs von YouTube als MP3 speichern.

Eine bewusst einfache Oberfläche: Songname (oder YouTube-Link) eintippen,
Enter drücken, Song aus der Liste wählen, "Als MP3 speichern" klicken.

Die eigentliche Arbeit machen drei bewährte Werkzeuge, die die App beim
ersten Start selbst herunterlädt und aktuell hält:
  - yt-dlp   (lädt von YouTube)
  - ffmpeg   (wandelt in MP3 um)
  - deno     (wird von yt-dlp seit Ende 2025 für YouTube benötigt)
"""

import csv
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
from tkinter import font as tkfont
from tkinter import simpledialog, ttk

APP_NAME = "MP3-Pflücker"
APP_VERSION = "1.1.1"

# Kontakt für Fragen und Fehlermeldungen (erscheint in der Hilfe)
CONTACT_NAME = "Dani"
CONTACT_DETAILS = "per E-Mail an daniel.roesch91@gmail.com oder einfach auf dem Handy anrufen"
IS_WINDOWS = sys.platform == "win32"

# Hier landen die fertigen MP3s: Musik\MP3-Pflücker
MUSIC_DIR = Path.home() / "Music" / APP_NAME
LOG_FILE = MUSIC_DIR / "Download-Protokoll.xlsx"
OLD_CSV_LOG = MUSIC_DIR / "Download-Protokoll.csv"  # Format bis Version 1.0

# Hier liegen die Hilfsprogramme (nur Windows; sonst werden sie im PATH gesucht)
if IS_WINDOWS:
    TOOLS_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MP3-Pfluecker" / "bin"
else:
    TOOLS_DIR = Path.home() / ".local" / "share" / "mp3-pfluecker" / "bin"

# Die eigentlichen Protokolldaten. Die Excel-Datei wird daraus jedes Mal neu erzeugt.
# So geht nichts verloren, falls sie gerade in Excel geöffnet (und gesperrt) ist.
LOG_DATA = TOOLS_DIR.parent / "protokoll.json"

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

def _flat_list(target: str, timeout: int = 60) -> dict:
    out = run_tool(["yt-dlp", "--flat-playlist", "--dump-single-json", "--no-warnings",
                    target], timeout=timeout)
    return json.loads(out[out.index("{"):])


# Aufräumen der YouTube-Titel für Dateiname, MP3-Titel und Protokoll:
# „Santana - Maria Maria (Official Video) | Legendary Session“ → „Santana - Maria Maria“.
# yt-dlp wendet die Regeln der Reihe nach an (--replace-in-metadata).
_TITLE_NOISE = (r"official|offiziell\w*|music\s*video|musikvideo|lyrics?|lyric\s*video|"
                r"audio|video\s*oficial|videoclip|clip\s*officiel|visuali[sz]er|hd|hq|4k|"
                r"1080p|720p|remaster(?:ed)?|full\s*album|mv|m/v")
TITLE_CLEANUP = [
    # Klammern mit typischen Zusätzen: (Official Video), [HD], (Lyrics), [4K Remaster] …
    (r"(?i)(?<=\S)\s*[\(\[\{【][^\(\)\[\]\{\}【】]*?\b(?:" + _TITLE_NOISE
     + r")\b[^\(\)\[\]\{\}【】]*[\)\]\}】]", ""),
    # Alles nach " | ", " // " usw. (Kanal-Werbung, „Legendary Session“ …)
    (r"(?<=\S)\s+(?:\||｜|//|‖)\s.*$", ""),
    # Ungeklammertes „Official (Music) Video“ am Ende
    (r"(?i)(?<=[\w\)\]!?.])\s*[-–—:]?\s*\bofficial\s+(?:music\s+|lyric\s+)?video\b.*$", ""),
    (r"(?i)(?<=\S)\s+(?:HD|HQ|4K)$", ""),
    # Doppelte Leerzeichen und übrig gebliebene Trennzeichen am Ende
    (r"\s{2,}", " "),
    (r"(?<=\S)[\s\-–—:|]+$", ""),
]

PAGE_SIZE = 8       # so viele Treffer pro "Seite"
MAX_RESULTS = 120   # irgendwann ist Schluss mit Nachladen


def search(query: str, start: int = 0, count: int = PAGE_SIZE) -> list:
    """Treffer Nr. start … start+count-1 einer YouTube-Suche."""
    # yt-dlp liefert immer die ersten N Treffer; die bekannten schneiden wir ab.
    return _entries(_flat_list(f"ytsearch{start + count}:{query}"))[start:]


def load_playlist(url: str) -> tuple:
    """Liest eine Playlist ein. Gibt (Name der Playlist, Liste der Songs) zurück."""
    data = _flat_list(url, timeout=300)
    return data.get("title") or "Playlist", _entries(data)


def _entries(data: dict) -> list:
    results = []
    for e in data.get("entries") or []:
        vid = e.get("id") or ""
        # Die YouTube-Suche liefert auch Kanäle und Playlists (ohne Länge).
        # Die kann man nicht als einzelnes Lied speichern, also weglassen.
        # Ebenso laufende Livestreams.
        if len(vid) != 11 or e.get("ie_key") == "YoutubeTab" or "/channel/" in (e.get("url") or ""):
            continue
        if e.get("live_status") == "is_live":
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


LOG_FIELDS = ["Datum", "Titel", "Kanal", "Link", "Datei"]


def video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", url)
    return m.group(1) if m else url


def _load_log_data() -> list:
    try:
        return json.loads(LOG_DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    # Erster Start nach dem Update: altes CSV-Protokoll (bis Version 1.0) übernehmen
    try:
        with open(OLD_CSV_LOG, newline="", encoding="utf-8-sig", errors="replace") as f:
            rows = [{k: row.get(k) or "" for k in LOG_FIELDS}
                    for row in csv.DictReader(f, delimiter=";")]
    except OSError:
        return []
    _save_log_data(rows)
    try:  # nicht löschen, nur beiseitelegen
        OLD_CSV_LOG.rename(OLD_CSV_LOG.with_name("Download-Protokoll (alt).csv"))
    except OSError:
        pass
    write_log_xlsx(rows)
    return rows


def _save_log_data(rows: list) -> None:
    LOG_DATA.parent.mkdir(parents=True, exist_ok=True)
    tmp = LOG_DATA.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LOG_DATA)


def read_log() -> list:
    """Alle bisherigen Downloads (Liste von Dicts mit den Schlüsseln aus LOG_FIELDS)."""
    return _load_log_data()


def downloaded_ids() -> set:
    return {video_id(row.get("Link", "")) for row in read_log()}


def write_log_xlsx(rows: list) -> bool:
    """Schreibt das Protokoll als Excel-Datei. False, wenn sie gerade gesperrt ist."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Downloads"
    ws.append(LOG_FIELDS)
    for row in rows:
        ws.append([row.get(k, "") for k in LOG_FIELDS])
        for cell in ws[ws.max_row]:
            cell.data_type = "s"  # Titel wie "=Lied" nicht als Formel deuten
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F5597")
        cell.alignment = Alignment(vertical="center")
    for cell in ws["D"][1:]:  # Links anklickbar machen
        if cell.value:
            cell.hyperlink = cell.value
            cell.style = "Hyperlink"
    for col, width in zip("ABCDE", (18, 55, 25, 46, 55)):
        ws.column_dimensions[col].width = width
    # Lange Titel umbrechen statt abschneiden
    wrap = Alignment(wrap_text=True, vertical="top")
    top = Alignment(vertical="top")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = wrap if cell.column_letter in "BCE" else top
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(LOG_FILE)
        return True
    except PermissionError:
        return False  # Datei ist gerade in Excel geöffnet; beim nächsten Mal klappt es


def append_log(title: str, channel: str, url: str, filename: str) -> None:
    """Merkt sich einen Download und aktualisiert die Excel-Datei."""
    rows = read_log()
    rows.append(dict(zip(LOG_FIELDS, [time.strftime("%d.%m.%Y %H:%M"), title, channel,
                                      url, filename])))
    _save_log_data(rows)
    write_log_xlsx(rows)


def repair_log() -> int:
    """Repariert Einträge mit kaputten Zeichen (�) aus Versionen vor 1.1.1.

    Die MP3-Dateien selbst haben die richtigen Namen. Darum suchen wir zu
    jedem kaputten Eintrag die passende Datei im Musikordner und übernehmen
    Dateiname und Titel von dort. Gibt die Zahl der reparierten Einträge zurück.
    """
    bad = "\ufffd"
    rows = read_log()
    if not any(bad in (r.get("Titel", "") + r.get("Datei", "")) for r in rows):
        return 0
    try:
        files = [p.name for p in MUSIC_DIR.iterdir() if p.suffix.lower() == ".mp3"]
    except OSError:
        return 0

    def pattern(text):  # jedes � steht für genau ein unbekanntes Zeichen
        return re.compile("(.)".join(re.escape(part) for part in text.split(bad)), re.S)

    fixed = 0
    for row in rows:
        name, title = row.get("Datei", ""), row.get("Titel", "")
        if bad not in name + title:
            continue
        found = []
        if bad in name:
            found = [(f, m) for f in files if (m := pattern(name).fullmatch(f))]
            if len(found) != 1:
                continue
            row["Datei"] = found[0][0]
        if bad in title:
            stem = Path(row["Datei"]).stem
            if pattern(title).fullmatch(stem):
                row["Titel"] = stem
            elif found and title.count(bad) == name.count(bad):
                # Titel weicht vom Dateinamen ab (z. B. „|“): Zeichen der Reihe nach einsetzen
                chars = iter(found[0][1].groups())
                row["Titel"] = "".join(next(chars) if c == bad else c for c in title)
        if row["Datei"] != name or row["Titel"] != title:
            fixed += 1
    if fixed:
        _save_log_data(rows)
        write_log_xlsx(rows)
    return fixed


def find_spreadsheet_program():
    """Excel bevorzugt, sonst LibreOffice oder OpenOffice. None = Windows entscheidet."""
    if not IS_WINDOWS:
        return shutil.which("libreoffice") or shutil.which("soffice")
    import winreg
    for exe in ("excel.exe", "scalc.exe", "soffice.exe"):
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, "SOFTWARE\\Microsoft\\Windows\\CurrentVersion"
                                          "\\App Paths\\" + exe) as key:
                    path = winreg.QueryValue(key, None).strip('"')
                if path and Path(path).exists():
                    return path
            except OSError:
                pass
    bases = [Path(os.environ[v]) for v in ("ProgramFiles", "ProgramFiles(x86)")
             if os.environ.get(v)]
    candidates = [b / "Microsoft Office" / "root" / f"Office{v}" / "EXCEL.EXE"
                  for b in bases for v in ("16", "15")]
    candidates += [b / name / "program" / "scalc.exe"
                   for b in bases for name in ("LibreOffice", "OpenOffice 4")]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def download_mp3(url: str, report_progress, report_status) -> dict:
    """Lädt einen Song als MP3. Gibt Titel, Kanal und Dateinamen zurück."""
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    args = [
        tool_path("yt-dlp"), url,
        "--no-playlist",
        "-x", "--audio-format", "mp3", "--audio-quality", "0",
        "--embed-metadata", "--embed-thumbnail", "--convert-thumbnails", "jpg",
        "--ffmpeg-location", str(Path(tool_path("ffmpeg")).parent),
        "--windows-filenames", "--no-overwrites",
        "--newline", "--no-colors",
        # --print schaltet yt-dlp leise; --progress holt den Fortschritt zurück
        "--progress",
        "--progress-template",
        "download:@@PROG@@%(progress.downloaded_bytes)s@@"
        "%(progress.total_bytes,progress.total_bytes_estimate)s",
        "--progress-template", "postprocess:@@PP@@%(progress.postprocessor)s",
        "-P", str(MUSIC_DIR),
        "-o", "%(title)s.%(ext)s",
        # Windows gibt Programmausgaben nicht in UTF-8 aus, wodurch z. B. „–“ oder
        # „ü“ kaputtgingen. Darum: UTF-8 erzwingen und die Infos zusätzlich als
        # JSON ausgeben (%(...)j), das nur ASCII-Zeichen enthält.
        "--encoding", "utf-8",
        *[arg for rx, rep in TITLE_CLEANUP
          for arg in ("--replace-in-metadata", "title", rx, rep)],
        "--trim-filenames", "150",
        "--print", "after_move:@@INFO@@[%(title|null)j, %(channel,uploader|null)j, %(filepath|null)j]",
    ]
    proc = subprocess.Popen(args, **popen_kwargs())
    last_lines = []
    info = {"title": "", "channel": "", "file": ""}
    converting = False
    for line in proc.stdout:
        line = line.rstrip()
        last_lines = (last_lines + [line])[-30:]
        if line.startswith("@@PROG@@"):
            try:
                done, total = line.split("@@")[2:4]
                report_progress(min(100.0, float(done) * 100 / float(total)))
            except (ValueError, ZeroDivisionError):
                pass
        elif line.startswith("@@PP@@"):
            if "ExtractAudio" in line and not converting:
                converting = True
                report_status("Wandle in MP3 um …")
                report_progress(100)
        elif line.startswith("@@INFO@@"):
            try:
                title, channel, filepath = json.loads(line[len("@@INFO@@"):])
                info = {"title": title or "", "channel": channel or "",
                        "file": Path(filepath).name if filepath else ""}
            except (ValueError, TypeError):
                pass
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("\n".join(last_lines))
    return info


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
        self.checked = set()  # Indizes der angehakten Treffer
        self.query = ""          # aktuelle Suche (für das Nachladen)
        self.more_available = False
        self.loading_more = False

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

        menubar = tk.Menu(root)
        filemenu = tk.Menu(menubar, tearoff=False)
        filemenu.add_command(label="Playlist herunterladen …", command=self.on_playlist)
        filemenu.add_command(label="Musikordner öffnen", command=self.open_folder)
        filemenu.add_separator()
        filemenu.add_command(label="Beenden", command=root.destroy)
        menubar.add_cascade(label="Datei", menu=filemenu)
        # Ein Klick genügt: öffnet die Liste aller Downloads in Excel
        menubar.add_command(label="Protokoll", command=self.open_log)
        helpmenu = tk.Menu(menubar, tearoff=False)
        helpmenu.add_command(label="Bedienungsanleitung", accelerator="F1", command=self.show_help)
        helpmenu.add_separator()
        helpmenu.add_command(label=f"Über {APP_NAME}", command=self.show_about)
        menubar.add_cascade(label="Hilfe", menu=helpmenu)
        root.bind("<F1>", lambda e: self.show_help())
        root.config(menu=menubar)
        self.menu = filemenu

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

        tk.Label(root, text="Treffer (gewünschte Songs anklicken, auch mehrere):",
                 font=FONT_SMALL, fg="#555").pack(anchor="w", pady=(6, 0), **pad)
        frame = tk.Frame(root)
        frame.pack(fill="both", expand=True, pady=4, **pad)
        self.tree = ttk.Treeview(frame, columns=("check", "title", "duration"), show="headings",
                                 height=5, selectmode="none")
        self.tree.heading("check", text="")
        self.tree.heading("title", text="Titel")
        self.tree.heading("duration", text="Länge")
        self.tree.column("check", anchor="center", width=50, stretch=False)
        self.tree.column("title", anchor="w", stretch=True)
        self.tree.tag_configure("checked", background="#dbeafe")
        self.tree.tag_configure("done", foreground="#888")
        self.tree.column("duration", anchor="e", width=90, stretch=False)
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")
        def on_yscroll(first, last):
            sb.set(first, last)
            # Ganz unten angekommen (oder passt alles ins Fenster)? Weitere Treffer holen.
            if float(last) >= 0.999:
                self.root.after_idle(self.load_more)
        self.tree.configure(yscrollcommand=on_yscroll)
        self.tree.bind("<Button-1>", self.on_tree_click)

        btns = tk.Frame(root)
        btns.pack(fill="x", pady=8, **pad)
        self.dl_btn = ttk.Button(btns, text="⬇  Als MP3 speichern", style="Big.TButton",
                                 command=self.on_download)
        self.dl_btn.pack(side="left")
        ttk.Button(btns, text="📂 Meine Musik", command=self.open_folder).pack(side="right")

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
                elif kind == "more_results":
                    self.append_results(*value)
                elif kind == "playlist":
                    self.show_results(value, check_all=True)
                elif kind == "mark_done":
                    self.mark_done(value)
                elif kind == "partial":
                    count, failed = value
                    self.status.configure(
                        text=f"{count} Song(s) gespeichert. Nicht geklappt: " + ", ".join(failed)
                        + ". Bitte dafür einen anderen Treffer wählen.", fg="#b45309")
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
                    if self.tree.yview()[1] >= 0.999:
                        self.load_more()
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)

    def set_status(self, text):
        self.events.put(("status", text))

    def set_progress(self, value):
        self.events.put(("progress", value))

    # --- Abläufe -----------------------------------------------------------

    def startup(self):
        try:
            repair_log()
        except Exception:
            pass  # Reparatur ist nur ein Extra, darf den Start nie verhindern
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
        self.query, self.more_available = "", False
        if URL_RE.match(text):
            # Direkter Link: gleich herunterladen
            self.run_in_background(self.do_download, text if text.startswith("http") else "https://" + text, "")
            return
        self.set_status(f"Suche nach „{text}“ …")
        self.run_in_background(self.do_search, text)

    def do_search(self, text):
        results = search(text)
        self.query = text
        self.more_available = len(results) > 0
        self.events.put(("results", results))
        if results:
            self.set_status("Gewünschte Songs anklicken (Häkchen) und auf „Als MP3 speichern“ drücken.")
        else:
            self.set_status("Nichts gefunden. Bitte anders schreiben und erneut suchen.")

    def load_more(self):
        if self.busy or self.loading_more or not self.more_available or not self.query:
            return
        if len(self.results) >= MAX_RESULTS:
            self.more_available = False
            return
        self.loading_more = True
        self.tree.insert("", "end", iid="loading", tags=("done",),
                         values=("", "Lade weitere Treffer …", ""))
        query, start = self.query, len(self.results)

        def worker():
            try:
                more = search(query, start)
            except Exception:
                more = []
            self.events.put(("more_results", (query, start, more)))
        threading.Thread(target=worker, daemon=True).start()

    def append_results(self, query, start, more):
        self.loading_more = False
        if self.tree.exists("loading"):
            self.tree.delete("loading")
        if query != self.query or start != len(self.results):
            return  # inzwischen wurde neu gesucht
        known = {r["url"] for r in self.results}
        more = [r for r in more if r["url"] not in known]
        self.more_available = len(more) > 0
        self.add_rows(more)
        self.update_buttons()

    def show_results(self, results, check_all=False):
        self.tree.delete(*self.tree.get_children())
        self.results = []
        self.checked = set()
        self.add_rows(results, check_all)
        self.tree.yview_moveto(0)
        self.update_buttons()

    def add_rows(self, rows, check_all=False):
        already = downloaded_ids()
        offset = len(self.results)
        self.results.extend(rows)
        for i, r in enumerate(rows, offset):
            title = r["title"] + (f"   ·  {r['channel']}" if r["channel"] else "")
            done = video_id(r["url"]) in already
            if done:
                title = "✔ schon geladen:  " + title
            check = check_all and not done
            if check:
                self.checked.add(i)
            tags = ("done",) if done else ("checked",) if check else ()
            self.tree.insert("", "end", iid=str(i), tags=tags,
                             values=("☑" if check else "☐", title, format_duration(r["duration"])))

    def on_playlist(self):
        if self.busy:
            return
        url = simpledialog.askstring(
            "Playlist herunterladen",
            "Link zur YouTube-Playlist einfügen (Strg+V):", parent=self.root)
        if not url or not url.strip():
            return
        url = url.strip()
        if "list=" not in url:
            self.status.configure(text="Das ist kein Playlist-Link (er muss „list=“ enthalten).",
                                  fg="#b42318")
            return
        self.set_status("Lese die Playlist ein …")
        self.run_in_background(self.do_load_playlist, url)

    def do_load_playlist(self, url):
        name, songs = load_playlist(url)
        self.query, self.more_available = "", False
        self.events.put(("playlist", songs))
        new = len([s for s in songs if video_id(s["url"]) not in downloaded_ids()])
        if not songs:
            self.set_status("Die Playlist ist leer oder nicht öffentlich.")
        elif new:
            self.set_status(f"Playlist „{name}“: {len(songs)} Songs, {new} davon neu und angehakt. "
                            "Jetzt auf „Als MP3 speichern“ klicken.")
        else:
            self.set_status(f"Playlist „{name}“: alle {len(songs)} Songs sind schon geladen.")

    def on_tree_click(self, event):
        """Ein Klick auf eine Zeile setzt oder entfernt das Häkchen."""
        if self.busy:
            return "break"
        iid = self.tree.identify_row(event.y)
        if not iid or not iid.isdigit():
            return "break"
        i = int(iid)
        tags = [t for t in self.tree.item(iid, "tags") if t != "checked"]
        if i in self.checked:
            self.checked.discard(i)
            self.tree.set(iid, "check", "☐")
        else:
            self.checked.add(i)
            self.tree.set(iid, "check", "☑")
            tags.append("checked")
        self.tree.item(iid, tags=tags)
        self.update_buttons()
        return "break"

    def on_download(self):
        if self.busy:
            return
        if not self.checked:
            self.status.configure(text="Bitte zuerst mindestens einen Song in der Liste anklicken.",
                                  fg="#b42318")
            return
        songs = [self.results[i] for i in sorted(self.checked)]
        self.run_in_background(self.do_download_many, songs)

    def do_download(self, url, title):
        """Ein einzelner Song über einen direkten Link."""
        self.do_download_many([{"url": url, "title": title, "channel": ""}])

    def do_download_many(self, songs):
        ok, failed, last_error = [], [], ""
        total = len(songs)
        for n, song in enumerate(songs, 1):
            prefix = f"Song {n} von {total}: " if total > 1 else ""
            title = song["title"]
            def overall(p, n=n):
                # Ein Balken für alles: fertige Songs + Anteil des aktuellen Songs
                self.set_progress(((n - 1) + p / 100) * 100 / total)
            overall(0)
            self.set_status(prefix + (f"Lade „{title}“ …" if title else "Lade Song …"))
            try:
                info = download_mp3(song["url"], overall,
                                    lambda text: self.set_status(prefix + text))
            except Exception as exc:
                failed.append(title or song["url"])
                last_error = str(exc)
                continue
            append_log(info["title"] or title, info["channel"] or song.get("channel", ""),
                       song["url"], info["file"])
            ok.append(info["title"] or title)
            self.events.put(("mark_done", song["url"]))
        self.set_progress(100 if ok else 0)
        if not failed:
            if total == 1:
                msg = f"✔ Fertig! „{ok[0]}“ liegt jetzt in „Meine Musik“."
            else:
                msg = f"✔ Fertig! Alle {total} Songs liegen jetzt in „Meine Musik“."
            self.events.put(("success", msg))
        elif ok:
            self.events.put(("partial", (len(ok), failed)))
        else:
            raise RuntimeError(last_error)

    def mark_done(self, url):
        for i, r in enumerate(self.results):
            if r["url"] == url and self.tree.exists(str(i)):
                iid = str(i)
                title = self.tree.set(iid, "title")
                if not title.startswith("✔"):
                    self.tree.set(iid, "title", "✔ schon geladen:  " + title)
                self.tree.set(iid, "check", "☐")
                self.tree.item(iid, tags=("done",))
                self.checked.discard(i)

    # --- Hilfe ---------------------------------------------------------------

    def _text_window(self, title, heading, columns, col_width=500):
        """Fenster mit gut lesbarem Text in Spalten, das ohne Scrollen auskommt.

        Die Fenstergröße richtet sich nach dem Text. Passt er nicht auf den
        Bildschirm, wird die Schrift Schritt für Schritt etwas kleiner.
        """
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.withdraw()
        f_body = tkfont.Font(family=FONT[0], size=FONT[1])
        f_h1 = tkfont.Font(family=FONT[0], size=FONT_BIG[1], weight="bold")
        f_h2 = tkfont.Font(family=FONT[0], size=FONT[1] + 1, weight="bold")
        f_contact = tkfont.Font(family=FONT[0], size=FONT[1], weight="bold")

        tk.Label(win, text=heading, font=f_h1, anchor="w").pack(fill="x", padx=24, pady=(18, 4))
        btn = ttk.Button(win, text="Schließen", command=win.destroy)
        btn.pack(side="bottom", pady=(4, 14))
        body = tk.Frame(win)
        body.pack(fill="both", expand=True, padx=16)
        texts = []
        for sections in columns:
            text = tk.Text(body, wrap="word", font=f_body, relief="flat", bg=win.cget("bg"),
                           padx=8, pady=0, spacing1=2, spacing3=5, cursor="arrow",
                           width=1, height=1, highlightthickness=0, borderwidth=0)
            text.pack(side="left", fill="both", expand=True, padx=(0, 8))
            text.tag_configure("h2", font=f_h2, spacing1=12)
            text.tag_configure("contact", font=f_contact, foreground="#1d4ed8")
            for tag, content in sections:
                text.insert("end", content + "\n", tag)
            text.delete("end-1c")  # letzte Leerzeile weg
            text.configure(state="disabled")
            texts.append(text)

        width = len(columns) * col_width + 40
        max_h = win.winfo_screenheight() - 90  # Platz für Taskleiste und Titelzeile
        win.geometry(f"{width}x{max_h}+-10000+-10000")  # unsichtbar ausmessen
        win.deiconify()
        while True:
            win.update_idletasks()
            win.update()
            text_h = max(int(t.tk.call(t._w, "count", "-update", "-ypixels", "1.0", "end"))
                         for t in texts)
            chrome = win.winfo_height() - texts[0].winfo_height()
            needed = text_h + chrome + 8
            if needed <= max_h or f_body.cget("size") <= 10:
                break
            for f in (f_body, f_h2, f_contact, f_h1):
                f.configure(size=f.cget("size") - 1)
        height = min(needed, max_h)
        x = max(0, (win.winfo_screenwidth() - width) // 2)
        y = max(0, (win.winfo_screenheight() - height) // 2 - 20)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.bind("<Escape>", lambda e: win.destroy())
        btn.focus_set()

    def show_help(self):
        left = [
            ("", "Mit dieser App speichern Sie Lieder von YouTube als MP3 auf Ihrem "
                 "Computer und können sie danach jederzeit anhören, auch ohne Internet."),
            ("h2", "1. Lied suchen"),
            ("", "Namen des Liedes oben in das weiße Feld tippen, am besten mit Künstler, "
                 "z. B. „Udo Jürgens Griechischer Wein“. Dann Enter drücken. "
                 "Ein eingefügter YouTube-Link (Strg + V) wird sofort gespeichert."),
            ("h2", "2. Lieder auswählen"),
            ("", "Auf jedes gewünschte Lied klicken: Es bekommt ein Häkchen ☑. "
                 "Ein zweiter Klick entfernt es wieder. Nach unten scrollen zeigt weitere "
                 "Treffer. Graue Lieder („✔ schon geladen“) haben Sie bereits."),
            ("h2", "3. Speichern"),
            ("", "Auf „Als MP3 speichern“ klicken. Der Balken zeigt den Fortschritt. "
                 "Bitte warten, bis „Fertig!“ erscheint."),
            ("h2", "4. Anhören"),
            ("", "„Meine Musik“ öffnet den Ordner mit allen Liedern. "
                 "Doppelklick auf ein Lied spielt es ab."),
        ]
        right = [
            ("h2", "Ganze Playlist speichern"),
            ("", "Menü „Datei“ → „Playlist herunterladen …“, Link einfügen, dann "
                 "„Als MP3 speichern“ klicken."),
            ("h2", "Was habe ich schon?"),
            ("", "„Protokoll“ oben im Menü öffnet die Liste aller gespeicherten Lieder "
                 "in Excel."),
            ("h2", "Wenn etwas nicht klappt"),
            ("", "• Ist der Computer mit dem Internet verbunden?\n"
                 "• Einen anderen Treffer aus der Liste wählen.\n"
                 "• App schließen und neu starten. Sie holt sich dabei Updates."),
            ("h2", "Fragen oder Fehler entdeckt?"),
            ("", f"Wenn Sie Fragen haben oder Ihnen ein Fehler im Programm auffällt, "
                 f"melden Sie sich bitte bei {CONTACT_NAME}:"),
            ("contact", CONTACT_DETAILS),
        ]
        self._text_window(f"{APP_NAME} – Hilfe", f"So funktioniert der {APP_NAME}",
                          [left, right])

    def show_about(self):
        self._text_window(f"Über {APP_NAME}", f"🎵 {APP_NAME}", [[
            ("", f"Version {APP_VERSION}"),
            ("", "Speichert Lieblingslieder von YouTube als MP3 zum Offline-Hören. "
                 "Bitte nur für den privaten Gebrauch."),
            ("", "Verwendet die freien Programme yt-dlp, FFmpeg und Deno."),
            ("h2", "Fragen oder Fehler entdeckt?"),
            ("contact", CONTACT_DETAILS),
        ]], col_width=520)

    def open_log(self):
        rows = read_log()
        if not rows:
            self.status.configure(text="Es wurde noch nichts heruntergeladen.", fg="black")
            return
        # Excel-Datei auf den neuesten Stand bringen. Klappt das nicht, ist sie
        # schon offen; dann holt Excel sie beim Öffnen einfach nach vorne.
        write_log_xlsx(rows)
        program = find_spreadsheet_program()
        try:
            if program:
                subprocess.Popen([program, str(LOG_FILE)])
            elif IS_WINDOWS:
                os.startfile(LOG_FILE)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(LOG_FILE)])
            else:
                subprocess.Popen(["xdg-open", str(LOG_FILE)])
        except OSError:
            self.status.configure(
                text="Es ist kein Programm für Tabellen (Excel oder LibreOffice) installiert. "
                     f"Das Protokoll liegt hier: {LOG_FILE}", fg="#b42318")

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
        self.menu.entryconfigure(0, state=state)
        n = len(self.checked)
        self.dl_btn.configure(state="normal" if (n and not self.busy) else "disabled",
                              text=f"⬇  {n} Songs als MP3 speichern" if n > 1
                              else "⬇  Als MP3 speichern")
        if self.busy:
            self.root.configure(cursor="watch")
        else:
            self.root.configure(cursor="")


def resource_path(relative: str) -> Path:
    """Pfad zu mitgelieferten Dateien, auch innerhalb der PyInstaller-.exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


ICON_FILE = resource_path("assets/AudioPfluecker.ico")


def set_window_icon(root: tk.Tk) -> None:
    if not ICON_FILE.exists():
        return
    try:
        if IS_WINDOWS:
            # default= gilt auch für alle weiteren Fenster der App
            root.iconbitmap(default=str(ICON_FILE))
        else:
            root.iconphoto(True, tk.PhotoImage(file=str(ICON_FILE)))
    except tk.TclError:
        pass


def main():
    if IS_WINDOWS:
        try:
            import ctypes
            # Eigene App-Kennung, damit Windows in der Taskleiste unser Icon zeigt
            # (statt sie unter "Python" einzusortieren).
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MP3Pfluecker.App")
            # scharfe Schrift auf hochauflösenden Bildschirmen
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    set_window_icon(root)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
