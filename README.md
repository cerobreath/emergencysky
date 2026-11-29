<p align="center">
  <img src="docs/images/readme/logo-light.svg#gh-light-mode-only" width="300" alt="EmergencySky">
  <img src="docs/images/readme/logo-dark.svg#gh-dark-mode-only" width="300" alt="EmergencySky">
</p>

<h3 align="center">drone warnings for the people a drone is heading toward</h3>

<p align="center">
  Galileo EWSS · Galileo OSNMA · Copernicus Sentinel-1, Sentinel-3, GHSL · Telegram · Android
</p>

<p align="center">
  <a href="LICENSE#gh-light-mode-only"><img alt="Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-1A1914?style=for-the-badge&labelColor=1A1914"></a><a href="LICENSE#gh-dark-mode-only"><img alt="Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-E6DCC3?style=for-the-badge&labelColor=E6DCC3"></a>
  <a href="https://github.com/cerobreath/emergencysky/actions#gh-light-mode-only"><img alt="CI build status" src="https://img.shields.io/github/actions/workflow/status/cerobreath/emergencysky/ci.yml?style=for-the-badge&label=CI&labelColor=1A1914&color=1A1914"></a><a href="https://github.com/cerobreath/emergencysky/actions#gh-dark-mode-only"><img alt="CI build status" src="https://img.shields.io/github/actions/workflow/status/cerobreath/emergencysky/ci.yml?style=for-the-badge&label=CI&labelColor=E6DCC3&color=E6DCC3"></a>
  <a href="https://taikai.network/cassinihackathons/hackathons/space-for-peace-resilience#gh-light-mode-only"><img alt="CASSINI Hackathon 2026" src="https://img.shields.io/badge/CASSINI_Hackathon-2026-1A1914?style=for-the-badge&labelColor=1A1914"></a><a href="https://taikai.network/cassinihackathons/hackathons/space-for-peace-resilience#gh-dark-mode-only"><img alt="CASSINI Hackathon 2026" src="https://img.shields.io/badge/CASSINI_Hackathon-2026-E6DCC3?style=for-the-badge&labelColor=E6DCC3"></a>
</p>

<p align="center">
  <a href="#try-it-in-two-minutes"><b>Try the demo</b></a> ·
  <a href="#where-the-space-data-comes-in">Space data</a> ·
  <a href="#development">Contributing</a>
</p>

<p align="center">
  <img src="docs/images/readme/demo.gif" width="100%" alt="Two phones with the EmergencySky Telegram bot side by side. Both have shared their place. The phone whose place lies in the drone's path lights up with a warning: a Banderol is heading your way, about 0 to 2 minutes, with a map of the warning zone and the subscriber's position. The other phone stays quiet.">
</p>

<p align="center">
  <a href="https://www.youtube.com/watch?v=GyTjbRwG1tM"><b>▶ Watch the pitch video</b></a>
</p>

---

EmergencySky warns the people a drone is actually heading toward, and nobody else. It tracks every target reported in public monitoring channels and sends you a warning only when a target's predicted path crosses your location. The same warning is encoded as a 122-bit Galileo EWSS message, so it could be delivered from orbit when the mobile network is down.

It is a prototype built for the [CASSINI Hackathon 2026](https://taikai.network/cassinihackathons/hackathons/space-for-peace-resilience) under Challenge #2, space-enabled crisis response and civil resilience. It does not replace the official air-raid alert, and every message says so.

## Why

From 1 January to 7 September 2026, some part of Chernihiv oblast was under an official air-raid alert 68% of the time: 1,223 alerts, half of them longer than an hour and a half. An alert that covers a whole oblast for hours teaches people to ignore it. The people in the path of a particular drone get the same signal as everyone 80 km away from it.

The information to do better already exists: volunteer monitoring channels report where each target is every few minutes. What is missing is a decision for one address, with an honest error margin, that still arrives when the mobile network is down.

## What it does

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/pipeline-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/images/readme/pipeline-light.svg">
    <img src="docs/images/readme/pipeline-light.svg" alt="How a warning is made: sources, parse and track, warning zone, per address with GHSL people counts. From there the warning goes to the Telegram bot, the Android app with OSNMA, and a simulated Galileo EWSS message. After an explosion, a Copernicus confirmation card from Sentinel-1 and Sentinel-3 goes to the bot" width="880">
  </picture>
</p>

1. A Telegram user session reads the channels and chats you configure. Rules parse each message into places, target types, counts and courses; an LLM parser is optional.
2. Observations from several sources merge into tracks with a position, heading, speed and type. Sources carry weights, and a residents' chat counts as weaker, dependent evidence.
3. Each track gets a warning ellipse along its course for the next 15 minutes. The ellipse is scaled by adaptive conformal inference so that it holds the next observed position in a target share of cases: 90% target, 90.1% measured on 593 historical track points ([`aci_ellipse.json`](app/threatmap/data/aci_ellipse.json)).
4. A subscriber is warned when their location is inside the ellipse and the estimated time of arrival is short enough for the sensitivity they chose. The message gives the threat type, an ETA range and the number of people inside the zone from the Copernicus GHSL population grid.
5. The Telegram bot sends one loud warning per track and then edits it silently as the target moves, ending with an all-clear for that place. The Android app gets the same zones from a JSON feed and decides on the phone, so the server never learns where the user is.
6. After a reported explosion, Sentinel-1 radar change and Sentinel-3 fire detections around the site are checked on the next passes. The result arrives as a separate quiet card, labelled as unconfirmed until there is evidence.

## Where the space data comes in

| Programme | Service or product | What EmergencySky does with it | Code |
|---|---|---|---|
| Galileo | EWSS, Common Alert Message Format Issue 1.2 | Encodes every warning ellipse, hazard, severity, onset and instructions into the 122-bit CAMF payload and decodes it back | [`app/camf`](app/camf) |
| Galileo | OSNMA navigation message authentication | Verifies signed Galileo I/NAV data on the phone and treats failing tags as evidence of spoofing | [`app/android/.../osnma`](app/android/app/src/main/java/ua/emergencysky/alerts/osnma) |
| Copernicus | Sentinel-1 SAR | Post-strike change check (pixel-wise t-test on backscatter) at the reported site | [`confirmation.py`](app/threatmap/src/threatmap/confirmation.py) |
| Copernicus | Sentinel-3 SLSTR fire radiative power | Post-strike fire check within 12 hours of the event | [`confirmation.py`](app/threatmap/src/threatmap/confirmation.py) |
| Copernicus | GHSL GHS-POP 2025 | People inside each warning zone, on a 1 km grid | [`population.py`](app/threatmap/src/threatmap/population.py) |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/camf-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/images/readme/camf-light.svg">
    <img src="docs/images/readme/camf-light.svg" width="880" alt="The synthetic raid's warning as 122 bits of the Galileo EWSS Common Alert Message Format, Issue 1.2, in its 18 fields. Brackets mark the hazard, onset, instructions, latitude, longitude and the ellipse fields.">
  </picture>
</p>

Galileo EWSS is not broadcasting operational alerts yet, so satellite delivery is simulated: the bot shows the exact bit string a receiver would get and the decoded result next to it.

## Try it in two minutes

The repository ships a synthetic raid: a drone flying from the north into Chernihiv, two monitoring channels and a residents' chat. Nothing in it is real. Replaying it needs Python 3.12 or newer and no accounts.

```bash
git clone https://github.com/cerobreath/emergencysky.git
cd emergencysky/app/threatmap
python3 -m venv .venv && .venv/bin/pip install -e .
SOURCE_KINDS=alpha=channel,bravo=channel,citychat=city_chat \
  .venv/bin/threatmap demo --exports examples/synthetic-raid \
  --start "2030-01-16 12:15" --end "2030-01-16 12:55" --speed 1000 \
  --fake-subscriber 51.4941,31.2943,sensitive
```

It prints every message a subscriber in the city centre would receive, in Ukrainian, as the raid unfolds:

```text
[subscriber 1 · send_photo]
🔴 Шахед у твій бік, ≈9–18 хв. В укриття.
ти в зоні загрози · ризик місцевості низький · ≈334 900 людей у зоні
12:15 · за даними моніторингових каналів; не замінює офіційну тривогу
...
Demo: 9 source messages; 2 warnings; 5 edits; 1 confirmations.
```

The last warning map is saved to `var/demo-alert.png`. Add `--feed-port 8787` to serve the same zones to the Android app.

## Run it on your own sources

Copy [`.env.example`](app/threatmap/.env.example) to `app/threatmap/.env` and fill it in. The bot needs a token from `@BotFather`. Reading channels needs a Telegram API ID and hash, a user session that `scripts/tg_login.py` creates through a QR code in the browser, and the `live` extra: `.venv/bin/pip install -e '.[live]'`.

```ini
SOURCES=alpha=@your_monitoring_channel,citychat=@your_city_chat
SOURCE_KINDS=alpha=channel,citychat=city_chat
SOURCE_WEIGHTS=alpha=0.75
ALERTS_ENABLED=1
```

`SOURCE_KINDS` says how much to trust each source and how to read it:

| Kind | Meaning |
|---|---|
| `channel` | A moderated monitoring channel. Its positions place targets and its "clear" closes them. |
| `group` | A crowd group. It can add positions but cannot raise a threat to the city on its own. |
| `city_chat` | A residents' chat of the protected city. An "explosion" with no place means the city; it is never counted as an independent source. |
| `news` | A local news channel, used only to label past explosions for learning. |

Then run `.venv/bin/threatmap run`, or `docker compose up -d bot` from [`infra/bot`](infra/bot). With `ALERTS_ENABLED=0` everything runs in shadow mode and nothing is sent.

> [!IMPORTANT]
> The gazetteer, hromada boundaries and population grid cover Chernihiv oblast. Another region needs its own `gazetteer.csv`, boundaries and GHSL extract in `app/threatmap/data`; [`tools/population_grid.py`](app/threatmap/tools/population_grid.py) builds the population grid from the public GHSL tile.

## Limitations

- Monitoring channels report places, not coordinates. A position can be off by up to 10 km, and the ellipse is calibrated for that, which makes it large: in the synthetic raid the zone around Chernihiv holds about 335,000 people.
- Many warned targets are shot down before they arrive. A warning means "a target is heading your way", not "you will be hit".
- The model has been replayed on archived channel data, not run with real subscribers. How often warnings fire with no explosion afterwards has not been measured.
- Galileo EWSS delivery is simulated. The CAMF codec follows the published specification, but no receiver has decoded our messages from a satellite.
- Phones decode Galileo I/NAV pages only some of the time, so OSNMA is an occasional confirmation, not a continuous check. It authenticates navigation data, not the ranging signal, so a delayed relay of genuine signals passes it. The OSNMA path has passed the official test vectors but has not been tested end to end on a phone outdoors.
- The real Sentinel-1 and Sentinel-3 checks call an external screening command (`FIREPOINT_EO_BIN`) with a Copernicus Data Space account. Without it the confirmation card stays "pending review".

## Repository

| Path | What it is |
|---|---|
| [`app/threatmap`](app/threatmap) | The warning service: Telegram reading, parsing, tracking, warning ellipse, per-address targeting, bot, zone feed, self-learning. Python. |
| [`app/camf`](app/camf) | Galileo EWSS Common Alert Message Format codec, standard library only, with 2,088 tests. |
| [`app/android`](app/android) | Android client: polls the zone feed, decides on the phone, checks GNSS for jamming and spoofing, verifies Galileo OSNMA. Kotlin. |
| [`infra/bot`](infra/bot) | Docker Compose for the bot and the replay demo. |
| [`docs/brand`](docs/brand) | Logo, mark and cover in day and night variants. |

## Team

| | Role |
|---|---|
| Bogdan Nahornyy | Coordinator. Author of threatmap; backend, infrastructure, Copernicus screening |
| Denys Lysenok | Warning model, bot, CAMF codec, data, frontend and design |
| Andrii Savenko | Android app, GNSS jamming and spoofing detection, Galileo OSNMA |
| Mariia Chornonoh | Business model and pitch |

## Development

```bash
cd app/threatmap && .venv/bin/pip install -e ".[model]" pytest && .venv/bin/python -m pytest -q
cd ../camf && ../threatmap/.venv/bin/python -m pytest -q
cd ../android && ./gradlew :app:testDebugUnitTest
```

Tests never touch the network: a fixture refuses every socket connection.

## Data and attributions

- Confirmation cards built from Sentinel-1 and Sentinel-3 contain modified Copernicus Sentinel data.
- Population: Schiavina, M., Freire, S., Carioli, A., MacManus, K. GHS-POP R2023A, European Commission, Joint Research Centre.
- CAMF: Common Alert Message Format Specification, Issue 1.2. © European Union / Japan Cabinet Office, 2026.
- The OSNMA verifier is a Kotlin port of [galileo-osnma](https://github.com/daniestevez/galileo-osnma) by Daniel Estévez, Apache-2.0; see its [NOTICE](app/android/app/src/main/java/ua/emergencysky/alerts/osnma/NOTICE.md).
- Administrative boundaries: OCHA COD-AB Ukraine. Map tiles: Esri, HERE, Garmin, © OpenStreetMap contributors.

## License

[Apache License 2.0](LICENSE). © 2026 the EmergencySky authors.
