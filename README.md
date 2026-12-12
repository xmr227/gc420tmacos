# Etikettendruck für Zebra GC420t (macOS)

Programm mit grafischer Oberfläche zum Bedrucken von Etiketten in
verschiedenen Größen (inkl. 100 × 150 mm) sowie Bildern (PNG/JPG/PDF)
auf dem Zebra GC420t – für macOS.

## Warum das A4-Problem hier verschwindet

Das Programm sendet **ZPL** (die native Zebra-Druckersprache) **direkt als
RAW-Daten** an die Druckwarteschlange (`lp -o raw`). Der Druckertreiber
rendert nichts – sein Papierformat (DIN A4 o. ä.) wird ignoriert;
die Etikettengröße kommt aus dem Programm (`^PW` / `^LL`, 203 dpi = 8 Punkte/mm).

## Voraussetzungen

- macOS – das war's. Benutzt wird das vorinstallierte `python3`
  (beim ersten Start fragt macOS ggf. nach der Installer-Option
  „Befehlszeilen-Tools installieren“ – einmal bestätigen).
- Für Bilder/PDF wird das in macOS enthaltene Werkzeug `sips` verwendet.
- Der Zebra-Drucker muss in macOS eingerichtet sein
  (Systemeinstellungen → Drucker & Scanner → Zebra hinzufügen;
  Treiber von [zebra.com](https://www.zebra.com/support.html) oder CUPS-Adapter).

## Starten

- Doppelklick auf **`Start.command`**.
- Beim ersten Mal blockiert eventuell die Gatekeeper-Warnung:
  **Control-Klick** auf die Datei → „Öffnen“ → „Öffnen“.
- Alternativ im Terminal:
  ```bash
  chmod +x Start.command
  ./Start.command
  ```
  oder direkt: `python3 gc420tlabel.py`

## Bedienung

- **Drucker**: Wird automatisch erkannt; Zebra wird vorausgewählt.
- **Etikettengröße**: Presets (75 × 50 mm und 100 × 150 mm) oder „Eigene Größe“
  – Breite/Höhe in mm.
- **Textzeilen**: Eine Beschriftung pro Zeile (leere Zeile = Abstand);
  Umbruch am Etikettenrand automatisch.
- **Text-Drehung**: Der Text lässt sich um 0° / 90° / 180° / 270° drehen
  (gleiche Drehrichtung wie beim Bild) – z. B. für seitlich lesbare
  Beschriftungen auf schmalen Etiketten. Die Vorschau dreht mit.
  Die Ausrichtung (Links/Mittig/Rechts) gilt auch für gedrehten Text:
  Mittig zentriert den gedrehten Textblock in der Etikettenbreite.
- **Bild drucken**: PNG / JPG / **PDF (Seite 1)** – wird intern über `sips`
  in die physikalische Drucker-Auflösung gerastert und als 1-bit-Grafik
  (ZPL `^GFA`, unkomprimiert in Streifen von je max. 96 Bildzeilen) gesendet.
- **Automatisch auf Bedrucktes zuschneiden**: Weiße Ränder werden erkannt und
  entfernt – bei z. B. einer DIN-A4-PDF mit kleinem bedrucktem Bereich wird
  automatisch auf den Inhalt herangezoomt, sodass dieser das Etikett ausfüllt
  (Abschaltbar). Passt der quer liegende Inhalt besser hochkant aufs Etikett,
  wird er automatisch um 90° gedreht – und zwar nur, wenn dabei nichts
  abgeschnitten werden müsste.
  - Modus „Schwarz/Weiß (Logo)“: harter Schwellwert (einstellbar), ideal für
    Logos/Schrift.
  - Modus „Dithering (Foto)“: Floyd–Steinberg-Diffusion für Fotos/Graustufen.
  - **Auto-Kontrast**: hellt dunkle Farbfelder automatisch auf (Graustufen
    werden auf den vollen Bereich gespreizt) – Text auf dunklem Grund bleibt
    lesbar statt in einem schwarzen Block zu verschwinden. Abschaltbar.
  - **Helligkeit**: −100…+100, hebt oder senkt die Graustufen vor dem Druck.
  - Bildbreite in mm einstellbar (0 = volle Etikettenbreite).
  - **Drehung** um 0° / 90° / 180° / 270° – die Vorschau dreht mit.
  - Text und Barcode erscheinen (wenn ausgefüllt) unter dem Bild.
- **Barcode**: Code 128 – wird vom Drucker selbst gerendert (gestochen scharf).
- **Ausrichtung** (Links/Mittig/Rechts), **Anzahl** (1–1000, Standard 1).
- **Aufsteigende Nummerierung** (optional): Druckt bei mehrfachen Etiketten eine
  fortlaufende Nummer auf jedes Etikett (als letzte Textzeile). Startwert frei
  wählbar (Standard 1). Aus (Standard) = alle Etiketten identisch.
- **Testetikett**: druckt das Etikett mit gerahmtem Rand, um Größe/Lage zu prüfen.
- **Deckkraft-Anpassung**: −30…+30 (ZPL `^MD`), falls der Druck zu hell/dunkel ist.
- **Skalierung des Inhalts**: 50–400 % – vergrößert/verkleinert Text, Barcode
  und Bild gemeinsam. Über 100 % ragt der Inhalt über den Etikettenrand hinaus
  und wird dort abgeschnitten (bewusst erlaubt, z. B. für randabfallende Bilder).
- **Bild verschieben**: In der Live-Vorschau das Bild mit der Maus anklicken
  und ziehen – die Position wird so auch gedruckt. Beim Laden eines neuen
  Bildes wird die Position zurückgesetzt.
- **Etikettenrand**: Solange ein Bild geladen ist, zeigt die Vorschau den
  Etikettenrand als **rot gestrichelte Linie** über dem Bild an.
- **Druckerliste**: Zeigt nur Zebra-Drucker (gefiltert); erscheint keiner,
  werden alle angezeigt.

## Hinweise / Fehlerbehebung

- Maximale Druckbreite des GC420t: **104 mm** – breitere Eingaben werden gewarnt.
- Wenn kein Drucker erscheint: `lpstat -p` im Terminal prüfen. Ist der Drucker
  nicht eingerichtet, geht das auch über die CUPS-Weboberfläche:
  [http://localhost:631](http://localhost:631) → Drucker hinzufügen.
- Falls `lp -o raw` von einer sehr neuen CUPS-Version abgelehnt wird, einen
  „Raw-Queue“ anlegen (CUPS-Weboberfläche → Drucker hinzufügen → ohne Treiber/
  „Keine“, Verbindung z. B. `usb://Zebra/GC420t`).
- Transparente PNG-Bereiche werden schwarz gedruckt – besser weißen Hintergrund
  verwenden oder das Bild vorher auf weißer Fläche einbrennen.

## Dateien

| Datei | Zweck |
|---|---|
| `Start.command` | Doppelklick-Starter (macOS) |
| `gc420tlabel.py` | Das eigentliche Programm (GUI + ZPL + RAW-Druck) |
