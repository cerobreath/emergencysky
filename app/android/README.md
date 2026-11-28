# Emergency Sky for Android

Android client for the threatmap address warnings, so alerts no longer depend on Telegram. It also checks whether the phone's own GNSS position can be trusted before it uses that position for an alarm.

Weekend work, started 2026-11-28. Pre-weekend groundwork it builds on: the threatmap bot, its address targeting (`app/threatmap/src/threatmap/targeting.py`, `risk.py`) and the GNSS research in `~/gnss-research/investigation.md` (summarised in the intel record for this app).

## How it works

```mermaid
flowchart LR
  TM[threatmap<br/>TargetedDelivery] -->|every 5 s| FEED[ZoneFeed<br/>GET /v1/zones]
  FEED -->|poll 10 s, ETag| APP[GuardService]
  GNSS[GnssStatus + raw measurements<br/>AGC, C/N0, fixes, network fix] --> DET[IntegrityDetector]
  DET --> POL[resolveAlertLocation]
  MAN[place picked on the map<br/>or a hromada] --> POL
  POL --> EVAL[ellipse + ETA tier<br/>same rules as the bot]
  APP --> EVAL --> ALARM[alarm notification]
  POL -->|interference, no place| WARN[silent warning:<br/>pick your place]
```

- **Server.** `threatmap` publishes every active warning zone (`app/threatmap/src/threatmap/feed.py`): threat type, last position, speed, heading and the conformal-scaled ellipse. The phone downloads all zones and tests its own position locally, so the server never learns where a user is. In shadow mode (`ALERTS_ENABLED=0`) the feed is empty.
- **Phone.** `zones/ZoneRisk.kt` ports `ellipse_contains`, `address_eta` and the `sensitive` (ETA ≤ 30 min) and `standard` (≤ 15 min) tiers from `risk.py`, including the policy's ETA scale. `zones/AlarmBook.kt` mirrors the bot's message life cycle: one loud alarm per track, silent revisions, a silent "відбій" when the zone leaves the place or the track ends, never a second alarm for an ended track. `ZoneContractTest` checks the Kotlin port against numbers produced by the Python code.

## GNSS integrity

`integrity/IntegrityDetector.kt` is plain Kotlin with no Android dependency and is unit-tested. It reports one of `OK`, `NO_FIX`, `JAMMED`, `SPOOFED`, `UNKNOWN` with the indicators behind it.

| Indicator | Kind | Rule | Basis |
|---|---|---|---|
| `AGC_CN0_DROP` | jamming | per constellation and band, one epoch per `GnssMeasurementsEvent`: the mean of the last 10 epochs falls more than 20 % below the mean of the 50 before, for both AGC and C/N0 (average of the 3 strongest signals). AGC is normalised so the band's first sample reads 20 dB. A band's C/N0 series only grows while it has signals, so losing every signal is not a C/N0 drop. Checks start after 15 epochs; a gap of more than 10 s between epochs restarts the windows | GnssLogger Spoof/Jam rule, constants from the team's notes on the app |
| `CN0_RISE_AGC_DROP` | spoofing | same windows, AGC falls more than 20 % while C/N0 rises more than 20 % | GnssLogger Spoof/Jam rule |
| `AGC_BELOW_BASELINE` | jamming | AGC ≥ 6 dB below this phone's learned clean level for the band, and C/N0 < 30 dB-Hz | ours: covers jamming that is already on when the app starts, which the change rule cannot see |
| `TIME_MISMATCH` | spoofing | under open sky (at least 1 GPS and 2 satellites in all at ≥ 30° elevation and ≥ 27 dB-Hz, seen within 2 s of the fix), GNSS time differs from network time by more than 1 s (NTP clock, API 33+) or 10 s (auto time), 3 fixes in a row | GnssLogger Spoof/Jam rule; the 3-fix confirmation and the auto-time fallback are ours |
| `POSITION_JUMP` | spoofing | fix moves away from the last trusted fix faster than 100 m/s; cleared when a fix comes back within 2 km + 50 m/s × elapsed time, or after 30 s of agreement with the network location | ours |
| `NETWORK_MISMATCH` | spoofing | fix more than max(15 km, 3 × summed accuracies) from the cell/Wi-Fi location for 10 s | GNSSAlarm (Miralles et al.) |
| `MOCK_LOCATION` | spoofing | `Location.isMock()` | Android API |
| `UNIFORM_CN0` + `STRONG_CN0` | spoofing if both hold 10 s | ≥ 8 used signals over ≥ 40° of elevation with C/N0 standard deviation < 1.5 dB, and ≥ 3 signals at ≥ 55 dB-Hz | ours, supporting only |

A jamming or spoofing state holds until the evidence clears: for the AGC rules, until AGC is back near its pre-onset level for 20 s. GnssLogger instead keeps a failed check until the user resets it. Losing the fix indoors raises the gain instead of lowering it, so it stays `NO_FIX` and does not raise a warning. Without AGC (many phones before Android 13, and some after) jamming cannot be told apart from a lost fix; the app says so on screen.

All thresholds are in `integrity/Thresholds.kt`. The GnssLogger rules use GnssLogger's constants; `AGC_BELOW_BASELINE`, `POSITION_JUMP`, `NETWORK_MISMATCH` and the supporting C/N0 rules use ours, which are not yet calibrated on real phones. Chernihiv jamming episodes are the obvious calibration set.

### Galileo OSNMA

OSNMA (Open Service Navigation Message Authentication) is free for all users; it signs the Galileo navigation data so a receiver can tell genuine ephemeris and clock data from forged data. No Android release or phone chipset exposes it, so the app does it itself:

- `osnma/` is a Kotlin port of [galileo-osnma](https://github.com/daniestevez/galileo-osnma) (Apache-2.0, see `osnma/NOTICE.md`): DSM-KROOT/PKR, Merkle tree, TESLA chain, MACK, MACSEQ and tag checks, P-256 and P-521, HMAC-SHA-256 and CMAC-AES, SHA-256 and SHA3-256. It passes the official GSC test vectors: configuration 1 verifies 12,532 tags with 0 failures, configuration 2 verifies 10,582 with 0 failures, and the chain renewal, chain revocation, new public key, public key revocation and alert scenarios behave as upstream expects. Flipping one navigation bit of one satellite fails exactly that satellite's tags.
- `osnma/OsnmaKeys.kt` embeds the operational Merkle tree root (`832E15ED…F04E`, the one OSNMAlib uses for its live Galmon and Septentrio runs) and public key ID 2 (applicable since 2025-12-10), checked against the root with its Merkle proof. Later keys arrive in the signal (DSM-PKR) and are checked against the same root.
- `gnss/GnssMonitor.kt` receives `GnssNavigationMessage` `TYPE_GAL_I` pages, `gnss/GalileoOsnmaFeeder.kt` splits the 228-bit Android page into the 128-bit word and the 40-bit OSNMA field, drops pages that fail parity, alert pages and dummy words, and feeds the rest.
- The page time comes from the GNSS clock (`GnssClock` full bias): GST week = GPS week − 1024, and an E1-B page starts at an odd second, so a page delivered less than 2 s after it ends belongs to the odd second 2–4 s earlier (`gnss/GalileoTime.kt`). TESLA is only secure if the receiver time is independently right, so pages are used only while GNSS time agrees with network time (1 s on the NTP clock, 10 s on auto time) within the last minute.
- `integrity/OsnmaEvidence.kt` turns the results into: authenticated satellites, coverage (share of the last 30 subframes with a newly verified tag), and the spoofing indicator `OSNMA_TAG_FAILURE`, raised when failed tags outnumber verified ones over 10 minutes, but only after this phone has verified at least one tag, so a timing or decoding problem on a phone that never worked cannot fake a spoofing alarm.
- Settings → "Перевірка Galileo OSNMA" (on by default) registers the navigation message callback and requests full GNSS tracking (`GnssMeasurementRequest.setFullTracking`, Android 12+), which costs battery.

Limits: phones decode I/NAV pages intermittently (under 10 % of the time on most phones per GPS Solutions, Nov 2025), so OSNMA is an occasional confirmation, not a continuous check. OSNMA authenticates data, not the ranging signal: a relay that rebroadcasts genuine signals with a delay passes it. Android does not say whether a `TYPE_GAL_I` page came from E1-B or E5b-I; the app treats every page as E1-B, which matches the E1 + E5a phones we target. Not yet tested on a phone.

## Which place is used for alarms

`location/AlertLocation.kt`:

| GNSS state | Place picked by the user | Place used | Alarm | Warning |
|---|---|---|---|---|
| `OK` | any | current GNSS fix | yes | none |
| `JAMMED` or `SPOOFED` | yes | the picked place | yes | in the app: "тривоги за обраним місцем" |
| `JAMMED` or `SPOOFED` | no | the Wi-Fi/cell position, if it is at most 5 min old and within 5 km accuracy | yes | in the app: "тривоги за Wi-Fi і вишками" |
| `JAMMED` or `SPOOFED` | no, and no usable Wi-Fi/cell position | none | **no** | silent notification "тривоги на паузі" with "Обрати на мапі" and "Я там же" (re-use the last trusted fix) |
| `NO_FIX`, `UNKNOWN` | any | the newest of the picked place, the last trusted fix and a usable Wi-Fi/cell position | yes | only if none exists |

The Wi-Fi/cell position is Android's `network` provider (requested every 30 s). It does not use satellites, so GNSS jamming and spoofing do not move it; it needs visible Wi-Fi networks or cell towers and Google's location service, and it is only as good as its accuracy (tens of metres with Wi-Fi, up to kilometres with cell towers only). Faking it takes fake Wi-Fi access points or a fake base station nearby.

The place can be picked on an OpenStreetMap map (MapLibre) or, without map tiles, from the list of 57 Chernihiv oblast hromadas (centroids, same list as the bot).

## Build and run

Toolchain installed for this machine: JDK 21 in `~/.local/toolchains/jdk-21`, Android SDK in `~/android-sdk` (platform 37.2, AndroidX 1.19 needs it).

```bash
cd app/android
export JAVA_HOME=~/.local/toolchains/jdk-21
./gradlew :app:testDebugUnitTest      # detector, zones, alarm book, location policy, OSNMA
./gradlew :app:assembleDebug          # app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

`local.properties` (ignored) points at the SDK. The full OSNMA test-vector runs need the GSC vectors in `app/android/build/osnma-test-vectors/` (copy `tests/icd_test_vectors/*` from OSNMAlib there); without them those tests are skipped and only the committed four-subframe fixture runs. Debug builds allow plain HTTP for a LAN demo server; release builds allow HTTPS only.

### Demo against a replayed raid

```bash
cd app/threatmap
env -u BOT_TOKEN SOURCE_KINDS=alpha=channel,bravo=channel,citychat=city_chat .venv/bin/threatmap demo --exports examples/synthetic-raid --start "2030-01-16 12:15" --end "2030-01-16 12:55" --speed 1 --feed-port 8787
```

Enter `http://<computer-ip>:8787` as the server address in the app. On WSL2 the phone cannot reach the WSL address directly: use mirrored networking or a `netsh interface portproxy` rule on Windows. Live mode serves the same feed when `FEED_PORT` is set.

## Feed contract

`GET /v1/zones` returns `application/json` with an `ETag`; `If-None-Match` gives `304`.

```json
{
  "schema": "emergencysky.zones.v1",
  "generated_utc": "2026-11-28T12:34:56Z",
  "eta_scale": {"sensitive": 1.0, "standard": 1.0},
  "zones": [{
    "warning_id": "warning:7", "track_id": 7, "updated_utc": "2026-11-28T12:34:56Z",
    "threat": "Шахед", "position": {"latitude_deg": 51.7, "longitude_deg": 31.3},
    "speed_kmh": 180.0, "heading_deg": 180.0, "horizon_min": 15,
    "ellipse": {"latitude_deg": 51.4977, "longitude_deg": 31.3, "semi_major_km": 53.28, "semi_minor_km": 48.12, "bearing_deg": 270.0}
  }]
}
```

A change that breaks this shape needs a new `schema` value; the app rejects schemas it does not know.

## Not done yet

- Thresholds calibrated on real jamming and spoofing logs; a GNSS feature log to collect them.
- OSNMA on real phones: measure how often each phone delivers I/NAV pages and how much battery full tracking costs.
- Push delivery: the app polls every 10 s from a foreground service, which costs battery and needs the network.
- The `direct` tier (needs the H3 prior on the phone), quiet hours, restart after reboot.
- The feed is not exposed in the cluster: the Helm chart has no port or ingress, and a public feed needs HTTPS.
