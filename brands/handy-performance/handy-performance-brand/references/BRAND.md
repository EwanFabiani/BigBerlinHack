# Markenstandard · Handy Performance

## Status und Geltung
Extrahierter Arbeitsstand vom 29.11.2026 aus `site/`. Die Brand-Identität stammt aus vorhandenen Seiten und Projektunterlagen; keine neu erfundene Positionierung. Keine pauschale Behauptung einer Kundenfreigabe. Die Brand des Zulassungsdienstes und Performance-Glass-Verpackung sind eigenständige Kontexte.

## Marke, Publikum, Nutzen
Handy Performance ist ein Berliner Anbieter für Handys, Tarife, VIP-Nummern und Zubehör mit persönlicher Beratung und Kontakt über WhatsApp bzw. im Laden. Die Website spricht Menschen an, die eine verständliche Auswahl und eine erreichbare Ansprechperson suchen. Das ist aus den Seiteninhalten abgeleitet, keine neue Marktforschung.

## Belegte Werte und ihre Konsequenzen
| Wert | Vorhandener Beleg | Konsequenz für neue Sections |
|---|---|---|
| Zuhören vor Verkaufen | „Beratung beginnt mit Zuhören.“ | Bedarf und Alltag erklären; keinen anonymen Verkaufsdruck erzeugen. |
| Ehrlichkeit und Transparenz | „Ehrlich beraten.“ / Preis vor Unterschrift klar | Verständliche Aussagen; keine erfundenen Ersparnisse, Garantien oder Superlative. |
| Verständlichkeit | „Wir hören zu, erklären verständlich…“ | Kurze deutsche Sätze; Technik in konkreten Nutzen übersetzen. |
| Nähe und Verfügbarkeit | „…bleiben auch nach dem Kauf erreichbar.“ | Kontaktweg sichtbar; Team und reale Läden zeigen. |
| Mehrsprachigkeit | Deutsch, Englisch, Arabisch, Türkisch | Sprachkompetenz sachlich nennen; keine nicht vorhandenen Sprachversionen vortäuschen. |
| Gemeinschaft | „Vier Sprachen. Zwei Läden. Ein Team.“ | Momo zusammen mit dem Team erzählen, keine erfundenen Mitarbeiterprofile. |

Quellen: `ueber-uns.html` Hero, Story, Team und Werte; `index.html` Prozess und Leistungen.

## Textstimme
Deutsch, direkte du-Ansprache, persönlich, klar, selbstbewusst. Kurze Ergebnis-Headlines mit gezieltem Umbruch; ein Gedanke je Satz. Häufig Punkt statt Ausrufezeichen. Keine austauschbaren Formeln wie „Innovation trifft Exzellenz“. Eine Subline erklärt konkret, was die Leistung bringt.

Originalbeispiele: „Beratung beginnt mit Zuhören.“ · „Das Team hinter der Theke.“ · „Ehrlich beraten.“ · „Lern uns kennen.“

CTAs benennen die Aktion: „Anfragen“, „Route planen“, im aktuellen Home-Hero „Per WhatsApp anfragen“. Die ältere Regel „primär immer ein Wort“ ist daher kein universelles Muss. Bestehende Superlative wie „Dein bester Deal“ sind Originalcopy, keine Erlaubnis, neue unbelegte Bestpreisversprechen zu formulieren.

## Visuelle Identität
Große, eng laufende System-Sans; großzügige Bildbühnen; transparente Glasflächen; weich ineinander übergehende Silber-, Grün- und Graphitflächen; dezent violette Lichtanteile; echte Produktfreisteller und echte Laden-/Teamfotos. Große dekorative Wörter können hinter dem Inhalt stehen, deutlich zurückgenommen. Sie ersetzen keine lesbare Überschrift.

Kein durchgehend weißes Minimal-Layout aus dem alten Apple-Dokument. Keine ungefragte neue Serifenschrift, Orange-/Violett-CTA-Palette, Stock-Teamfotos oder dekorativen Icon-Kacheln.

## Farbrollen (verbindlicher Arbeitsstand)
| Rolle | Wert | Anwendung |
|---|---|---|
| Primäre Aktion | #234dd1 | `.btn-primary`, `.wa-btn`, `.nav-cta`, `.nav-menu-cta`, `.subpage-float-cta` |
| Aktion Hover | #183dae | Gleiche primäre Elemente |
| Schrift auf Aktion | #ffffff | Auf blauem Button |
| Aktionsrand / Auswahl | #6484ed / #e4ebff | Rand und selektierte Chip-Fläche |
| Grün auf heller Fläche | #00753c | Textlinks / Basis-Fokus |
| Helles Grün | #00e676 | Basisakzent und Text auf Dunkel; nicht auf Weiß schreiben |
| Premium-Grün | #19e783 | Subpage-Variable; nicht mit CTA-Blau verwechseln |
| Haupttext | #1d1d1f | Basis |
| Subpage-Text | #101713 | Unterseiten |
| Sekundärtext | #6e6e73 | Auf passenden hellen Flächen |
| Hell | #ffffff / #f5f5f7 | Basisweiß / weiches Grau |
| Subpage-Fläche | #e8eeeb | Grünlich-silbriger Grund |
| Home-Hero-Betonung | #244a38 | Zweite Headline-Zeile |

Nicht jede Aktion im Original wurde blau migriert: z. B. manche Consent-Elemente nutzen Basisgrün. Für neue primäre Produktaktionen die dokumentierte blaue Rolle verwenden; nicht sämtliche Grünwerte global ersetzen.

## Typografie und Raum
Systemstack: `-apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Helvetica, Arial, sans-serif`. Keine separate SF-Pro-Datei wird mitgeliefert oder benötigt. Das tatsächliche Schriftbild hängt vom Betriebssystem ab.

Body: 100% / 1.5, Tracking −0.022em. Home-Hero auf großen Screens: `clamp(4.6rem,9.7vw,9.4rem)`, Gewicht 800, finale Zeilenhöhe .96 und Tracking −.035em; bis 640px `clamp(3rem,14vw,4rem)`, .98 / −.045em. Tablet-Zwischenwerte und Inline-Regeln der Zielseite beachten.

Unterseiten-Hero: Grundgröße `clamp(4.4rem,10vw,11rem)`, finale Desktop-Zeilenhöhe 1.02, Tracking −.032em. Kontakt, Angebote und Mobile haben eigene Overrides. Angebote hat bewusst einen kompakten Kopf, keinen Vollbild-Hero.

Inhaltsbreite bis 1360px. Premium-Abstände: `clamp(18px,2vw,26px)`, `clamp(30px,3.4vw,42px)`, `clamp(48px,5.5vw,68px)`. About-/Kontakt-Glasradius: `clamp(32px,3vw,46px)`; andere Karten 28/32px je Variante. Pillen: 9999px. Die älteren Basisradien 5/8/11/18px sind nicht die finalen Teamkarten-Radien.

## Material, Bild und Bewegung
Glas entsteht aus mehreren transparenten Verläufen, einem hellen Innenrand, grün-violetten Randschimmern und großen weichen Schatten. Original-Regeln kopieren, nicht durch eine deckende graue Karte ersetzen. Mobile reduziert Blur und Bewegungsaufwand.

Fotos nicht verzerren. Geräte auf Bühnen als transparente Cutouts, Produktkarten ggf. auf hellem Grund. Momo-Foto deckt die Karte mit `object-fit:cover`; den Gesichtsausschnitt der Originalregel beibehalten. Keine neuen Logoformen erfinden; die Website verwendet eine typografische Wortmarke und einen runden HP-Marker. Raster-Logoassets nicht als angebliche Vektormaster ausgeben.

Bewegung ist ergänzend. Basis-Easing `cubic-bezier(0.32,0.72,0,1)`. Keine Pflicht zu einem Intro für eine neue Section. Auf kleinen Screens normaler Lesefluss statt Desktop-Pinning. Bei Reduced Motion Inhalte sichtbar, ohne Scroll-Animationen. Touchziele mindestens 44px; sichtbarer Tastaturfokus.

## Inhaltsgrenzen aus den Projektunterlagen
Keine neuen Testimonial-/Review-/Prominenten-Proof-Sections. Keine Preise ohne bestätigte Angaben. Kein erfundener Bestand, keine monatlich zu pflegenden Angebotsversprechen. Keine unbestätigten Namen, Berufsrollen oder historischen Zahlen hinzufügen. Die Darstellung „Zweimal in Berlin“ bevorzugen; keine Nachbarschaft der zwei Geschäfte implizieren. Keine einsame Restkarte in einem Desktop-Grid; die bestehende asymmetrische Team-Zweierkomposition ist eine eigene belegte Variante.

## Geschäftsdaten (Quellstand, keine externe Aktualitätsprüfung)
- Marke: Handy Performance; Inhaber im Seitenmaterial: Momo, Mohammad Bakkar.
- Standorte: Potsdamer Str. 155 und 172, jeweils 10783 Berlin.
- E-Mail: info@handy-performance.de (mit Bindestrich).
- WhatsApp 155: +49 176 77770677; 172: +49 176 77775677.
- Instagram: @handy.performance; TikTok: @handy.performance.
- Öffnungszeiten im lokalen Footer: Mo–Sa 10:30–19:30; vor einer neuen Veröffentlichung bestätigen.

Zeitabhängige Angaben wie Follower, Lagerbestand, Gerätemodelle, Öffnungszeiten und Preise sind keine unveränderlichen Markenwerte.
