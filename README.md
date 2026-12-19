# EFA Departures für Home Assistant

Abfahrtsmonitor mit Verspätungsdaten für den ÖPNV auf Basis der **Elektronischen Fahrplanauskunft (EFA)**. Du wählst Haltestelle und Linien (inkl. Richtung) direkt in der Home-Assistant-Oberfläche; die Darstellung übernimmt die [Departures Card](https://github.com/alex-jung/ha-departures-card).

## Funktionen

- Einrichtung komplett über die UI: EFA-Auskunft wählen, Haltestelle suchen, Linien/Richtungen auswählen
- Echtzeitdaten: geplante und erwartete Abfahrt, Verspätung in Minuten, Ausfälle, Gleis/Steig
- Pro Linie und Richtung drei Sensoren (Abfahrt, erwartete Abfahrt, Verspätung) plus ein Diagnose-Sensor pro Haltestelle
- Linien, Aktualisierungsintervall und Anzahl Abfahrten lassen sich jederzeit über die Optionen ändern
- Überbrückt kurze Ausfälle der Auskunft bis zu 5 Minuten mit zwischengespeicherten Daten
- Eigene EFA-URL möglich, falls dein Verbund nicht in der Liste steht

## Installation (Home Assistant OS)

### 1. Repository auf GitHub veröffentlichen

1. Lege auf GitHub ein neues öffentliches Repository an, z. B. `ha-efa-departures`.
2. Lade den Inhalt dieses Ordners hoch.
3. Ersetze in `custom_components/efa_departures/manifest.json` die beiden Vorkommen von `YOUR-USER` durch deinen GitHub-Benutzernamen.

### 2. Integration über HACS installieren

1. In Home Assistant: **HACS → ⋮ → Benutzerdefinierte Repositories**
2. URL deines Repositories eintragen, Kategorie **Integration**, hinzufügen
3. „EFA Departures" suchen, herunterladen, Home Assistant neu starten

Alternativ ohne HACS: den Ordner `custom_components/efa_departures` nach `/config/custom_components/efa_departures` kopieren (z. B. mit dem Add-on „Samba share" oder „Studio Code Server") und neu starten.

### 3. Departures Card installieren

1. **HACS → ⋮ → Benutzerdefinierte Repositories**
2. `https://github.com/alex-jung/ha-departures-card`, Kategorie **Dashboard**
3. „Departures Card" herunterladen und die Seite neu laden

### 4. Haltestelle einrichten

**Einstellungen → Geräte & Dienste → Integration hinzufügen → „EFA Departures"**

1. EFA-Auskunft wählen (Standard: Deutschlandweit, efa.de) und einen Teil des Haltestellennamens eingeben
2. Haltestelle aus der Trefferliste wählen
3. Linien und Richtungen ankreuzen, die dich interessieren

Für jede weitere Haltestelle die Integration erneut hinzufügen.

### 5. Karte ins Dashboard einbauen

Die Sensoren heißen `sensor.<haltestelle>_<linie>_<richtung>`. Beispiel:

```yaml
type: custom:departures-card
title: Abfahrten
cardOrientation: vertical
departuresToShow: 6
layout:
  - icon
  - line
  - destination
  - time-diff
  - delay
entities:
  - entity: sensor.hauptbahnhof_10_ahlem
  - entity: sensor.hauptbahnhof_17_messe_ost
```

Die Karte lässt sich auch über den Karteneditor konfigurieren. Eine Karte kann Sensoren mehrerer Haltestellen mischen, die Abfahrten werden nach Zeit sortiert.

## Sensoren

| Sensor | Zustand | Bedeutung |
| --- | --- | --- |
| `<Haltestelle> <Linie> <Richtung>` | Zeitstempel | Geplante Abfahrt der nächsten nicht ausgefallenen Fahrt |
| `... expected departure` | Zeitstempel | Erwartete (Echtzeit-)Abfahrt, ohne Echtzeitdaten gleich der geplanten |
| `... delay` | Minuten | Verspätung der nächsten Fahrt, `unknown` ohne Echtzeitdaten |
| `<Haltestelle> Last update` | Zeitstempel | Letzte erfolgreiche Aktualisierung (Diagnose) |

Das Attribut `times` des Hauptsensors enthält die nächsten Abfahrten mit `planned`, `estimated`, `delay`, `cancelled`, `trip_id`, `head_sign`, `scheduled_track`, `track` und `alerts`. Genau diese Struktur liest die Departures Card.

## Unterstützte Auskünfte

Eingebaut sind efa.de (deutschlandweit), VRR, MoBY, VGN, MVV, VVS, VRN und die Braunschweiger Verkehrs-GmbH. Ob eine Auskunft Echtzeitdaten liefert, hängt vom jeweiligen Verbund ab. Wenn dein Verbund nicht dabei ist, wähle „Custom URL" und gib die Basis-URL ein (die Adresse vor `XML_DM_REQUEST`). Die Auskunft muss das JSON-Format `rapidJSON` unterstützen; die Einrichtung prüft das über `XML_SYSTEMINFO_REQUEST`.

## Entwicklung

```bash
pip install pytest-homeassistant-custom-component
pytest
```

Die Tests prüfen das Parsen der EFA-Antworten sowie Config Flow, Optionen und Sensoren gegen eine echte Home-Assistant-Testumgebung. Die EFA-Antworten darin sind selbst geschrieben und keine Aufzeichnungen einer echten Auskunft.

## Hinweis

Die Daten stammen von den jeweiligen EFA-Betreibern. Beachte deren Nutzungsbedingungen und halte das Abfragintervall moderat (Standard 60 Sekunden). Dieses Projekt ist nicht mit den Verkehrsunternehmen oder dem Autor der Departures Card verbunden.

## Lizenz

MIT
