# Handy Performance · Branding-System
Stand: 29. November 2026. Aus dem vorhandenen Projekt extrahiert, kein Redesign.

## So verwendest du den Ordner
Gib einer KI den Unterordner `handy-performance-brand` mit und sage:

> Lies zuerst handy-performance-brand/SKILL.md. Erstelle eine neue Hero-Section für Handy Performance. Verwende die dokumentierten Markenwerte, Tokens und Originalreferenzen. Übernimm den bestehenden Stil und kennzeichne fehlende Inhalte, statt sie zu erfinden.

Für eine Team-Section:

> Lies handy-performance-brand/SKILL.md und references/PATTERNS.md. Erstelle eine Team-Section im bestehenden Handy-Performance-Stil. Verwende die vorhandenen echten Bilder und die belegten Teamangaben.

## Inhalt
- `handy-performance-brand/SKILL.md`: wiederverwendbarer KI-Skill.
- `references/BRAND.md`: Markenwerte, Sprache, Farbrollen, Typografie und feste Grenzen.
- `references/PATTERNS.md`: Bauanleitungen für Hero und Team, inklusive CSS-Reihenfolge und Breakpoints.
- `references/SOURCES.md`: Quellenrangfolge, Widersprüche und Prüfstatus.
- `assets/tokens.json` und `assets/tokens.css`: maschinenlesbare Werte und CSS-Aliase.
- `assets/original-css/`: vollständige Original-CSS, damit späte Überschreibungen erhalten bleiben.
- `assets/original-markup/`: exakte Hero-, Team- und Werte-Auszüge; ganze Quellseiten als `.txt` zur Recherche.
- `assets/img/`: vorhandene Marken-, Laden-, Team- und ausgewählte Referenzbilder.
- `source-manifest.json`: Herkunft und SHA-256-Prüfsummen der kopierten Quellen.

## Als Codex-Skill installieren
Der Unterordner `handy-performance-brand` ist vollständig und portabel. Für projektbezogene automatische Erkennung kopierst du ihn nach `.agents/skills/handy-performance-brand/` im gewünschten Projekt; für persönliche Nutzung nach `~/.codex/skills/handy-performance-brand/`. Danach einen neuen Chat starten, damit der Skill entdeckt wird. Aufruf: `$handy-performance-brand`.

Der Skill wurde zusätzlich im vorhandenen Handy-Performance-Projekt unter `.agents/skills/handy-performance-brand/` hinterlegt. In einem neuen Chat mit diesem Projekt ist er auffindbar. Für andere Projekte den Skill-Ordner wie oben beschrieben kopieren. Ohne Installation funktioniert die explizite Anweisung, die enthaltene SKILL.md zu lesen.

## Wichtigster Befund
Der aktuelle lokale Auftritt kombiniert grüne/silbrige atmosphärische Flächen mit **blauen primären Buttons (#234dd1)**. Die Basis-CSS allein zeigt noch grüne Buttons; eine später geladene Datei überschreibt sie auch auf Desktop. Genau diese Unterscheidung verhindert, dass neue Sections unabsichtlich wie eine alte Version aussehen.

Der Skill macht die Regeln wiederholbar. Eine pixelgenaue Übereinstimmung erfordert zusätzlich den visuellen Vergleich im jeweiligen Zielprojekt. Das Paket ist ein eingefrorener Stand; spätere Markenänderungen müssen bewusst darin nachgeführt werden.
