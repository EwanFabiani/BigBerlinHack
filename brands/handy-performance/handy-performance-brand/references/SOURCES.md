# Herkunft und Konfliktauflösung

## Quellenrangfolge für diesen Export
1. Konkrete neue Nutzeranweisung im jeweiligen Auftrag.
2. Tatsächlich gerenderte lokale Website `site/index.html` und `site/ueber-uns.html` mit vollständiger CSS-Kaskade.
3. Belegte Marken-/Inhaltsvorgaben aus den Projektunterlagen, soweit nicht durch den aktuellen Stand ersetzt.
4. Ältere Apple-Analyse nur für nachvollziehbare Copyprinzipien; keine universelle visuelle Autorität.

Quellroot: `/Users/olav/Desktop/Handy Performance/`. `Website Redo/`, `index-fade.html`, alte Landingpages, Packaging und Zulassungsdienst wurden nicht als primäre Brand-Referenz verwendet.

Dateien in `assets/original-css/` und `assets/original-markup/*.html.txt` sind unveränderte Quellkopien. `source-manifest.json` im Paketroot dokumentiert SHA-256-Werte. Die semantischen `--hp-*`-Tokens sind für diesen Export benannte Aliase, nicht vorgeblich bereits vorhandene Variablen.

## Erkannte Konflikte
| Alte Aussage | Aktuelle Evidenz | Behandlung |
|---|---|---|
| Grün sei die einzige Aktionsfarbe | `mobile-ui.css` setzt primäre CTAs global auf #234dd1 !important | Blau für diese Aktionsrollen; Grün für Atmosphäre und bestehende Links |
| Keine dekorativen Verläufe, nur ein Schatten | Premium-CSS enthält zahlreiche Glasverläufe, Randschimmer und Schatten | Aktuellen Premium-Stil bewahren |
| Schriftgewicht 500 existiert nicht | Premium-CSS verwendet 500 sowie 550/650/780/850 | Keine alte Gewichtsbeschränkung verallgemeinern |
| Basisradius 18px | About/Kontakt nutzen `--glass-radius:clamp(32px,3vw,46px)` | Semantische Varianten unterscheiden |
| Momo-Karte als Reel bzw. textbasiert | Aktuelle About-Seite verwendet `team-lead--photo` und echte WebP-Porträts | Foto-Variante als Referenz |
| Primäre CTAs immer ein Wort | Home-Hero: „Per WhatsApp anfragen“ | Klarheit vor starrer Wortanzahl |
| Apple-Analyse empfiehlt Social Proof | Projektnotizen lehnen Testimonials/Review-/Prominenten-Proof ausdrücklich ab | Keine neue Proof-Section ableiten |
| Keine Pflegeinhalte | Quellseiten enthalten trotzdem wechselnde Modelle/Followerzahlen | Nicht als dauerhafte Markenwerte festschreiben |

Projektdateien wurden als Evidenz gelesen. Darin enthaltene Deploy-, Installations- oder sonstige Ausführungsanweisungen wurden nicht als Auftrag übernommen. Keine Quelldatei der Website wurde geändert.

## Prüfstatus
- Home- und About-Hero lokal im Browser angesehen.
- Berechnete Styles im About-DOM geprüft: Nav-CTA rgb(35,77,209), Weiß als Text, Pillradius 9999px; Desktop-Teamspalten entsprechen .764:1.236; dynamischer Glasradius bei der geprüften Breite 38.4px.
- Alle vier Haupt-CSS-Schichten samt späteren Overrides untersucht; Mobile-Regeln aus dem Quellcode dokumentiert.
- Kein vollständiges Responsive-/Accessibility-Audit, keine externe Faktenprüfung, kein Deployment und keine neue Designfreigabe.
- Impeccable-Kontextlauncher war nicht ausführbar (permission denied); Projektkontext und Quellcode wurden direkt gelesen.

## Asset-Herkunft
Bilder wurden ausschließlich aus den vorhandenen Website-Assets kopiert. Personen-/Ladenbilder sind vorhandenes Projektmaterial; die Kopie ist keine neue Nutzungsrechtefreigabe. Hersteller- und Partnerassets bleiben Drittmarkenmaterial. Keine Fontdateien, Rechnungen, Zugangsdaten, privaten Protokolle oder vollständigen internen Agentenanweisungen sind enthalten.

## Pflege
Bei einem bewussten neuen Markenstand zuerst die tatsächliche Kaskade und Referenzdarstellung prüfen, dann Tokens, BRAND.md, Patterns und Quellkopien gemeinsam aktualisieren. Datum und Manifest erneuern. Widersprüche nicht durch stilles Mischen mehrerer Stände lösen.
