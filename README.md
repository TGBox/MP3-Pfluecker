# MP3-Pflücker

Kleine Windows-App, mit der man Lieblingssongs von YouTube als MP3 speichert, um sie offline zu hören.

## Bedienung (für den Nutzer)

1. **MP3-Pfluecker.exe** doppelklicken.
   Beim allerersten Start richtet sich die App ein paar Minuten lang selbst ein (lädt ca. 150 MB Hilfsprogramme). Danach geht es schnell.
2. Oben einen **Songnamen** eintippen (z. B. „Udo Jürgens Griechischer Wein“) und **Enter** drücken.
   Ein YouTube-Link funktioniert auch, dann wird sofort geladen.
3. In der Liste den **richtigen Song anklicken** und auf **„Als MP3 speichern“** klicken (oder doppelklicken).
4. Fertig. Mit **„Meine Musik öffnen“** sieht man alle Songs. Sie liegen unter `Musik\MP3-Pflücker`, mit Titel und Coverbild.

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
Zum Zurücksetzen den Ordner `%LOCALAPPDATA%\MP3-Pfluecker` löschen.

## Rechtlicher Hinweis

Gedacht für die private Nutzung. YouTubes Nutzungsbedingungen erlauben das Herunterladen eigentlich nicht,
und nach deutschem Recht ist die Privatkopie nur aus nicht offensichtlich rechtswidrigen Quellen erlaubt.
Am sichersten sind offizielle Kanäle der Künstler bzw. Labels.
