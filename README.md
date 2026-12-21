# MP3-Pflücker

Kleine Windows-App, mit der man Lieblingssongs von YouTube als MP3 speichert, um sie offline zu hören.

## Bedienung (für den Nutzer)

1. **MP3-Pfluecker.exe** doppelklicken.
   Beim allerersten Start richtet sich die App ein paar Minuten lang selbst ein (lädt ca. 150 MB Hilfsprogramme). Danach geht es schnell.
2. Oben einen **Songnamen** eintippen (z. B. „Udo Jürgens Griechischer Wein“) und **Enter** drücken.
   Ein YouTube-Link funktioniert auch, dann wird sofort geladen.
3. In der Liste die **gewünschten Songs anklicken**. Es erscheint ein Häkchen, auch mehrere gehen; nochmal klicken entfernt es.
   Dann auf **„Als MP3 speichern“** klicken. Mehrere Songs werden nacheinander geladen.
4. Fertig. Mit **„Meine Musik“** sieht man alle Songs. Sie liegen unter `Musik\MP3-Pflücker`, mit Titel und Coverbild.
5. **„Protokoll“** oben in der Menüleiste öffnet die Liste aller bisherigen Downloads (Datum, Titel, Kanal,
   Link, Datei) in Excel, oder in LibreOffice/OpenOffice, falls kein Excel installiert ist.
   Die Datei liegt als `Download-Protokoll.xlsx` im Musikordner.
   Songs, die schon geladen wurden, sind in den Suchtreffern grau mit „✔ schon geladen“ markiert.
6. **Ganze Playlist:** Menü *Datei → Playlist herunterladen …*, Link einfügen, dann „Als MP3 speichern“.
7. **Hilfe:** Menü *Hilfe → Bedienungsanleitung* (oder F1).

## Einrichtung (für dich)

- Die `.exe` bauen: auf einem Windows-PC mit Python 3.10+ `build.bat` doppelklicken. Ergebnis: `dist\MP3-Pfluecker.exe`.
- Diese eine Datei auf den PC des Vaters kopieren, z. B. auf den Desktop. Mehr braucht es nicht.
- Windows SmartScreen warnt beim ersten Start evtl. („Unbekannter Herausgeber“): *Weitere Informationen → Trotzdem ausführen*.

## Wie es funktioniert

Die App ist nur eine einfache Oberfläche. Die Arbeit machen drei bewährte Open-Source-Programme, die sie nach
`%LOCALAPPDATA%\MP3-Pfluecker\bin` lädt:

- **yt-dlp** lädt von YouTube. Die App aktualisiert es einmal täglich automatisch, denn YouTube ändert oft etwas.
- **ffmpeg** wandelt in MP3 um (beste Qualität, mit Titel und Cover).
- **deno** braucht yt-dlp seit Ende 2025 für YouTube.

Falls es mal nicht klappt: App schließen und neu starten (dann holt sie sich ggf. ein Update).
Zum Zurücksetzen den Ordner `%LOCALAPPDATA%\MP3-Pfluecker\bin` löschen. Daneben liegt `protokoll.json`,
aus der die Excel-Datei erzeugt wird. Die bitte behalten, sonst ist das Protokoll leer.
(Ein altes CSV-Protokoll aus Version 1.0 wird beim ersten Start automatisch übernommen.)

## Rechtlicher Hinweis

Gedacht für die private Nutzung. YouTubes Nutzungsbedingungen erlauben das Herunterladen eigentlich nicht,
und nach deutschem Recht ist die Privatkopie nur aus nicht offensichtlich rechtswidrigen Quellen erlaubt.
Am sichersten sind offizielle Kanäle der Künstler bzw. Labels.
