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
  <a href="#quick-start"><b>Run the demo</b></a> ·
  <a href="#contributing">Contributing</a>
</p>

<p align="center">
  <img src="docs/images/readme/demo.gif" width="100%" alt="Two phones with the EmergencySky Telegram bot side by side. Both have shared their place. The phone whose place lies in the drone's path lights up with a warning: a Banderol is heading your way, about 0 to 2 minutes, with a map of the warning zone and the subscriber's position. The other phone stays quiet.">
</p>

<p align="center">
  <a href="https://www.youtube.com/watch?v=GyTjbRwG1tM"><b>▶ Watch the pitch video</b></a>
</p>

---

EmergencySky warns the people a drone is actually heading toward, and nobody else. It tracks targets reported in public monitoring channels and sends a warning only when a target's predicted path crosses your location. The same warning is encoded as a 122-bit Galileo EWSS message, so it could come from orbit when the mobile network is down. Built for the [CASSINI Hackathon 2026](https://taikai.network/cassinihackathons/hackathons/space-for-peace-resilience), Challenge #2. It does not replace the official air-raid alert, and every message says so.

## Features

- Each target gets a warning ellipse along its course, calibrated to hold its next position in 90% of cases (90.1% measured on 593 historical track points).
- Every warning is also a Galileo EWSS message in the Common Alert Message Format. Delivery is simulated until EWSS starts broadcasting.
- The Android app checks Galileo OSNMA and looks for GNSS jamming and spoofing. It decides on the phone, so the server never learns where you are.
- Copernicus GHSL counts the people inside each zone, and Sentinel-1 and Sentinel-3 check the site after a reported explosion.
- Open source under Apache-2.0. The demo runs on a synthetic raid, and nothing in it is real.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/pipeline-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/images/readme/pipeline-light.svg">
    <img src="docs/images/readme/pipeline-light.svg" width="880" alt="How a warning is made. Sources are parsed into tracks, tracks become warning zones, and each address is checked with GHSL people counts. The warning goes to the Telegram bot, to the Android app with OSNMA and into a simulated Galileo EWSS message. After an explosion, a Copernicus confirmation card from Sentinel-1 and Sentinel-3 goes to the bot.">
  </picture>
</p>

## Quick start

You need Python 3.12 or newer and no accounts.

```bash
cd app/threatmap
python3 -m venv .venv && .venv/bin/pip install -e .
SOURCE_KINDS=alpha=channel,bravo=channel,citychat=city_chat \
  .venv/bin/threatmap demo --exports examples/synthetic-raid \
  --start "2030-01-16 12:15" --end "2030-01-16 12:55" --speed 1000 \
  --fake-subscriber 51.4941,31.2943,sensitive
```

It prints every message a subscriber in the city centre would receive, in Ukrainian, and saves the last map to `var/demo-alert.png`. To run it on your own channels, fill in [`.env.example`](app/threatmap/.env.example) and start `threatmap run`, or `docker compose up -d bot` from [`infra/bot`](infra/bot).

## Contributing

```bash
cd app/threatmap && .venv/bin/pip install -e ".[model]" pytest && .venv/bin/python -m pytest -q
cd ../camf && ../threatmap/.venv/bin/python -m pytest -q
cd ../android && ./gradlew :app:testDebugUnitTest
```

---

<sub>Apache-2.0 · Copyright 2026 Bogdan Nahornyy, Denys Lysenok, Andrii Savenko, Mariia Chornonoh · Contains modified Copernicus Sentinel data · GHS-POP R2023A © European Commission, JRC · CAMF Issue 1.2 © European Union / Japan Cabinet Office · Boundaries by OCHA COD-AB and OpenStreetMap contributors · Map tiles by Esri, HERE, Garmin · [Third-party notices](NOTICE)</sub>
