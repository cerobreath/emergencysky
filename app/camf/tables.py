from dataclasses import dataclass
from enum import IntEnum
from math import pi, sqrt


class MessageType(IntEnum):
    TEST = 0
    ALERT = 1
    UPDATE = 2
    ALL_CLEAR = 3


class Severity(IntEnum):
    UNKNOWN = 0
    MODERATE = 1
    SEVERE = 2
    EXTREME = 3


class Duration(IntEnum):
    UNKNOWN = 0
    UNDER_6_HOURS = 1
    FROM_6_TO_12_HOURS = 2
    FROM_12_TO_24_HOURS = 3


class LibraryType(IntEnum):
    INTERNATIONAL = 0
    COUNTRY_REGION = 1


class SpecificSettingsType(IntEnum):
    REFINED_ELLIPSE = 0
    HAZARD_CENTRE = 1
    SECONDARY_ELLIPSE = 2
    HAZARD_DETAILS = 3


class Week(IntEnum):
    CURRENT = 0
    NEXT = 1


SPEC_ISSUE = "1.2"
SPEC_DATE = "March 2026"
SPEC_SOURCE = "https://www.gsc-europa.eu/sites/default/files/sites/all/files/EWSS-CAMF_in_force.pdf"
SPEC_ATTRIBUTION = "Source: Common Alert Message Format Specification. © European Union/Japan Cabinet Office, 2026"
MEANINGFUL_BITS = 122
PADDING_BITS = 6
UKRAINE_COUNTRY_CODE = 231
SIMULATION_PROVIDER_PLACEHOLDER = 0
PROVIDER_NAMES = ("Reserved",) * 32
WGS84_EQUATORIAL_RADIUS_KM = 6378.137
WGS84_FLATTENING = 1 / 298.257223563
LATITUDE_STEP_DEG = 180 / 65535
LONGITUDE_STEP_DEG = 360 / 131071
AZIMUTH_STEP_DEG = 180 / 64
MIN_AXIS_KM = WGS84_EQUATORIAL_RADIUS_KM * pi / 65535 / sqrt(2)
MAX_AXIS_KM = 2500.0
AXIS_LENGTHS_KM = tuple(
    MIN_AXIS_KM * (MAX_AXIS_KM / MIN_AXIS_KM) ** (code / 31)
    for code in range(32)
)
REFINED_AXIS_LENGTHS_KM = tuple(
    tuple(
        length - refinement * (length - (AXIS_LENGTHS_KM[code - 1] if code else 0)) / 8
        for refinement in range(8)
    )
    for code, length in enumerate(AXIS_LENGTHS_KM)
)
HAZARD_CENTRE_OFFSETS_DEG = tuple(
    -10 + (code if code < 64 else code + 1) * 20 / 128
    for code in range(128)
)
SECONDARY_SCALE_FACTORS = tuple((code + 1) / 4 for code in range(8))
SECONDARY_BEARINGS_DEG = tuple(code * 11.25 for code in range(32))


FIELD_LAYOUT = (
    ("A1", "message_type", 2),
    ("A2", "country_code", 9),
    ("A3", "provider_id", 5),
    ("A4", "hazard", 7),
    ("A5", "severity", 2),
    ("A6", "week", 1),
    ("A7", "minute_of_week", 14),
    ("A8", "duration", 2),
    ("A9", "library_type", 1),
    ("A10", "library_version", 3),
    ("A11", "instructions", 10),
    ("A12", "latitude", 16),
    ("A13", "longitude", 17),
    ("A14", "semi_major", 5),
    ("A15", "semi_minor", 5),
    ("A16", "azimuth", 6),
    ("A17", "specific_settings_type", 2),
    ("A18", "specific_settings", 15),
)


COUNTRY_NAMES = {
    0: 'Afghanistan',
    1: 'Albania',
    2: 'Antarctica',
    3: 'Algeria',
    4: 'American Samoa',
    5: 'Andorra',
    6: 'Angola',
    7: 'Antigua and Barbuda',
    8: 'Azerbaijan',
    9: 'Argentina',
    10: 'Australia',
    11: 'Austria',
    12: 'Bahamas (the)',
    13: 'Bahrain',
    14: 'Bangladesh',
    15: 'Armenia',
    16: 'Barbados',
    17: 'Belgium',
    18: 'Bermuda',
    19: 'Bhutan',
    20: 'Bolivia (Plurinational State of)',
    21: 'Bosnia and Herzegovina',
    22: 'Botswana',
    23: 'Bouvet Island',
    24: 'Brazil',
    25: 'Belize',
    26: 'British Indian Ocean Territory (the)',
    27: 'Solomon Islands',
    28: 'Virgin Islands (British)',
    29: 'Brunei Darussalam',
    30: 'Bulgaria',
    31: 'Myanmar',
    32: 'Burundi',
    33: 'Belarus',
    34: 'Cambodia',
    35: 'Cameroon',
    36: 'Canada',
    37: 'Cabo Verde',
    38: 'Cayman Islands (the)',
    39: 'Central African Republic (the)',
    40: 'Sri Lanka',
    41: 'Chad',
    42: 'Chile',
    43: 'China',
    44: 'Taiwan (Province of China)',
    45: 'Christmas Island',
    46: 'Cocos (Keeling) Islands (the)',
    47: 'Colombia',
    48: 'Comoros (the)',
    49: 'Mayotte',
    50: 'Congo (the)',
    51: 'Congo (the Democratic Republic of the)',
    52: 'Cook Islands (the)',
    53: 'Costa Rica',
    54: 'Croatia',
    55: 'Cuba',
    56: 'Cyprus',
    57: 'Czechia',
    58: 'Benin',
    59: 'Denmark',
    60: 'Dominica',
    61: 'Dominican Republic (the)',
    62: 'Ecuador',
    63: 'El Salvador',
    64: 'Equatorial Guinea',
    65: 'Ethiopia',
    66: 'Eritrea',
    67: 'Estonia',
    68: 'Faroe Islands (the)',
    69: 'Falkland Islands (the) [Malvinas]',
    70: 'South Georgia and the South Sandwich Islands',
    71: 'Fiji',
    72: 'Finland',
    73: 'Åland Islands',
    74: 'France',
    75: 'French Guiana',
    76: 'French Polynesia',
    77: 'French Southern Territories (the)',
    78: 'Djibouti',
    79: 'Gabon',
    80: 'Georgia',
    81: 'Gambia (the)',
    82: 'Palestine, State of',
    83: 'Germany',
    84: 'Ghana',
    85: 'Gibraltar\x0c© European Union/Japan Cabinet Office, 2026',
    86: 'Kiribati',
    87: 'Greece',
    88: 'Greenland',
    89: 'Grenada',
    90: 'Guadeloupe',
    91: 'Guam',
    92: 'Guatemala',
    93: 'Guinea',
    94: 'Guyana',
    95: 'Haiti',
    96: 'Heard Island and McDonald Islands',
    97: 'Holy See (the)',
    98: 'Honduras',
    99: 'Hong Kong',
    100: 'Hungary',
    101: 'Iceland',
    102: 'India',
    103: 'Indonesia',
    104: 'Iran (Islamic Republic of)',
    105: 'Iraq',
    106: 'Ireland',
    107: 'Israel',
    108: 'Italy',
    109: "Côte d'Ivoire",
    110: 'Jamaica',
    111: 'Japan',
    112: 'Kazakhstan',
    113: 'Jordan',
    114: 'Kenya',
    115: "Korea (the Democratic People's Republic of)",
    116: 'Korea (the Republic of)',
    117: 'Kuwait',
    118: 'Kyrgyzstan',
    119: "Lao People's Democratic Republic (the)",
    120: 'Lebanon',
    121: 'Lesotho',
    122: 'Latvia',
    123: 'Liberia',
    124: 'Libya',
    125: 'Liechtenstein',
    126: 'Lithuania',
    127: 'Luxembourg',
    128: 'Macao',
    129: 'Madagascar',
    130: 'Malawi',
    131: 'Malaysia',
    132: 'Maldives',
    133: 'Mali',
    134: 'Malta',
    135: 'Martinique',
    136: 'Mauritania',
    137: 'Mauritius',
    138: 'Mexico',
    139: 'Monaco',
    140: 'Mongolia',
    141: 'Moldova (the Republic of)',
    142: 'Montenegro',
    143: 'Montserrat',
    144: 'Morocco',
    145: 'Mozambique',
    146: 'Oman',
    147: 'Namibia',
    148: 'Nauru',
    149: 'Nepal',
    150: 'Netherlands (the)',
    151: 'Curaçao',
    152: 'Aruba',
    153: 'Sint Maarten (Dutch part)',
    154: 'Bonaire, Sint Eustatius and Saba',
    155: 'New Caledonia',
    156: 'Vanuatu',
    157: 'New Zealand',
    158: 'Nicaragua',
    159: 'Niger (the)',
    160: 'Nigeria',
    161: 'Niue',
    162: 'Norfolk Island',
    163: 'Norway',
    164: 'Northern Mariana Islands (the)',
    165: 'United States Minor Outlying Islands (the)',
    166: 'Micronesia (Federated States of)',
    167: 'Marshall Islands (the)',
    168: 'Palau',
    169: 'Pakistan',
    170: 'Panama',
    171: 'Papua New Guinea',
    172: 'Paraguay',
    173: 'Peru',
    174: 'Philippines (the)',
    175: 'Pitcairn',
    176: 'Poland',
    177: 'Portugal',
    178: 'Guinea-Bissau',
    179: 'Timor-Leste',
    180: 'Puerto Rico',
    181: 'Qatar',
    182: 'Réunion',
    183: 'Romania',
    184: 'Russian Federation (the)',
    185: 'Rwanda',
    186: 'Saint Barthélemy',
    187: 'Saint Helena, Ascension and Tristan da Cunha',
    188: 'Saint Kitts and Nevis',
    189: 'Anguilla',
    190: 'Saint Lucia',
    191: 'Saint Martin (French part)',
    192: 'Saint Pierre and Miquelon',
    193: 'Saint Vincent and the Grenadines',
    194: 'San Marino',
    195: 'Sao Tome and Principe',
    196: 'Saudi Arabia',
    197: 'Senegal',
    198: 'Serbia',
    199: 'Seychelles',
    200: 'Sierra Leone',
    201: 'Singapore',
    202: 'Slovakia',
    203: 'Viet Nam',
    204: 'Slovenia',
    205: 'Somalia',
    206: 'South Africa',
    207: 'Zimbabwe',
    208: 'Spain',
    209: 'South Sudan',
    210: 'Sudan (the)',
    211: 'Western Sahara*',
    212: 'Suriname',
    213: 'Svalbard and Jan Mayen',
    214: 'Eswatini',
    215: 'Sweden',
    216: 'Switzerland',
    217: 'Syrian Arab Republic (the)',
    218: 'Tajikistan',
    219: 'Thailand',
    220: 'Togo',
    221: 'Tokelau',
    222: 'Tonga',
    223: 'Trinidad and Tobago',
    224: 'United Arab Emirates (the)',
    225: 'Tunisia',
    226: 'Turkey',
    227: 'Turkmenistan\x0c© European Union/Japan Cabinet Office, 2026',
    228: 'Turks and Caicos Islands (the)',
    229: 'Tuvalu',
    230: 'Uganda',
    231: 'Ukraine',
    232: 'North Macedonia',
    233: 'Egypt',
    234: 'United Kingdom of Great Britain and Northern Ireland (the)',
    235: 'Guernsey',
    236: 'Jersey',
    237: 'Isle of Man',
    238: 'Tanzania, the United Republic of',
    239: 'United States of America (the)',
    240: 'Virgin Islands (U.S.)',
    241: 'Burkina Faso',
    242: 'Uruguay',
    243: 'Uzbekistan',
    244: 'Venezuela (Bolivarian Republic of)',
    245: 'Wallis and Futuna',
    246: 'Samoa',
    247: 'Yemen',
    248: 'Zambia',
    500: 'EU Organisations',
    501: 'UN Organisations',
    502: 'International',
}
COUNTRY_NAMES.update({code: "Reserved" for code in range(512) if code not in COUNTRY_NAMES})
ASSIGNED_COUNTRY_CODES = frozenset(range(249)) | {500, 501, 502}


HAZARD_NAMES = (
    'not used',
    'CBRNE - Air strike',
    'CBRNE - Attack on IT systems',
    'CBRNE - Attack with nuclear weapons',
    'CBRNE - Biological hazard',
    'CBRNE - Chemical hazard',
    'CBRNE - Explosive hazard',
    'CBRNE - Meteorite impact',
    'CBRNE - Missile attack',
    'CBRNE - Nuclear hazard',
    'CBRNE - Nuclear power station accident',
    'CBRNE - Radiological hazard',
    'CBRNE - Satellite/space re-entry debris',
    'CBRNE - Siren test',
    'ENVIRONMENT - Acid rain',
    'ENVIRONMENT - Air pollution',
    'ENVIRONMENT - Contaminated drinking water',
    'ENVIRONMENT - Gas leak',
    'ENVIRONMENT - Marine pollution',
    'ENVIRONMENT - Noise pollution',
    'ENVIRONMENT - Plague of insects',
    'ENVIRONMENT - River pollution',
    'ENVIRONMENT - Suspended dust',
    'ENVIRONMENT - UV radiation',
    'FIRE - Conflagration',
    'FIRE - Fire brigade deployment',
    'FIRE - Fire gases',
    'FIRE - Forest fire',
    'FIRE - Fumes',
    'FIRE - Odour nuisance',
    'FIRE - Risk of fire',
    'FIRE - Structure fire / Industrial fire',
    'GEO - Ash fall',
    'GEO - Avalanche risk',
    'GEO - Crack in the ground/sinkhole',
    'GEO - Debris flow',
    'GEO - Earthquake',
    'GEO - Geomagnetic or solar storm',
    'GEO - Glacial ice avalanche',
    'GEO - Landslide',
    'GEO - Lava flow',
    'GEO - Pyroclastic flow',
    'GEO - Snowdrifts',
    'GEO - Tidal wave',
    'GEO - Tsunami',
    'GEO - Volcanic mud flow',
    'GEO - Volcano eruption',
    'GEO - Wind/wave/storm surge',
    'HEALTH - Epizootic',
    'HEALTH - Food safety alert',
    'HEALTH - Health hazard',
    'HEALTH - Pandemic',
    'HEALTH - Pest infestation',
    'HEALTH - Risk of infection',
    'INFRASTRUCTURE - Building collapse',
    'INFRASTRUCTURE - Emergency number outage',
    'INFRASTRUCTURE - Gas supply outage',
    'INFRASTRUCTURE - Outage of IT systems',
    'INFRASTRUCTURE - Power outage',
    'INFRASTRUCTURE - Raw sewage',
    'INFRASTRUCTURE - Telephone line outage',
    'MET - Black Ice',
    'MET - Coastal flooding',
    'MET - Cold wave',
    'MET - Derecho',
    'MET - Drought',
    'MET - Dust storm',
    'MET - Floating ice / icebergs',
    'MET - Flood',
    'MET - Fog',
    'MET - Hail',
    'MET - Heat wave',
    'MET - Lightning',
    'MET - Pollens',
    'MET - Rainfall',
    'MET - Snow storm / blizzard',
    'MET - Snowfall',
    'MET - Storm or thunderstorm',
    'MET - Thawing',
    'MET - Tornado',
    'MET - Tropical cyclone (hurricane)',
    'MET - Wind chill/frost',
    'MET - Tropical cyclone (typhoon)',
    'RESCUE - Dam failure or bursting of a dam',
    'RESCUE - Dike failure or bursting of a dike',
    'RESCUE - Explosive ordnance disposal',
    'RESCUE - Factory accident',
    'RESCUE - Mine hazard',
    'SAFETY - Bomb/ammunition discovery',
    'SAFETY - Demonstration',
    'SAFETY - Hazardous material accident',
    'SAFETY - Life Threatening situation',
    'SAFETY - Major event',
    'SAFETY - Missing person/abduction',
    'SAFETY - Risk of explosion',
    'SAFETY - Safety warning',
    'SAFETY - Undefined flying object',
    'SAFETY - Unidentified animal',
    'SECURITY - Chemical attack',
    'SECURITY - Guerrilla attack',
    'SECURITY - Hijack',
    'SECURITY - Shooting or danger due to weapons',
    'SECURITY - Special forces attack',
    'SECURITY - Terrorism',
    'TRANSPORT - Aircraft crash',
    'TRANSPORT - Bridge collapse',
    'TRANSPORT - Dangerous goods accident',
    'TRANSPORT - Inland waterway transport accident',
    'TRANSPORT - Nautical disaster/Maritime/Marine Security',
    'TRANSPORT - Oil spill',
    'TRANSPORT - Road traffic incident',
    'TRANSPORT - Train/rail accident',
    'TRANSPORT - Tunnel accident',
    'OTHER - Test alert',
) + ("reserved",) * 14


class Hazard(IntEnum):
    NOT_USED = 0
    CBRNE_AIR_STRIKE = 1
    CBRNE_ATTACK_ON_IT_SYSTEMS = 2
    CBRNE_ATTACK_WITH_NUCLEAR_WEAPONS = 3
    CBRNE_BIOLOGICAL_HAZARD = 4
    CBRNE_CHEMICAL_HAZARD = 5
    CBRNE_EXPLOSIVE_HAZARD = 6
    CBRNE_METEORITE_IMPACT = 7
    CBRNE_MISSILE_ATTACK = 8
    CBRNE_NUCLEAR_HAZARD = 9
    CBRNE_NUCLEAR_POWER_STATION_ACCIDENT = 10
    CBRNE_RADIOLOGICAL_HAZARD = 11
    CBRNE_SATELLITE_SPACE_RE_ENTRY_DEBRIS = 12
    CBRNE_SIREN_TEST = 13
    ENVIRONMENT_ACID_RAIN = 14
    ENVIRONMENT_AIR_POLLUTION = 15
    ENVIRONMENT_CONTAMINATED_DRINKING_WATER = 16
    ENVIRONMENT_GAS_LEAK = 17
    ENVIRONMENT_MARINE_POLLUTION = 18
    ENVIRONMENT_NOISE_POLLUTION = 19
    ENVIRONMENT_PLAGUE_OF_INSECTS = 20
    ENVIRONMENT_RIVER_POLLUTION = 21
    ENVIRONMENT_SUSPENDED_DUST = 22
    ENVIRONMENT_UV_RADIATION = 23
    FIRE_CONFLAGRATION = 24
    FIRE_FIRE_BRIGADE_DEPLOYMENT = 25
    FIRE_FIRE_GASES = 26
    FIRE_FOREST_FIRE = 27
    FIRE_FUMES = 28
    FIRE_ODOUR_NUISANCE = 29
    FIRE_RISK_OF_FIRE = 30
    FIRE_STRUCTURE_FIRE_INDUSTRIAL_FIRE = 31
    GEO_ASH_FALL = 32
    GEO_AVALANCHE_RISK = 33
    GEO_CRACK_IN_THE_GROUND_SINKHOLE = 34
    GEO_DEBRIS_FLOW = 35
    GEO_EARTHQUAKE = 36
    GEO_GEOMAGNETIC_OR_SOLAR_STORM = 37
    GEO_GLACIAL_ICE_AVALANCHE = 38
    GEO_LANDSLIDE = 39
    GEO_LAVA_FLOW = 40
    GEO_PYROCLASTIC_FLOW = 41
    GEO_SNOWDRIFTS = 42
    GEO_TIDAL_WAVE = 43
    GEO_TSUNAMI = 44
    GEO_VOLCANIC_MUD_FLOW = 45
    GEO_VOLCANO_ERUPTION = 46
    GEO_WIND_WAVE_STORM_SURGE = 47
    HEALTH_EPIZOOTIC = 48
    HEALTH_FOOD_SAFETY_ALERT = 49
    HEALTH_HEALTH_HAZARD = 50
    HEALTH_PANDEMIC = 51
    HEALTH_PEST_INFESTATION = 52
    HEALTH_RISK_OF_INFECTION = 53
    INFRASTRUCTURE_BUILDING_COLLAPSE = 54
    INFRASTRUCTURE_EMERGENCY_NUMBER_OUTAGE = 55
    INFRASTRUCTURE_GAS_SUPPLY_OUTAGE = 56
    INFRASTRUCTURE_OUTAGE_OF_IT_SYSTEMS = 57
    INFRASTRUCTURE_POWER_OUTAGE = 58
    INFRASTRUCTURE_RAW_SEWAGE = 59
    INFRASTRUCTURE_TELEPHONE_LINE_OUTAGE = 60
    MET_BLACK_ICE = 61
    MET_COASTAL_FLOODING = 62
    MET_COLD_WAVE = 63
    MET_DERECHO = 64
    MET_DROUGHT = 65
    MET_DUST_STORM = 66
    MET_FLOATING_ICE_ICEBERGS = 67
    MET_FLOOD = 68
    MET_FOG = 69
    MET_HAIL = 70
    MET_HEAT_WAVE = 71
    MET_LIGHTNING = 72
    MET_POLLENS = 73
    MET_RAINFALL = 74
    MET_SNOW_STORM_BLIZZARD = 75
    MET_SNOWFALL = 76
    MET_STORM_OR_THUNDERSTORM = 77
    MET_THAWING = 78
    MET_TORNADO = 79
    MET_TROPICAL_CYCLONE_HURRICANE = 80
    MET_WIND_CHILL_FROST = 81
    MET_TROPICAL_CYCLONE_TYPHOON = 82
    RESCUE_DAM_FAILURE_OR_BURSTING_OF_A_DAM = 83
    RESCUE_DIKE_FAILURE_OR_BURSTING_OF_A_DIKE = 84
    RESCUE_EXPLOSIVE_ORDNANCE_DISPOSAL = 85
    RESCUE_FACTORY_ACCIDENT = 86
    RESCUE_MINE_HAZARD = 87
    SAFETY_BOMB_AMMUNITION_DISCOVERY = 88
    SAFETY_DEMONSTRATION = 89
    SAFETY_HAZARDOUS_MATERIAL_ACCIDENT = 90
    SAFETY_LIFE_THREATENING_SITUATION = 91
    SAFETY_MAJOR_EVENT = 92
    SAFETY_MISSING_PERSON_ABDUCTION = 93
    SAFETY_RISK_OF_EXPLOSION = 94
    SAFETY_SAFETY_WARNING = 95
    SAFETY_UNDEFINED_FLYING_OBJECT = 96
    SAFETY_UNIDENTIFIED_ANIMAL = 97
    SECURITY_CHEMICAL_ATTACK = 98
    SECURITY_GUERRILLA_ATTACK = 99
    SECURITY_HIJACK = 100
    SECURITY_SHOOTING_OR_DANGER_DUE_TO_WEAPONS = 101
    SECURITY_SPECIAL_FORCES_ATTACK = 102
    SECURITY_TERRORISM = 103
    TRANSPORT_AIRCRAFT_CRASH = 104
    TRANSPORT_BRIDGE_COLLAPSE = 105
    TRANSPORT_DANGEROUS_GOODS_ACCIDENT = 106
    TRANSPORT_INLAND_WATERWAY_TRANSPORT_ACCIDENT = 107
    TRANSPORT_NAUTICAL_DISASTER_MARITIME_MARINE_SECURITY = 108
    TRANSPORT_OIL_SPILL = 109
    TRANSPORT_ROAD_TRAFFIC_INCIDENT = 110
    TRANSPORT_TRAIN_RAIL_ACCIDENT = 111
    TRANSPORT_TUNNEL_ACCIDENT = 112
    OTHER_TEST_ALERT = 113


INSTRUCTIONS_A = (
    'reserved',
    'You are in the danger zone, leave the area immediately. Listen to radio or media for directions and information.',
    'You are in the danger zone, leave the area immediately and reach the evacuation point indicated by the area plotted in yellow. Listen to radio or media for directions and information.',
    'Seek shelter in a building immediately. Stay under cover and stay informed.',
    'Seek out a cellar or interior rooms on lower floors.',
    'If you are in an alpine terrain, start descending immediately and seek for shelter.',
    'Quickly move into interior rooms. If you are in a vehicle: Stop driving immediately on the edge of the road. If a building is nearby, seek shelter in that building.',
    'If you are in open terrain and you cannot find shelter, lie face-down on the ground and protect your head and neck with your hands, in a hollow where possible',
    'Prepare for evacuation. Take only the essentials with you, especially ID cards, passport, credit cards and cash. Evacuate only after the instruction of the emergency authorities.',
    'Prepare emergency food and relief material: Check and restock your equipment and supplies of water, food, medicine, cash and batteries.',
    'Stay away from glass surfaces such as windows and glass doors. There is a risk of injury from glass splinters.',
    'Reduce your power consumption to a minimum.',
    'Reduce your water consumption to a minimum.',
    'Boil water before drinking it or using it in the kitchen.',
    'Keep at least one metre away from any conversation partners. Avoid physical contact with other people such as kissing and shaking hands. Wash your hands regularly and thoroughly.',
    'Do not drink any tap water. Avoid any skin contact with tap water. Only drink mineral water from a bottle. Turn off the water supply to your house.',
    'Watch out for escaping gas. This can be indicated by hissing noises or a typical gas odour. Do not use matches, lighters or the like: naked flames in combination with leaking gas can lead to explosions and fires.',
    'Do not go outside and do not use your car.',
    'Do not touch any objects that seem suspicious to you. Debris can cause additional hazards such as fires and explosions. Inform the emergency services about damage and debris.',
    'Do not enter smoke-filled rooms. Deadly gases can form there.',
    'Do not enter cellars or underground car parks.',
    'Do not leave pets or livestock outside.',
    'Do not touch any dead animals. Report any findings of dead wild animals to the authorities.',
    'Avoid driving',
    'Avoid all items with metal parts such as umbrellas and bicycles. Do not bathe or shower during a thunderstorm. Bathing and showering can be life-threatening.',
    'Avoid rooms directly underneath the roof truss. Avoid very large rooms, such as halls, in which the ceiling is not supported by pillars.',
    'Avoid going outdoors. Keep away from trees, towers and masts. Keep at least 20 m away from power lines. Watch out for flying objects and falling objects.',
    'Avoid the danger area',
    'Avoid going out when it is not necessary',
    'This is only a test. You do not have to take any action or to adopt any particular sheltering behaviour',
    'This replaces the warning previously in effect for this area.',
    'Conditions have improved and are no longer expected to meet alert criteria.',
)


INSTRUCTIONS_B = (
    'reserved',
    'Check with the weather services and local authorities for additional information',
    'Find out the location of the information points set up by the authorities on official channels (radio, internet, TV, social networks…)',
    'Sensitive or vulnerable people should not go out unless they must.',
    'Rescue operation under process by security forces and emergency services. Avoid moving to facilitate security and emergency actions.',
    'Protect the most vulnerable and hear from your loved ones. Be aware of their special needs and support, as required. If you notice distressed or vulnerable persons, call the emergency services. Provide first aid if necessary but do not put yourself in any danger.',
    'Pay attention to announcements made by the police, fire brigade and by officials.',
    'Stay aware, keep listening to official instructions broadcast on the radio, television, websites and social networks pages',
    'If you need help leaving your home, call the emergency services.',
    'Only make phone calls in serious emergencies to avoid overloading the mobile network.',
    'Extreme intensity weather phenomena expected. The weather is very dangerous and implies high level of threat to health, even the life hazard. BE AWARE and keep up to date with the latest weather forecast.',
    'Severe weather expected. BE PREPARED. Take precautions and keep up to date with the latest weather forecast. Severe damages to people and properties may occur, especially to those vulnerable or in exposed areas.',
    'Moderate intensity weather phenomena expected. BE AWARE, keep up to date with the latest weather forecast. Moderate damages to people and properties may occur, especially to those vulnerable or in exposed areas',
    'BE PREPARED to protect yourself and your property. Flooding of properties and transport networks is expected. Disruption to power, communications and water supplies are possible. Evacuation may be required. Dangerous driving conditions due to reduced visibility and aquaplaning',
    'Do not go near or in flooded waters. Do not walk or drive on a submerged road. Flood waves may surprise you, the river bank may collapse or you could be sucked in a manhole or hit by a floating debris. Keep drains and shafts clear so that the water can drain away. Secure and/or move assets away from vulnerable area (car along the river, basements).',
    'Take shelter in the most resistant part of a permanent building, a municipal shelter if possible, and keep away from windows. BE AWA E of the “eye of the storm”, the calm area in its centre. It will be followed by an inversion and the strengthening of winds. Do not go outside and do not use your car. Wait until the alert is over.',
    'TAKE PRECAUTIONS, High temperatures are expected. Protect yourself from the heat and avoid physical and sports activities. Wet your body several times a day. Drink plenty of water and eat light food.',
    'Forest fire danger. Under these conditions fires may develop and spread rapidly resulting in damage to property and possible loss of human and/or animal life. Do not throw away any burning cigarettes or matches to the environment. Do not make a fire outdoors. Do not light any fireworks. Do not barbeque in open places. Vegetation is easily ignited and large areas may be affected. Follow the instructions from the local authorities.',
    'Risks of fire. Use permanent fireplaces when barbecuing. Make sure your fire is completely extinguished before you leave. Only light fireworks with the permission of the municipality, keep a safe distance from the forest and have water to hand.',
    'Keep as far away as possible from coastal areas, beaches and rivers. Get immediately to the highest ground possible and wait until the alert is over. If you are in danger of being overtaken by waves, climb onto a roof or up a solid tree, or cling on to a floating object carried along by the water.',
    'Do not go to sea and keep as far away as possible from the coast and wait until the alert is over. If you are at sea, don’t return to port. Keep away from the coast. Waves are much less dangerous out at sea.',
    'Leave the affected area immediately and seek higher ground or move to higher parts of the building. Listen to radio or media for directions and information',
    'Indoors: during the quake, take shelter near a wall or a solid piece of furniture. Outside: during the quake, keep away from anything that might collapse. In a car: during the quake, stop as far away from buildings as you can. After, be prepared for aftershocks. If you are indoor, leave by the stairs.',
    'Leave the impact site immediately and cover your mouth and nose with improvised respiratory protection (cloth, garment, surgical mask). This protects you from dust, but not from gaseous hazardous substances. Seek out a building. Move wherever possible at a right angle to the wind direction as this is the quickest way to leave the danger zone with a possible cloud of hazardous substances.',
    'Switch off the ventilation and air conditioning systems. Close all windows, doors and shutters. Cover your mouth and nose and breathe through a facemask or an improvised respiratory protection (cloth, garment, surgical mask) if the air is filled with smoke and ashes',
    'Have iodine tablets ready. DO NOT take the iodine tablets now. If this becomes necessary, we will inform you in good time.',
    'Take the iodine tablets NOW according to the package insert.',
    'Avoid watering your plants during the hottest hours, avoid using water for secondary uses such as washing your car.',
    'Seek shelter if you cannot leave the area immediately.',
    'reserved',
    'reserved',
    'This replaces the warning previously in effect for this area.',
)


INSTRUCTIONS_C = (
    'reserved',
    'Prepare for evacuation. Take only the essentials with you, especially ID cards, passport, credit cards and cash. Evacuate only after the instruction of the emergency authorities.',
    'Prepare emergency food and relief material: Check and restock your equipment and supplies of water, food, medicine, cash and batteries.',
    'Be prepared to protect yourself and your property. Flooding of properties and transport networks is expected. Disruption to power, communications and water supplies are possible. Evacuation may be required. Dangerous driving conditions due to reduced visibility and aquaplaning.',
    'Have iodine tablets ready. DO NOT take the iodine tablets now. If this becomes necessary, we will inform you in good time.',
    'Keep your smartphone charged to be able to receive further instructions and information',
    'Avoid using lifts.',
    'Avoid the danger area.',
    'Avoid driving.',
    'Rescue operation under process by security forces and emergency services. Avoid moving to facilitate security and emergency actions.',
    'Check with the weather services and local authorities for additional information.',
    'Find out the location of the information points set up by the authorities on official channels (radio, internet, TV, social networks…).',
    'Sensitive or vulnerable people should not go out unless they must.',
    'Protect the most vulnerable and hear from your loved ones. Be aware of their special needs and support, as required. If you notice distressed or vulnerable persons, contact the emergency services. Provide first aid if necessary but do not put yourself in any danger.',
    'Pay attention to announcements made by the police, fire brigade and by officials.',
    'Stay aware, keep listening to official instructions broadcast on the radio, television, websites and social networks pages.',
    'Only make phone calls in serious emergencies to avoid overloading the mobile network.',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'reserved',
    'This is only a test. You do not have to take any action or to adopt any particular sheltering behaviour.',
    'Conditions have improved and are no longer expected to meet alert criteria.',
)

SHELTER_INSTRUCTION = {"library_type": LibraryType.INTERNATIONAL, "primary": 3, "secondary": 0, "instruction_code": "IC-A-04", "section": "3.5.3; Annex C.11"}


@dataclass(frozen=True)
class DetailField:
    name: str
    bits: int
    values: tuple[str | float | None, ...]

    @property
    def section(self) -> str:
        return f"Annex C.18.4.35.{self.number}"

    @property
    def number(self) -> int:
        return next(number for number, field in DETAIL_FIELDS.items() if field is self)


DETAIL_FIELDS = {
    1: DetailField("Magnitude on Richter scale", 4, (
        "1.0-1.9 Micro", "2.0-2.9 Minor", "3.0-3.9 Minor", "4.0-4.9 Light",
        "5.0-5.9 Moderate", "6.0-6.9 Strong", "7.0-7.9 Major", "8.0-8.9 Great",
        "9.0 and greater Great",
    ) + (None,) * 7),
    2: DetailField("Seismic coefficient", 3, (
        "2", "3", "4", "5 weak", "5 strong", "6 weak", "6 strong", "7",
    )),
    3: DetailField("Azimuth from centre of main ellipse to epicentre [deg]", 4,
                   tuple(code * 22.5 for code in range(16))),
    4: DetailField("Vector length as factor of main semi-major axis", 4, (
        0.25, 0.5, 0.75, 1.0, 2.0, 3.0, 5.0, 10.0,
        20.0, 30.0, 40.0, 50.0, 70.0, 100.0, 150.0, 200.0,
    )),
    5: DetailField("Wave height [m]", 3, (
        "H ≤ 0.5", "0.5 < H ≤ 1.0", "1.0 < H ≤ 1.5", "1.5 < H ≤ 2.0",
        "2.0 < H ≤ 3.0", "3.0 < H ≤ 5.0", "5.0 < H ≤ 10.0", "H > 10.0",
    )),
    6: DetailField("Temperature range [°C]", 4, (
        "T ≤ -30", "-30 < T ≤ -25", "-25 < T ≤ -20", "-20 < T ≤ -15",
        "-15 < T ≤ -10", "-10 < T ≤ -5", "-5 < T ≤ 0", "0 < T ≤ 5",
        "5 < T ≤ 10", "10 < T ≤ 15", "15 < T ≤ 20", "20 < T ≤ 25",
        "25 < T ≤ 30", "30 < T ≤ 35", "35 < T ≤ 45", "T > 45",
    )),
    7: DetailField("Hurricane categories", 3, (
        "Category 1/5: 120 to 150 km/h", "Category 2/5: 150 to 180 km/h",
        "Category 3/5: 180 to 210 km/h", "Category 4/5: 210 to 250 km/h",
        "Category 5/5: 250 km/h or higher", None, None, None,
    )),
    8: DetailField("Wind speed [km/h]", 4, (
        "Beaufort 0: 0 < v < 1 Calm", "Beaufort 1: 1 < v < 5 Light Air",
        "Beaufort 2: 6 < v < 11 Light Breeze", "Beaufort 3: 12 < v < 19 Gentle Breeze",
        "Beaufort 4: 20 < v < 30 Moderate Breeze", "Beaufort 5: 31 < v < 39 Fresh Breeze",
        "Beaufort 6: 40 < v < 50 Strong Breeze", "Beaufort 7: 51 < v < 61 Near Gale",
        "Beaufort 8: 62 < v < 74 Gale", "Beaufort 9: 75 < v < 88 Strong Gale",
        "Beaufort 10: 89 < v < 102 Storm", "Beaufort 11: 103 < v < 117 Violent Storm",
        "Beaufort 12: v > 118 Hurricane", None, None, None,
    )),
    9: DetailField("Rainfall amounts [mm/hour]", 3, (
        "p ≤ 2.5", "2.5 < p ≤ 7.5", "7.5 < p ≤ 10", "10 < p ≤ 20",
        "20 < p ≤ 30", "30 < p ≤ 50", "50 < p ≤ 80", "80 < p",
    )),
    10: DetailField("Damage category", 3, (
        "Category 1; Scale 1 and Intensity 1", "Category 2; Scale 1 and Intensity 2",
        "Category 3; Scale 1 and Intensity 3", "Category 4; Scale 2 and Intensity 1",
        "Category 5; Scale 2 and Intensity 2", "Category 5; Scale 3 and Intensity 3", None, None,
    )),
    11: DetailField("Tornado probability", 3, (
        "Non-Threatening", "Very Low: 2 to 4%", "Low: 5 to 14%",
        "Moderate: 15 to 29%", "High: 30 to 44%", "Extreme: 45% or greater", None, None,
    )),
    12: DetailField("Hail scale [mm]", 4, (
        "H0 Hard hail: 5", "H1 Potentially damaging: 5-15", "H2 Significant: 10-20",
        "H3 Severe: 20-30", "H4 Severe: 25-40", "H5 Destructive: 30-50",
        "H6 Destructive: 40-60", "H7 Destructive: 50-75", "H8 Destructive: 60-90",
        "H9 Super Hailstorms: 75-100", "H10 Super Hailstorms: > 100",
    ) + (None,) * 5),
    13: DetailField("Visibility", 4, (
        "Dense fog: visibility < 20 m", "Thick fog: 20 m < visibility < 200 m",
        "Moderate fog: 200 m < visibility < 500 m", "Light fog: 500 m < visibility < 1000 m",
        "Thin fog: 1 km < visibility < 2 km", "Haze: 2 km < visibility < 4 km",
        "Light haze: 4 km < visibility < 10 km", "Clear: 10 km < visibility < 20 km",
        "Very clear: 20 km < visibility < 50 km", "Exceptionally clear: visibility > 50 km",
    ) + (None,) * 6),
    14: DetailField("Daily snow depth [cm]", 5,
                    tuple(f"{code * 20} < daily snow depth ≤ {(code + 1) * 20}" for code in range(30))
                    + ("daily snow depth > 600", None)),
    15: DetailField("Flood severity", 2, (
        "Minor Flooding", "Moderate Flooding", "Major Flooding", "Record Flooding",
    )),
    16: DetailField("Lightning intensity", 3, (
        "LAL 1: No thunderstorms", "LAL 2: 1 to 5 strikes in 5 minutes",
        "LAL 3: 6 to 10 strikes in 5 minutes", "LAL 4: 11 to 15 strikes in 5 minutes",
        "LAL 5: greater than 15 strikes in 5 minutes", "LAL 6: Dry lightning", None, None,
    )),
    17: DetailField("Fog level", 3, (
        "Level 1 of 5: Slight fog or Mist", "Level 2 of 5: Slight fog",
        "Level 3 of 5: Moderate fog", "Level 4 of 5: Moderate fog",
        "Level 5 of 5: Thick fog", None, None, None,
    )),
    18: DetailField("Drought level", 2, (
        "D1 Moderate Drought: PDSI -2.0 to -2.9", "D2 Severe Drought: PDSI -3.0 to -3.9",
        "D3 Extreme Drought: PDSI -4.0 to -4.9", "D4 Exceptional Drought: PDSI -5.0 or less",
    )),
    19: DetailField("Avalanche warning level", 3, (
        "1 Low", "2 Moderate", "3 Considerable", "4 High", "5 Very high", None, None, None,
    )),
    20: DetailField("Ash fall amount and impact [mm]", 3, (
        "Less than 1 mm", "1-5 mm", "5-100 mm", "100-300 mm", "> 300 mm", None, None, None,
    )),
    21: DetailField("Geomagnetic scale", 3, (
        "G1 Minor", "G2 Moderate", "G3 Strong", "G4 Severe", "G5 Extreme", None, None, None,
    )),
    22: DetailField("Terrorism threat level", 3, (
        "Very low", "Low", "Medium", "High", "Critical", None, None, None,
    )),
    23: DetailField("Fire risk level", 3, (
        "Danger level 1/5: low or none", "Danger level 2/5: moderate",
        "Danger level 3/5: considerable", "Danger level 4/5: high",
        "Danger level 5/5: very high", None, None, None,
    )),
    24: DetailField("Water quality", 3, (
        "Excellent water quality", "Good water quality", "Poor water quality", "Very poor water quality",
        "Suitable for drinking purposes", "Unsuitable for drinking purpose", None, None,
    )),
    25: DetailField("UV index", 4, (
        "Index 0-2 Low", "Index 3/11 Moderate", "Index 4/11 Moderate", "Index 5/11 High",
        "Index 6/11 High", "Index 7/11 High", "Index 8/11 Very high", "Index 9/11 Very high",
        "Index 10/11 Extreme", "Index 11/11 Extreme",
    ) + (None,) * 6),
    26: DetailField("Number of cases per 100 000 inhabitants", 5, (
        "0-9", "10-20", "21-50", "51-70", "71-100", "101-125", "126-150",
        "151-175", "176-200", "201-250", "251-300", "301-350", "351-400",
        "401-450", "451-500", "501-750", "751-1000", "> 1000", "> 2000", "> 3000", "> 5000",
    ) + (None,) * 11),
    27: DetailField("Noise range [dB]", 4, (
        "40 < dB ≤ 45", "45 < dB ≤ 50", "50 < dB ≤ 60", "60 < dB ≤ 70",
        "70 < dB ≤ 80 (loud)", "80 < dB ≤ 90 (very loud)", "90 < dB ≤ 100 (very loud)",
        "100 < dB ≤ 110 (very loud)", "110 < dB ≤ 120 (extremely loud)",
        "120 < dB ≤ 130 (extremely loud)", "130 < dB ≤ 140 (threshold of pain)", "dB > 140 (pain)",
    ) + (None,) * 4),
    28: DetailField("Air quality index", 3, (
        "0-50 Good Green", "51-100 Moderate Yellow", "101-150 Unhealthy for sensitive groups Orange",
        "151-200 Unhealthy Red", "201-300 Very unhealthy Purple", "301-500 Hazardous Brown", None, None,
    )),
    29: DetailField("Outage estimated duration", 5, (
        "0 < duration < 30 min", "30 min ≤ duration < 45 min", "45 min ≤ duration < 1 h",
        "1 h ≤ duration < 1 h 30 min", "1 h 30 min ≤ duration < 2 h", "2 h ≤ duration < 3 h",
        "3 h ≤ duration < 4 h", "4 h ≤ duration < 5 h", "5 h ≤ duration < 10 h",
        "10 h ≤ duration < 24 h", "24 h ≤ duration < 2 days", "2 days ≤ duration < 7 days",
        "7 days ≤ duration", "Unknown",
    ) + (None,) * 18),
    30: DetailField("Nuclear event scale", 4, (
        "Unknown", "Level 0/7 Deviation", "Level 1/7 Anomaly", "Level 2/7 Incident",
        "Level 3/7 Serious incident", "Level 4/7 Accident with local consequences",
        "Level 5/7 Accident with wider consequences", "Level 6/7 Serious accident", "Level 7/7 Major accident",
    ) + (None,) * 7),
    31: DetailField("Chemical hazard classification", 4, (
        "Explosives", "Flammable gases", "Flammable aerosols and aerosols", "Oxidizing gases",
        "Gases under pressure", "Flammable liquids", "Flammable solids", "Self-reactive substance/mixture",
        "Pyrophoric liquids", "Pyrophoric solids", "Self-heating substance/mixture",
        "Water-reactive - emits flammable gases", "Oxidising liquids", "Oxidising solids",
        "Organic peroxides", "Corrosive to metals",
    )),
    32: DetailField("Biohazard level", 2, (
        "Biohazard Level 1/4", "Biohazard Level 2/4", "Biohazard Level 3/4", "Biohazard Level 4/4",
    )),
    33: DetailField("Biohazard type", 2, (
        "Biological agents", "Biotoxins", "Blood and blood products", "Environmental specimens",
    )),
    34: DetailField("Explosive hazard type", 2, (
        "PE1 Mass explosion hazard", "PE2 Serious projectile hazard",
        "PE3 Fire hazard and either a minor blast hazard or a minor projection hazard, or both",
        "PE4 Fire or slight explosion hazard, or both, with only local effect",
    )),
    35: DetailField("Infection type", 6, (
        "Anthrax", "Avian influenza in humans", "Botulism", "Brucellosis", "Campylobacteriosis",
        "Chikungunya virus disease", "Chlamydia infections", "Cholera", "COVID-19",
        "Creutzfeldt - Jakob Disease-variant (vCJD)", "Cryptosporidiosis", "Dengue", "Diphtheria",
        "Echinococcosis", "Giardiasis", "Gonorrhoea", "Hepatitis A", "Hepatitis B", "Hepatitis C",
        "HIV infection and AIDS", "Infections with haemophilus influenza group B",
        "Influenza including Influenza A(H1N1)", "Invasive meningococcal disease",
        "Invasive pneumococcal disease", "Legionnaries' disease", "Leptospirosis", "Listeriosis",
        "Lyme neuroborreliosis", "Malaria", "Measles", "Meningoccocal disease, invasive", "Mumps",
        "Pertussis", "Plague", "Pneumoccocal invasive diseases", "Poliomyelitis", "Q fever", "Rabies",
        "Rubella", "Rubella, congenital", "Salmonellosis", "Severe Acute Respiratory Syndrome (SARS)",
        "Shiga toxin /verocytotoxin -producing Escherichia coli (STEC/VTEC)", "Shigellosis", "Smallpox",
        "Syphilis", "Syphilis, congenital", "Tetanus", "Tick-borne encephalitis", "Toxoplasmosis, congenital",
        "Trichinellosis", "Tuberculosis", "Tularaemia", "Typhoid and paratyphoid fevers",
        "Viral haemorrhagic fevers", "West Nile virus infection", "Yellow fever", "Yersinosis",
        "Zika virus disease", "Zika virus disease, congenital", "Nosocomial infections",
        "Antimicrobial resistance", "unidentified infection", None,
    )),
    36: DetailField("Typhoon categories", 3, (
        "Scale 1 and Intensity 1", "Scale 1 and Intensity 2", "Scale 1 and Intensity 3",
        "Scale 2 and Intensity 1", "Scale 2 and Intensity 2", None, None, None,
    )),
}


HAZARD_DETAIL_LAYOUTS = {
    Hazard.GEO_EARTHQUAKE: (1, 2, 3, 4),
    Hazard.GEO_TSUNAMI: (5,),
    Hazard.GEO_TIDAL_WAVE: (5,),
    Hazard.MET_COLD_WAVE: (6,),
    Hazard.MET_HEAT_WAVE: (6,),
    Hazard.MET_TROPICAL_CYCLONE_HURRICANE: (7, 8, 9),
    Hazard.MET_TROPICAL_CYCLONE_TYPHOON: (36, 8, 9),
    Hazard.MET_TORNADO: (8, 9, 11),
    Hazard.MET_STORM_OR_THUNDERSTORM: (8, 9, 10, 16),
    Hazard.MET_HAIL: (12,),
    Hazard.MET_RAINFALL: (9, 13),
    Hazard.MET_SNOWFALL: (14, 13),
    Hazard.MET_FLOOD: (15,),
    Hazard.MET_LIGHTNING: (16,),
    Hazard.MET_WIND_CHILL_FROST: (8, 6),
    Hazard.MET_DERECHO: (8, 9, 16, 11),
    Hazard.MET_FOG: (17, 13),
    Hazard.MET_SNOW_STORM_BLIZZARD: (13, 8),
    Hazard.MET_DROUGHT: (18,),
    Hazard.GEO_AVALANCHE_RISK: (19,),
    Hazard.GEO_ASH_FALL: (20,),
    Hazard.GEO_WIND_WAVE_STORM_SURGE: (8, 5),
    Hazard.GEO_GEOMAGNETIC_OR_SOLAR_STORM: (21,),
    Hazard.SECURITY_TERRORISM: (22,),
    Hazard.FIRE_FOREST_FIRE: (23,),
    Hazard.FIRE_RISK_OF_FIRE: (23,),
    Hazard.ENVIRONMENT_CONTAMINATED_DRINKING_WATER: (24,),
    Hazard.ENVIRONMENT_MARINE_POLLUTION: (24,),
    Hazard.ENVIRONMENT_RIVER_POLLUTION: (24,),
    Hazard.ENVIRONMENT_UV_RADIATION: (25,),
    Hazard.HEALTH_RISK_OF_INFECTION: (26, 35),
    Hazard.HEALTH_PANDEMIC: (26, 35),
    Hazard.ENVIRONMENT_NOISE_POLLUTION: (27,),
    Hazard.ENVIRONMENT_AIR_POLLUTION: (28,),
    Hazard.INFRASTRUCTURE_GAS_SUPPLY_OUTAGE: (29,),
    Hazard.INFRASTRUCTURE_OUTAGE_OF_IT_SYSTEMS: (29,),
    Hazard.INFRASTRUCTURE_POWER_OUTAGE: (29,),
    Hazard.INFRASTRUCTURE_EMERGENCY_NUMBER_OUTAGE: (29,),
    Hazard.INFRASTRUCTURE_TELEPHONE_LINE_OUTAGE: (29,),
    Hazard.CBRNE_RADIOLOGICAL_HAZARD: (30,),
    Hazard.CBRNE_NUCLEAR_HAZARD: (30,),
    Hazard.CBRNE_NUCLEAR_POWER_STATION_ACCIDENT: (30,),
    Hazard.CBRNE_CHEMICAL_HAZARD: (31,),
    Hazard.CBRNE_BIOLOGICAL_HAZARD: (32, 33),
    Hazard.CBRNE_EXPLOSIVE_HAZARD: (34,),
}
