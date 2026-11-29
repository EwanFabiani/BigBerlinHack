# Hero und Team konsistent bauen

## Bestehende Website weiterbearbeiten
Vorhandene Dateien und Klassen wiederverwenden. Die beiliegenden Ausschnitte sind Original-Markup, keine isolierten Web Components. `assets/...`-Pfade darin beziehen sich auf den Website-Root, nicht auf den Speicherort des Snippets. Bei Übernahme in ein neues Projekt Bildpfade und interne Links passend auflösen.

CSS-Reihenfolge Home: `base.css` → `home-premium.css` → Inline-Styles in `index.html` → `mobile-ui.css`. About: `base.css` → Inline-Styles in `ueber-uns.html` → `subpage-premium.css` → `mobile-ui.css`. Danach lädt die Quelle eine Consent-/Analytics-CSS; sie ist nicht Bestandteil des Brand-Kerns. Original-Markup-Gesamtdateien zeigen die genaue Reihenfolge.

Die beiliegenden CSS-Dateien sind vollständige Referenzkopien. Nicht nur den ersten passenden Selektor lesen: dieselben Selektoren werden später mehrfach überschrieben. Insbesondere `mobile-ui.css` enthält globale, nicht nur mobile Buttonregeln.

## Home-Hero
Referenz: `assets/original-markup/hero-home.html` und `.hp-hero` in der vollständigen Home-CSS; die Inline-Styles der Gesamtseite gehören zum Referenzkontext.

Aufbau: kleine Wortmarken-Eyebrow, kurze zweigliedrige H1 mit dunkelgrüner Betonung, konkrete Subline, blaue primäre Aktion, unterstrichene sekundäre Aktion, großformatige überlagerte Produkt-Cutouts. Helle grün-silbrige Bühne; auf Desktop Text links und Motiv rechts. Flächenfarbe am unteren Rand muss zur nachfolgenden Section passen.

Für neue Inhalte die Leistung ändern, nicht blind „Dein bester Deal“ kopieren. Ein primärer CTA reicht. Keine Produktverfügbarkeit aus den Referenznamen ableiten. Die Original-Geräte sind Anschauungsmaterial, keine aktuelle Produktempfehlung.

Mobile bis 640px: normaler Fluss; Hero-H1 `clamp(3rem,14vw,4rem)`, seitlich 18px, primärer Button in voller Breite, Motiv kleiner unter dem Text. Zusätzliche Regeln bis 767/900px beachten. Desktop-Pinning nicht auf Mobilgeräte übertragen.

## Unterseiten-Hero
Referenz: `hero-about.html`, `body.subpage .page-hero`, Body-Klassen `subpage subpage-about`.

Dunkle grüne Bühne mit zurückgenommenem violettem Licht; große helle Headline, kleine Eyebrow, ein echtes Nutzenstatement. `data-ghost` erzeugt das große Hintergrundwort. Nicht als zweite semantische Überschrift behandeln. Kontakt hat eine eigene Breiten-/Typovariante. Für Angebote den bestehenden kompakten Hero beibehalten.

## Team-Section
Referenz: `team.html`; Body-Klassen `subpage subpage-about`.

Aktuell zwei Einheiten: echtes Momo-Porträt mit Name/Rolle links und typografische Team-Aussage rechts. Desktop-Verhältnis `.764fr 1.236fr`; auf Mobile eine Spalte. Die spätere Foto-Regel `.team-lead--photo` ersetzt die ältere textbasierte Momo-Karte. Keine älteren Reel-Notizen als aktuellen Kartenaufbau missverstehen.

Material: große Glasradien, dunkle grüne Bühne, sehr helle Schrift, weiche Randschimmer. Originalfoto nutzt `object-fit:cover`, final `object-position:50% 22%`; Portraitkarte auf Mobile mit ausreichend Höhe. Team-Headline hat finale Zeilenhöhe 1.06 und Tracking −.025em.

Keine zusätzlichen Personen erfinden. Erst bei echten neuen Namen, Rollen und freigegebenen Fotos in ein Mitarbeiter-Grid wechseln. Momo nicht als alleinige Marke darstellen. Wenn Originaltexte ersetzt werden, Nähe, Verständlichkeit und Teamgedanke erhalten.

## Werte-Section
`values.html`: drei Aussagen „Ehrlich beraten.“, „Deine Sprache.“, „Vor Ort. Zweimal.“. Diese Werte bleiben inhaltlich konsistent, auch wenn eine neue Section eine andere Form bekommt. Keine erfundenen Werte wie „Luxus“, „Disruption“ oder „Nachhaltigkeitsführer“ ergänzen.

## Umsetzungshinweise
Die Quell-Snippets enthalten `.reveal`, Motion- und Tracking-Attribute. Ohne die vorhandenen Motion-Skripte können Reveal-Elemente verborgen bleiben. Für einen statischen Standalone-Auszug Reveal-/Stagger-Klassen und Motion-Hooks entfernen oder eine lesbare statische Baseline implementieren. Nicht die ganze ursprüngliche Tracking-/Analytics-Integration importieren, nur um eine Section zu zeigen. Ein `role=link`-Container braucht Tastaturverhalten; bei neuer Umsetzung einen echten Link bevorzugen.

Bei neuen Sections nicht auf `nth-of-type` als alleinige Farbzuordnung vertrauen: das Einfügen einer Section kann bestehende Zuordnungen verschieben. Eigene benannte Section-Klasse nutzen und Start-/Endfarben gezielt an Nachbarn anschließen.

## Abnahme
- Farbrollen entsprechen tokens.json, CTA tatsächlich blau nach vollständiger Kaskade.
- Fontstack, Gewicht, Umbruch und Zeilenhöhe entsprechen der passenden Variante.
- Echte Bilder, richtige Ausschnitte, keine erfundenen Personen/Versprechen.
- Keine horizontalen Textüberläufe bei 390px; keine verwaiste Restkarte auf Desktop.
- 44px Touchziele, sichtbarer Fokus, ausreichender Kontrast auf tatsächlicher Fläche.
- Inhalte auch ohne Motion lesbar; Reduced Motion und Mobilfluss geprüft.
- Nachbarsections haben zusammenpassende Übergänge.
