# CAMF Issue 1.2 codec

Python 3.13, standard library only. The package encodes and decodes all 18 fields
of the 122-bit Common Alert Message Format, including all four specific-setting
alternatives, C1–C10, and D1–D36. Pytest is needed only for tests.

[verified] Reference: [EWSS CAMF, Issue 1.2, March 2026](https://www.gsc-europa.eu/sites/default/files/sites/all/files/EWSS-CAMF_in_force.pdf).
The implementation was checked against the supplied local copy of that issue.
Section references below refer to that document.

Source: Common Alert Message Format Specification. © European Union/Japan Cabinet Office, 2026

## API

```python
from datetime import UTC, datetime

from app.camf import Hazard, Instructions, decode, encode, from_track, to_bitstring

reference = datetime(2026, 11, 28, 12, tzinfo=UTC)
alert, ellipse_error_km = from_track(
    lat=51.4982,
    lon=31.2893,
    semi_major_km=20,
    semi_minor_km=8,
    azimuth_deg=200,
    onset_utc=reference,
    duration_min=120,
    reference_utc=reference,
    hazard=Hazard.CBRNE_AIR_STRIKE,
    instructions=Instructions(primary=3),
)
payload = encode(alert)
bits = to_bitstring(payload)
received = decode(payload, reference_utc=reference)
```

`CamfAlert` is an immutable dataclass with keyword-only arguments. Its required
fields are `latitude_deg`, `longitude_deg`, `semi_major_km`, `semi_minor_km`,
`azimuth_deg`, `onset_utc`, and `reference_utc`. Geometry uses degrees and
kilometres; axes are **semi-axis lengths**, so the example is a 40 × 16 km ellipse.
Angles use the CAMF convention, positive from East towards North. A compass
bearing must first be converted by the caller.

`encode(alert) -> bytes` quantises human geometry and onset. `decode(payload,
reference_utc) -> CamfAlert` returns the represented geometry, categorical duration,
instruction identifiers, and specific settings. It accepts either the byte form
or a 122-character binary string. `to_bitstring(payload) -> str` returns the 122
meaningful bits and also validates an existing bitstring.

`from_track(...) -> tuple[CamfAlert, float]` returns the **quantised** alert and a
conservative ellipse displacement bound in kilometres. The additional keyword-only
parameters are `simulation_message_type`, `country_code`, `severity`,
`library_type`, `library_version`, `instructions`, and `specific_settings`.
The default hazard is `Hazard.OTHER_TEST_ALERT`; severity and duration default to
Unknown when no more precise information is supplied. `duration_min` is required
but may be `None` for Unknown.

The dataclass uses `MessageType`, `Hazard`, `Severity`, `Duration`, `LibraryType`,
and `Week` enums for categorical values. Assigned integer values are also accepted
by the encoder. Country and provider identifiers are integers. Library versions
are human numbers **1–8**, encoded as **0–7**.

## Verified wire fields

[verified] Fields are concatenated in A1–A18 order. The table describes the wire
codes; B1 modifies the effective geometry as described below.

| Field / Python name | Bits | Range or meanings | Resolution | Section |
| --- | ---: | --- | --- | --- |
| A1 `message_type` | 2 | 0 Test, 1 Alert, 2 Update, 3 All Clear | Categorical | 3.1.1; Annex C.1 |
| A2 `country_code` | 9 | Assigned 0–248, 500 EU Organisations, 501 UN Organisations, 502 International; other codes Reserved; Ukraine 231 | Identifier | 3.1.2; Annex C.2 |
| A3 `provider_id` | 5 | 0–31, all Reserved in this issue | Identifier within A2 | 3.1.3; Annex C.3 |
| A4 `hazard` | 7 | 0 not used, 1–113 defined hazards, 114–127 reserved | Categorical | 3.2.1; Annex C.4 |
| A5 `severity` | 2 | 0 Unknown, 1 Moderate, 2 Severe, 3 Extreme | Categorical | 3.2.2; Annex C.5 |
| A6 onset week | 1 | 0 Current UTC week, 1 Next UTC week | Week | 3.3.1; Annex C.6 |
| A7 `onset_utc` within week | 14 | 0 not used, 1 Monday 00:00 through 10080 Sunday 23:59; 10081–16383 reserved | 1 minute | 3.3.1; Annex C.7 |
| A8 `duration` | 2 | 0 Unknown, 1 <6 h, 2 6≤h<12, 3 12≤h<24 | Interval | 3.3.2; Annex C.8 |
| A9 `library_type` | 1 | 0 International, 1 Country/Region | Categorical | 3.5.1; Annex C.9 |
| A10 `library_version` | 3 | Wire 0–7 represents version #1–#8 | Identifier | 3.5.2; Annex C.10 |
| A11 `instructions` | 10 | International: primary A 0–31 followed by secondary B 0–31; national: opaque 0–1023 | Two identifiers or national layout | 3.5.3; Annex C.11 |
| A12 `latitude_deg` | 16 | −90° through +90° | 180/65535° | 3.6.1; Annex C.12 |
| A13 `longitude_deg` | 17 | −180° through +180° | 360/131071° | 3.6.2; Annex C.13 |
| A14 `semi_major_km` | 5 | Lmin through 2500 km | Logarithmic, 32 values | 3.6.3; Annex C.14 |
| A15 `semi_minor_km` | 5 | Lmin through 2500 km | Logarithmic, 32 values | 3.6.4; Annex C.15 |
| A16 `azimuth_deg` | 6 | −90° through +87.1875° | 2.8125°; 180° symmetry | 3.6.5; Annex C.16 |
| A17 `specific_settings_type` | 2 | 0 B1, 1 B2, 2 B3, 3 B4 | Categorical | 3.7; Annex C.17 |
| A18 `specific_settings` | 15 | Interpreted according to A17 and, for B4, A4 | See below | 3.7.1–3.7.4; Annex C.18 |

## Representation and quantisation decisions

[decision] The 16-byte API representation places A1 first in the most significant
bits of byte zero, stores each field most significant bit first, and appends **six
zero bits** after A18. `to_bitstring` omits this padding. This byte wrapper is a
package convention; satellite encapsulation is outside the CAMF document.
Nonzero padding, wrong lengths, nonbinary strings, reserved country/hazard/time
codes, and nonzero reserved A18 bits raise `ValueError`. Assigned provider codes
are unavailable, so A3 is handled separately as simulation data.

[decision] Coordinates use nearest representable values, with positive half-step
ties rounded to the higher combined grid index. Axes, B2 offsets, and B3 factors
use the closest value in human units, choosing the lower wire code on a tie.
Periodic angles use the nearest orientation, choosing the lower code on a tie.
Invalid coordinates, nonfinite numbers, reversed semi-axes, and lengths outside
the selected mode's representable range are rejected rather than clipped.

[verified] With `R = 6378.137 km`, the WGS84 equatorial radius specified in §3.6.1:

```text
Lmin = R × π / (65535 × √2) = 0.2161998630848904 km
L(k) = Lmin × (2500 / Lmin) ** (k / 31),  k = 0…31
latitude(k)  = -90  + k × 180 / 65535
longitude(k) = -180 + k × 360 / 131071
azimuth(k)   = -90  + k × 180 / 64
```

Formulas are evaluated without rounding their intermediate values. The axis table
in Annex C is rounded to three decimal places. Using the rounded `0.216` as the
formula's Lmin would fail to reproduce that table.

[decision] `from_track` normalises any finite azimuth using the ellipse's 180°
symmetry. Thus `200°` becomes `20°`, then encodes as `19.6875°`. This is not a
conversion from compass bearings.

The returned error bound adds a WGS84 upper bound on centre displacement,
`max(abs(Δmajor), abs(Δminor))`, and
`2 × quantised_major × sin(abs(Δazimuth)/2)`. Centre displacement is bounded by a
meridian path followed by a parallel path, using the maximum WGS84 curvature
radius. The result bounds corresponding points of ellipses in a common local
Euclidean frame, including rotation; it is not just an error in axis lengths.
It does not describe the error of an arbitrary map projection or fit a polygon.
Nearest quantisation can shrink the target area, so containment is not guaranteed.

## Simulation provider decision

[decision] `from_track` always uses
`provider_id = SIMULATION_PROVIDER_PLACEHOLDER = 0` and defaults to `A1 = Test`.
Alert, Update, or All Clear require an explicit `simulation_message_type=`.
`CamfAlert.is_spec_compliant_provider` is always `False`: Annex C.3 reserves every
provider identifier, including zero. No code is assigned to this simulator.
**Real transmission needs a provider assignment by the relevant authority.**
Direct dataclass construction can represent any 5-bit provider identifier for
simulation or inspection; it does not establish an assignment.

## UTC onset and duration

[verified] §3.3.1 defines weeks in UTC, from Monday 00:00 through Sunday 23:59.
A7 is **one-based**: Monday 00:00 is code 1. Encoding computes A6/A7 from the
alert's `onset_utc` and `reference_utc`. Decoding requires the receiver's current
`reference_utc` to select its current or next UTC week. The same bytes decoded
with a reference one week later consequently resolve to an onset one week later.
The format alone cannot distinguish stale messages from a previous week.

[decision] Both datetimes must be timezone-aware. Other aware timezones are
converted to UTC before week calculations. Seconds and microseconds in onset
are floored to the minute; dates outside the current and next weeks are rejected.
`from_track` requires an onset. Low-level `CamfAlert(onset_utc=None, ...)` represents
the table's A7=0 not-used value, and `unused_onset_week` preserves A6 in that case.
That representation does not meet §3.3.1's operational requirement for a mandatory
onset. In an operational CAP conversion, the sender must substitute CAP Sent time
when onset is unavailable.

[decision] `from_track` maps nonnegative `duration_min` into Annex C.8's intervals:
`<360`, `360≤d<720`, `720≤d<1440`; `None` or `d≥1440` maps to Unknown. Negative and
nonfinite durations are rejected. Exact durations cannot be recovered from two
bits, so `decode` returns a `Duration` category rather than inventing a number of
minutes. §3.3.2 requires an All Clear for an event encoded with Unknown duration.

## Instructions and libraries

[verified] `Instructions(primary=..., secondary=...)` packs List A in A11 bits
0–4 and List B in bits 5–9. `INSTRUCTIONS_A`, `INSTRUCTIONS_B`, and `INSTRUCTIONS_C`
in `tables.py` contain the document's English instruction lists. Code zero is
the empty instruction described by the prose, although table rows call it
reserved. Reserved nonzero instructions are rejected. `primary_text` and
`secondary_text` expose the international entries, returning `None` for zero.

`SHELTER_INSTRUCTION` exposes **IC-A-04**, List A wire code **3**, with secondary
code zero: “Seek shelter in a building immediately. Stay under cover and stay
informed.” Source: §3.5.3 and Annex C.11. It is an instruction mapping, not a
provider or library-version assignment.

[decision] A national library uses `LibraryType.COUNTRY_REGION` and
`NationalInstructions(value)` to preserve all ten bits without assuming the
international 5+5 split. National libraries and translations are not supplied by
the document. `library_version=1` is the API's explicit initial selection, not a
claim about a deployed library's current version. The codec preserves all eight
version identifiers. Before displaying an instruction, an application must check
the selected library and its version against the installed library (§3.5.2).
Unavailable national libraries or mismatched versions must not be interpreted
using the international lists as a substitute.

## Specific settings

[verified] §3.7 provides no independent not-used A17 alternative. It explicitly
selects **B1 by default** when B2–B4 are not used. Select a mode using the named
`specific_settings=` parameter, passing one of the following dataclasses.

| A17 / dataclass | A18 contents, in order | Units / range | Section |
| --- | --- | --- | --- |
| 0 `RefinedEllipse()` | C1 3 bits, C2 3, C3 3, C4 3, reserved 3 | Refinements computed from the main geometry | 3.7.1 |
| 1 `HazardCentre(delta_latitude_deg, delta_longitude_deg)` | C5 7 bits, C6 7, reserved 1 | Offsets ±10°, step 0.15625°, **zero excluded** | 3.7.2 |
| 2 `SecondaryEllipse(shift_factor, scale_factor, bearing_deg, instruction)` | C7 2 bits, C8 3, C9 5, C10 5 | Shift 0–3 main-major lengths; scale 0.25–2 in steps of 0.25; relative bearing 0–348.75° in steps of 11.25°; List C instruction | 3.7.3 |
| 3 `HazardDetails(values)` | Hazard-dependent D fields, then reserved bits | Explicit table values keyed by D field number | 3.7.4 |

For B1, C1 and C2 add `i/8` of the respective coarse coordinate interval. The
coordinate grid is therefore eight times finer, approximately 38 m in latitude.
C3 and C4 **subtract** `i/8` of the gap to the previous coarse axis length, using
zero as the predecessor for axis code zero. The smallest B1 length is Lmin/8,
approximately 0.027025 km. A coordinate refinement must not exceed +90° latitude
or +180° longitude. Geometry in `CamfAlert` is always the final refined geometry;
applications do not need to manipulate refinement bits.

For B2, C5/C6 values are `-10 + k×20/128` for `k≤63` and
`-10 + (k+1)×20/128` for `k>63`. Thus codes 63 and 64 represent −0.15625° and
+0.15625°. A requested zero quantises to −0.15625° under the tie rule. The model
returns offsets and does not invent pole or antimeridian rules for the absolute
hazard position.

For B3, C7 is a shift along the main ellipse's semi-major axis (§3.7.3.1). C9 is
the secondary ellipse's relative bearing, positive East towards North. The codec
preserves these construction parameters; constructing or rendering the secondary
ellipse is a caller responsibility. C10=0 denotes the evacuation configuration
and requires international primary instruction **IC-A-03**, wire code 2.
Nonzero C10 uses List C. The main ellipse's instruction takes priority where
vigilance ellipses overlap (§3.7.3, Figures 9–10).

For B4, `DETAIL_FIELDS[number]` exposes the field name, bit width, human table
values indexed by wire code, and Annex C section. Reserved entries are `None`.
Descriptions are concise category labels; the complete associated advisory
prose remains in the source specification. D3 values are azimuths in degrees;
D4 values are factors of the main semi-major axis. Other fields use categorical
strings, including physical ranges and units where applicable. Every required D
field must be supplied; omission never silently means code zero.

```python
from app.camf import HazardDetails
from app.camf.tables import DETAIL_FIELDS

earthquake = HazardDetails({
    1: DETAIL_FIELDS[1].values[5],
    2: "5 strong",
    3: 90.0,
    4: 1.0,
})
same_earthquake = HazardDetails.from_codes({1: 5, 2: 4, 3: 4, 4: 3})
```

`HAZARD_DETAIL_LAYOUTS` covers every A4 hazard for which §3.7.4 defines B4.
It supplies D field order; widths come from `DETAIL_FIELDS`. There is no B4 layout
for an air strike, missile attack, or the general test hazard, so choosing B4 for
one of those hazards raises `ValueError`. Categorical values must be chosen
explicitly; physical measurements are not guessed into overlapping bins.

| Hazard(s) | D fields in wire order | Reserved bits |
| --- | --- | ---: |
| Earthquake | D1:4, D2:3, D3:4, D4:4 | 0 |
| Tsunami / tidal wave | D5:3 | 12 |
| Cold wave / heat wave | D6:4 | 11 |
| Hurricane | D7:3, D8:4, D9:3 | 5 |
| Typhoon | D36:3, D8:4, D9:3 | 5 |
| Tornado | D8:4, D9:3, D11:3 | 5 |
| Storm / thunderstorm | D8:4, D9:3, D10:3, D16:3 | 2 |
| Hail | D12:4 | 11 |
| Rainfall | D9:3, D13:4 | 8 |
| Snowfall | D14:5, D13:4 | 6 |
| Flood | D15:2 | 13 |
| Lightning | D16:3 | 12 |
| Wind chill / frost | D8:4, D6:4 | 7 |
| Derecho | D8:4, D9:3, D16:3, D11:3 | 2 |
| Fog | D17:3, D13:4 | 8 |
| Snow storm / blizzard | D13:4, D8:4 | 7 |
| Drought | D18:2 | 13 |
| Avalanche risk | D19:3 | 12 |
| Ash fall | D20:3 | 12 |
| Wind / wave / storm surge | D8:4, D5:3 | 8 |
| Geomagnetic / solar storm | D21:3 | 12 |
| Terrorism | D22:3 | 12 |
| Forest fire / risk of fire | D23:3 | 12 |
| Contaminated drinking water / marine pollution / river pollution | D24:3 | 12 |
| UV radiation | D25:4 | 11 |
| Risk of infection / pandemic | D26:5, D35:6 | 4 |
| Noise pollution | D27:4 | 11 |
| Air pollution | D28:3 | 12 |
| Gas / IT / power / emergency number / telephone line outage | D29:5 | 10 |
| Radiological / nuclear hazard / nuclear power station accident | D30:4 | 11 |
| Chemical hazard | D31:4 | 11 |
| Biological hazard | D32:2, D33:2 | 11 |
| Explosive hazard | D34:2 | 13 |

## Remaining ambiguities and cross-checks

* [verified] §3.6.2's prose says 16 bits for longitude, but its formula, integer
  range, field table, and the 122-bit layout use **17**. The codec uses 17.
* [verified] §3.3.2's prose table excludes exactly 6 and 12 hours. Annex C.8
  explicitly includes each in the next interval; the codec follows that table.
* [verified] A11/C10 tables label zero reserved while prose assigns empty or
  evacuation semantics. Those explicit prose semantics are implemented.
* [verified] Annex C.18.4 summary and diagram annotations contain inconsistent
  bit-count labels: noise and air pollution on p.82, and wind chill on p.87.
  The codec follows the actual bit offsets, §3.7.4, and individual D-field tables,
  which agree on D27=4 bits, D28=3 bits, and 7 reserved bits for wind chill.
* [verified] The diagrams on p.91 repeat the terrorism code `1100111` for forest
  fire and contaminated drinking water. Annex C.4 supplies their actual A4 codes
  **27** and **16**. These authoritative A4 assignments are used.
* [verified] Some physical category ranges overlap (D7, D12, D20, D26), or leave
  boundary gaps (D8, D13, D27). Their code/category mappings are preserved.
  An automatic measurement-to-category policy cannot be determined from this
  issue, so this API requires the category or explicit table code instead.
* [verified] The issue supplies no national instruction library, provider
  assignments, or deployed current library-version number. Those must come from
  the relevant authority. National instructions remain opaque and simulation
  provider compliance remains false.
* [decision] Rounding, the six-bit byte padding, and rejection of nonzero reserved
  bits are local codec policies, documented above. They are not added CAMF fields.

## Tests

```sh
uv run --with pytest pytest app/camf/tests
```

Tests include every assigned country and hazard code, every B1 axis/refinement,
all B2 offsets, every B3 geometry combination, every assigned and reserved D-field
code across all B4 layouts, library/instruction boundaries, UTC week rollover,
random valid alerts, quantisation bounds, the Chernihiv example, and the absence
of comments and docstrings. The specification's partial example vectors
(§3.3.1, §3.5.2, Figure 8) and all rounded axis table values are checked. The full
122-bit test vector is hand-constructed from the tables; the issue does not
provide a complete message test vector.
