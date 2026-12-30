"""
Country labelling and geography for the creator predictor. Torch-free.

Every upload gets one ISO 3166-1 alpha-3 country, or UNK, by scoring the
evidence instead of taking the first string that matches:

  uploader-declared coordinates (reverse geocoded)        6.0
  uploader's location description                         4.0
  title: flag emoji 4.0, country/place name 3.0, state/province 2.0, demonym 1.2
  tags: per tag 0.75 (capped), description: per mention 0.5 (capped)

Tag and description mentions that recur across most of one creator's uploads
are boilerplate ("watch my North Korea documentary", a fixed tag list) and are
discounted. The highest-scoring country wins if it clears MIN_SCORE.

The country table (names, flags, representative points) is generated into
geo_data.json by build_geo_data.py from the ISO 3166 tables; everything
hand-curated lives here.
"""
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

_DATA_PATH = Path(__file__).with_name("geo_data.json")
# Hand labels, authoritative over the metadata evidence: countries read from an
# upload's opening minutes (narration via YouTube's transcript, or on-screen
# text) for uploads whose metadata names no place, and countries judged by hand
# where the metadata points at the wrong one. Country codes, or UNK.
_OVERRIDES_PATH = Path(__file__).with_name("label_overrides.json")

# ---------------------------------------------------------------------------
# Regions: only used to roll country probabilities up for display, and as a
# coarse geographic feature. Every country in the vocabulary must have one.
# ---------------------------------------------------------------------------
_REGION_MEMBERS = {
    "west_europe": "GBR IRL FRA BEL NLD LUX DEU CHE AUT MCO LIE IMN JEY GGY",
    "south_europe": "ESP PRT ITA GRC MLT CYP AND SMR VAT GIB",
    "balkans": "HRV SVN SRB BIH MNE ALB MKD BGR ROU XKX",
    "east_europe": "POL CZE SVK HUN UKR BLR MDA LTU LVA EST RUS",
    "nordic": "NOR SWE FIN DNK ISL FRO GRL SJM ALA",
    "caucasus_turkey": "TUR GEO ARM AZE",
    "central_asia": "KAZ UZB KGZ TJK TKM MNG AFG",
    "middle_east": "SAU ARE OMN QAT KWT BHR JOR LBN ISR PSE SYR IRQ IRN YEM",
    "north_africa": "MAR DZA TUN LBY EGY SDN MRT ESH",
    "subsaharan_africa": "ETH KEN TZA UGA RWA ZAF NAM BWA ZWE MOZ NGA GHA SEN "
                         "MLI GNQ COD SOM ERI AGO BDI BEN BFA CAF CIV CMR COG "
                         "COM CPV DJI GAB GIN GMB GNB LBR LSO MDG MUS MWI MYT "
                         "NER REU SHN SLE SSD STP SWZ SYC TCD TGO ZMB",
    "south_asia": "IND PAK NPL BGD LKA BTN MDV",
    "east_asia": "CHN HKG MAC TWN JPN KOR PRK",
    "southeast_asia": "THA VNM KHM LAO MMR MYS SGP IDN PHL TLS BRN",
    "north_america": "USA CAN BMU SPM",
    "latin_america": "MEX GTM PAN COL VEN ECU PER BOL BRA ARG CHL HTI CUB DOM "
                     "SLV HND NIC CRI JAM TTO PRI GUY SUR BLZ PRY URY BRB BHS "
                     "ATG KNA LCA VCT GRD DMA ABW CUW SXM BES VGB VIR AIA MSR "
                     "TCA CYM GLP MTQ GUF BLM MAF FLK",
    "oceania": "AUS NZL FJI ASM PNG SLB VUT NCL PYF WSM TON TUV KIR NRU PLW "
               "FSM MHL GUM MNP COK NIU TKL WLF PCN NFK CXR CCK",
    "polar": "ATA SGS",
}
COUNTRY_TO_REGION = {
    iso: region for region, codes in _REGION_MEMBERS.items() for iso in codes.split()
}
REGION_NAMES = {
    "west_europe": "Western Europe", "south_europe": "Southern Europe",
    "balkans": "Balkans", "east_europe": "Eastern Europe", "nordic": "Nordics",
    "caucasus_turkey": "Caucasus & Turkey", "central_asia": "Central Asia",
    "middle_east": "Middle East", "north_africa": "North Africa",
    "subsaharan_africa": "Sub-Saharan Africa", "south_asia": "South Asia",
    "east_asia": "East Asia", "southeast_asia": "Southeast Asia",
    "north_america": "North America", "latin_america": "Latin America",
    "oceania": "Oceania", "polar": "Antarctica", "UNK": "Unknown",
}
REGION_ORDER = list(_REGION_MEMBERS)

# Uninhabited or administrative-only ISO entries: never a travel destination.
EXCLUDED = {"ATF", "BVT", "HMD", "IOT", "UMI"}

DISPLAY_NAME_OVERRIDES = {
    "BOL": "Bolivia", "COD": "DR Congo", "COG": "Republic of the Congo",
    "FSM": "Micronesia", "IRN": "Iran", "KOR": "South Korea",
    "PRK": "North Korea", "LAO": "Laos", "MDA": "Moldova", "PSE": "Palestine",
    "SYR": "Syria", "TWN": "Taiwan", "TZA": "Tanzania", "VAT": "Vatican City",
    "VEN": "Venezuela", "VNM": "Vietnam", "VGB": "British Virgin Islands",
    "VIR": "U.S. Virgin Islands", "MAF": "Saint Martin", "SXM": "Sint Maarten",
    "FLK": "Falkland Islands", "RUS": "Russia", "TUR": "Turkey",
    "BRN": "Brunei", "CCK": "Cocos Islands", "SHN": "Saint Helena",
    "BES": "Caribbean Netherlands", "MAC": "Macau", "XKX": "Kosovo",
}

# Representative point per country: where a trip there plausibly is, not the
# geometric centroid (Russia's centroid is in central Siberia). Countries not
# listed use their primary time-zone city from zone.tab, which is the capital
# or largest city almost everywhere.
REP_POINT_OVERRIDES = {
    "ATA": (-64.8, -62.9), "ARG": (-34.6, -60.0), "AUS": (-33.5, 148.0),
    "BRA": (-20.0, -46.5), "CAN": (46.5, -82.0), "COD": (-3.5, 23.0),
    "CHL": (-33.5, -70.7), "CHN": (32.0, 113.0), "CYP": (35.1, 33.4),
    "DEU": (51.0, 10.0), "ECU": (-1.5, -78.5), "ESP": (40.4, -3.7),
    "FSM": (6.9, 158.2), "GRL": (64.2, -51.7), "IDN": (-6.5, 110.0),
    "KIR": (1.4, 173.0), "KAZ": (46.5, 73.0), "MHL": (7.1, 171.4),
    "MNG": (47.9, 106.9), "MEX": (21.0, -100.0), "MYS": (3.5, 102.5),
    "NZL": (-38.5, 175.5), "PYF": (-17.6, -149.5), "PNG": (-6.5, 145.0),
    "PSE": (31.9, 35.2), "PRT": (39.5, -8.5), "RUS": (55.5, 42.0),
    "UKR": (49.0, 31.5), "USA": (37.5, -92.5), "UZB": (40.5, 67.5),
    "IND": (22.5, 79.0), "PAK": (29.5, 70.5), "VNM": (16.0, 107.0),
    "XKX": (42.67, 21.17),
}

# ---------------------------------------------------------------------------
# Hand-curated phrases. Keys are written plainly; they are normalised the same
# way as the text they are matched against.
# ---------------------------------------------------------------------------

# Continents and multi-country regions: matched so that they *consume* their
# words ("South America" must never fall through to "america" -> USA), but they
# vote for nothing.
IGNORE_PHRASES = [
    "south america", "latin america", "central america", "north america",
    "the americas", "southeast asia", "south east asia", "east asia",
    "central asia", "south asia", "middle east", "eastern europe",
    "western europe", "northern europe", "southern europe", "central europe",
    "north africa", "west africa", "east africa", "southern africa",
    "sub saharan africa", "caribbean", "scandinavia", "balkans", "the balkans",
    "baltic states", "the baltics", "caucasus", "persian gulf", "arabian gulf",
    "soviet union", "ussr", "former soviet", "yugoslavia", "new guinea",
    "borneo", "kurdistan", "punjab", "patagonia", "amazon", "sahara",
    "arctic circle", "lapland", "himalayas", "andes", "gobi",
    "guinea pig", "turkey sandwich", "thanksgiving turkey", "roast turkey",
    "french fries", "french toast", "spanish speaking", "english",
    "american express", "captain america", "air jordan", "michael jordan",
    "chad smith", "georgia o keeffe", "rio grande", "victoria secret",
    "victoria s secret", "panama hat", "china town", "chinatown",
    "little italy", "little havana", "greek yogurt", "turkish delight",
    "brazilian wax", "swiss cheese", "danish pastry", "hong kong style",
    "india pale ale", "new delhi belly", "chau au", "chau a", "chau phi",
    "chau my", "dong nam a", "kashmir", "green chile", "red chile",
    "chile relleno", "chile verde", "jordan peterson", "georgia state",
    "bank of america", "americas got talent", "america s got talent",
]

# Places that name exactly one country. Cities, islands, landmarks, states
# and provinces travel titles actually use, plus alternate country names the
# ISO table spells differently (Turkey, Russia, Vietnam, Czech Republic ...).
PLACE_ALIASES = {}
_ALT_NAMES = {
    "TUR": ["turkey", "turkiye"], "RUS": ["russia", "russian federation"],
    "VNM": ["vietnam", "viet nam"], "IRN": ["iran", "persia"],
    "SYR": ["syria"], "LAO": ["laos", "lao pdr"], "BOL": ["bolivia"],
    "VEN": ["venezuela"], "TZA": ["tanzania"], "MDA": ["moldova"],
    "CZE": ["czech republic", "czechia"], "CIV": ["ivory coast", "cote d ivoire"],
    "CPV": ["cape verde", "cabo verde"], "MKD": ["macedonia", "north macedonia"],
    "BIH": ["bosnia", "herzegovina", "bosnia and herzegovina", "bosnia herzegovina"],
    "COD": ["congo", "dr congo", "drc", "democratic republic of congo",
            "democratic republic of the congo", "kinshasa", "goma", "congolese"],
    "COG": ["republic of the congo", "congo brazzaville", "brazzaville"],
    "USA": ["usa", "u s a", "united states", "united states of america",
            "america", "the states"],
    "GBR": ["uk", "u k", "united kingdom", "great britain", "britain", "england",
            "scotland", "wales", "northern ireland"],
    "ARE": ["uae", "u a e", "emirates", "united arab emirates"],
    "KOR": ["south korea", "korea"], "PRK": ["north korea", "dprk"],
    "NLD": ["netherlands", "holland", "the netherlands"],
    "MMR": ["myanmar", "burma"], "SWZ": ["eswatini", "swaziland"],
    "TLS": ["east timor", "timor leste"], "PSE": ["palestine", "west bank", "gaza"],
    "VAT": ["vatican", "vatican city"], "BRN": ["brunei"],
    "FSM": ["micronesia"], "MAC": ["macau", "macao"], "TWN": ["taiwan"],
    "HKG": ["hong kong"], "XKX": ["kosovo"], "GEO": ["georgia", "sakartvelo"],
    "DOM": ["dominican republic", "the dominican republic"],
    "CAF": ["central african republic"],
    "SGS": ["south georgia"], "FLK": ["falklands", "falkland islands"],
    "SJM": ["svalbard"], "PNG": ["papua new guinea"],
    "GNQ": ["equatorial guinea"], "GNB": ["guinea bissau"],
    "VCT": ["saint vincent", "st vincent"], "LCA": ["saint lucia", "st lucia"],
    "KNA": ["saint kitts", "st kitts"], "ATG": ["antigua and barbuda"],
    "TTO": ["trinidad", "tobago", "trinidad and tobago"],
    "SOM": ["somalia", "somaliland"], "CYP": ["cyprus", "northern cyprus"],
    "AZE": ["azerbaijan", "nagorno karabakh", "karabakh", "artsakh"],
}
for _iso, _names in _ALT_NAMES.items():
    for _n in _names:
        PLACE_ALIASES[_n] = _iso

_CITY_TABLE = {
    "GBR": "london manchester liverpool birmingham glasgow edinburgh belfast "
           "cardiff leeds bristol newcastle blackpool brighton sheffield "
           "nottingham oxford cambridge cornwall yorkshire isle of wight "
           "isle of skye scottish highlands loch ness stonehenge",
    "IRL": "dublin galway",
    "USA": "new york nyc manhattan brooklyn bronx harlem los angeles hollywood "
           "san francisco san diego las vegas chicago detroit miami boston "
           "seattle philadelphia baltimore atlanta new orleans houston dallas "
           "austin san antonio el paso phoenix denver nashville memphis "
           "st louis kansas city washington dc skid row hawaii honolulu alaska "
           "texas florida california louisiana arizona nevada utah oklahoma "
           "mississippi alabama tennessee kentucky ohio michigan new jersey "
           "new mexico west virginia appalachia montana wyoming dakota "
           "yellowstone grand canyon disney world disneyland times square "
           "new england key west compton",
    "CAN": "toronto vancouver montreal quebec calgary edmonton ottawa winnipeg "
           "yukon nunavut alberta ontario british columbia newfoundland",
    "MEX": "mexico city cdmx tijuana sinaloa culiacan chihuahua juarez "
           "ciudad juarez cancun tulum oaxaca guadalajara monterrey acapulco "
           "michoacan guerrero yucatan chiapas puerto vallarta baja california "
           "playa del carmen mazatlan sonora tamaulipas veracruz zacatecas "
           "durango puebla jalisco",
    "COL": "medellin bogota cartagena barranquilla santa marta antioquia",
    "VEN": "caracas maracaibo",
    "BRA": "rio de janeiro sao paulo salvador bahia brasilia manaus "
           "copacabana favela favelas recife fortaleza florianopolis",
    "ARG": "buenos aires mendoza ushuaia rosario",
    "CHL": "santiago de chile valparaiso atacama easter island",
    "PER": "lima cusco cuzco machu picchu arequipa iquitos",
    "BOL": "la paz uyuni cochabamba potosi el alto",
    "ECU": "quito guayaquil galapagos",
    "GTM": "guatemala city antigua guatemala lake atitlan",
    "HND": "tegucigalpa san pedro sula roatan",
    "SLV": "san salvador",
    "NIC": "managua",
    "CRI": "costa rica",
    "PAN": "panama city darien gap darien",
    "CUB": "havana",
    "HTI": "port au prince",
    "DOM": "santo domingo punta cana",
    "JAM": "kingston jamaica montego bay",
    "PRI": "san juan puerto rico",
    "ESP": "madrid barcelona ibiza mallorca majorca menorca tenerife "
           "gran canaria lanzarote canary islands canaries seville valencia "
           "malaga benidorm magaluf marbella bilbao",
    "PRT": "lisbon porto madeira azores algarve",
    "ITA": "rome milan sicily naples venice florence tuscany sardinia turin "
           "pompeii amalfi capri bologna verona",
    "FRA": "paris marseille calais lyon bordeaux normandy corsica "
           "french riviera toulouse strasbourg",
    "DEU": "berlin hamburg munich leipzig frankfurt cologne dresden bavaria",
    "AUT": "vienna salzburg innsbruck",
    "CHE": "zurich geneva bern lucerne swiss alps",
    "BEL": "brussels antwerp bruges",
    "NLD": "amsterdam rotterdam the hague",
    "MCO": "monaco monte carlo",
    "GRC": "athens thessaloniki santorini mykonos crete corfu rhodes",
    "MLT": "valletta",
    "POL": "warsaw krakow gdansk wroclaw auschwitz",
    "CZE": "prague brno",
    "SVK": "bratislava",
    "HUN": "budapest",
    "SVN": "ljubljana",
    "HRV": "zagreb dubrovnik pula zadar muzil",
    "SRB": "belgrade novi sad",
    "BIH": "sarajevo mostar srebrenica",
    "MNE": "podgorica kotor budva",
    "ALB": "tirana",
    "MKD": "skopje ohrid",
    "XKX": "pristina prizren",
    "ROU": "bucharest transylvania cluj timisoara constanta",
    "BGR": "sofia plovdiv varna",
    "MDA": "chisinau transnistria tiraspol",
    "UKR": "kyiv kiev lviv kharkiv odesa odessa chernobyl pripyat donbas "
           "donetsk luhansk mariupol zaporizhzhia dnipro kherson bakhmut "
           "crimea sevastopol",
    "BLR": "minsk",
    "LTU": "vilnius",
    "LVA": "riga",
    "EST": "tallinn",
    "RUS": "moscow st petersburg saint petersburg siberia murmansk "
           "vladivostok birobidzhan kaliningrad yakutsk yakutia norilsk "
           "chechnya grozny dagestan kazan sochi novosibirsk irkutsk baikal "
           "kamchatka chukotka oymyakon tatarstan",
    "NOR": "oslo svalbard lofoten tromso bergen",
    "SWE": "stockholm kiruna gothenburg malmo",
    "FIN": "helsinki rovaniemi",
    "DNK": "copenhagen",
    "ISL": "reykjavik",
    "GRL": "nuuk greenland",
    "TUR": "istanbul ankara cappadocia antalya izmir bodrum diyarbakir",
    "GEO": "tbilisi batumi abkhazia south ossetia",
    "ARM": "yerevan",
    "AZE": "baku",
    "MAR": "marrakech marrakesh casablanca tangier fez fes chefchaouen rabat "
           "agadir",
    "DZA": "algiers",
    "TUN": "tunis",
    "LBY": "tripoli benghazi",
    "EGY": "cairo giza luxor alexandria sharm el sheikh hurghada",
    "SDN": "khartoum",
    "SSD": "juba",
    "ETH": "addis ababa",
    "ERI": "asmara",
    "SOM": "mogadishu hargeisa",
    "KEN": "nairobi mombasa kibera masai mara maasai mara",
    "TZA": "zanzibar dar es salaam kilimanjaro serengeti",
    "UGA": "kampala",
    "RWA": "kigali",
    "BDI": "bujumbura",
    "ZAF": "cape town johannesburg durban soweto pretoria",
    "NAM": "windhoek",
    "BWA": "gaborone okavango",
    "ZWE": "harare victoria falls",
    "ZMB": "lusaka",
    "MWI": "lilongwe",
    "MOZ": "maputo",
    "MDG": "antananarivo",
    "NGA": "lagos abuja makoko",
    "GHA": "accra",
    "SEN": "dakar",
    "MLI": "bamako timbuktu",
    "BFA": "ouagadougou",
    "NER": "niamey",
    "TCD": "n djamena",
    "GIN": "conakry",
    "SLE": "freetown",
    "LBR": "monrovia",
    "CIV": "abidjan",
    "TGO": "lome",
    "BEN": "cotonou",
    "CMR": "douala yaounde",
    "AGO": "luanda",
    "SAU": "riyadh jeddah mecca medina neom",
    "ARE": "dubai abu dhabi sharjah",
    "QAT": "doha",
    "OMN": "muscat",
    "KWT": "kuwait city",
    "BHR": "manama",
    "YEM": "sanaa aden socotra",
    "JOR": "amman petra",
    "LBN": "beirut",
    "ISR": "tel aviv jerusalem",
    "PSE": "ramallah bethlehem hebron",
    "SYR": "damascus aleppo homs palmyra",
    "IRQ": "baghdad mosul erbil basra",
    "IRN": "tehran isfahan shiraz mashhad tabriz",
    "AFG": "kabul kandahar herat mazar i sharif",
    "PAK": "karachi lahore islamabad peshawar quetta hunza muzaffarabad",
    "IND": "delhi new delhi mumbai bombay kolkata calcutta varanasi goa "
           "jaipur agra bangalore bengaluru chennai kerala rajasthan "
           "srinagar ladakh taj mahal",
    "NPL": "kathmandu everest pokhara",
    "BTN": "thimphu",
    "BGD": "dhaka",
    "LKA": "colombo",
    "MDV": "maldives",
    "KAZ": "almaty astana baikonur",
    "UZB": "tashkent samarkand bukhara khiva",
    "KGZ": "bishkek",
    "TJK": "dushanbe pamir highway",
    "TKM": "ashgabat darvaza door to hell",
    "MNG": "ulaanbaatar ulan bator",
    "CHN": "beijing shanghai shenzhen guangzhou chongqing chengdu wuhan xian "
           "harbin kashgar urumqi xinjiang tibet lhasa hainan yunnan sichuan",
    "HKG": "kowloon",
    "TWN": "taipei",
    "KOR": "seoul busan",
    "PRK": "pyongyang",
    "JPN": "tokyo osaka kyoto hokkaido okinawa hiroshima nagasaki fukushima "
           "shibuya",
    "THA": "bangkok phuket pattaya chiang mai koh samui krabi",
    "VNM": "hanoi saigon ho chi minh da nang hoi an sapa ha long nha trang "
           "phu quoc da lat",
    "KHM": "phnom penh siem reap angkor wat",
    "LAO": "vientiane luang prabang",
    "MMR": "yangon mandalay",
    "MYS": "kuala lumpur penang langkawi",
    "IDN": "jakarta bali lombok java sumatra komodo",
    "PHL": "manila cebu boracay palawan mindanao",
    "TLS": "dili",
    "AUS": "sydney melbourne brisbane perth adelaide tasmania "
           "queensland outback coober pedy uluru",
    "NZL": "auckland wellington queenstown",
    "PYF": "tahiti bora bora",
    "ATA": "antarctica",
}
# Multi-word places inside _CITY_TABLE strings are recovered greedily against
# this list; every other token is a single-word place.
_MULTIWORD = [
    "isle of wight", "isle of skye", "scottish highlands", "loch ness",
    "new york", "los angeles", "san francisco", "san diego", "las vegas",
    "new orleans", "san antonio", "el paso", "st louis", "kansas city",
    "washington dc", "skid row", "new jersey", "new mexico", "west virginia",
    "grand canyon", "disney world", "times square", "new england", "key west",
    "british columbia", "mexico city", "ciudad juarez", "puerto vallarta",
    "baja california", "playa del carmen", "santa marta", "rio de janeiro",
    "sao paulo", "buenos aires", "santiago de chile", "easter island",
    "machu picchu", "la paz", "el alto", "guatemala city", "antigua guatemala",
    "lake atitlan", "san pedro sula", "san salvador", "costa rica",
    "panama city", "darien gap", "port au prince", "santo domingo",
    "punta cana", "kingston jamaica", "montego bay", "san juan puerto rico",
    "gran canaria", "canary islands", "french riviera", "monte carlo",
    "swiss alps", "the hague", "novi sad", "st petersburg", "saint petersburg",
    "south ossetia", "sharm el sheikh", "addis ababa", "masai mara",
    "maasai mara", "dar es salaam", "cape town", "victoria falls",
    "n djamena", "abu dhabi", "kuwait city", "tel aviv", "mazar i sharif",
    "new delhi", "taj mahal", "pamir highway", "door to hell", "ulan bator",
    "chiang mai", "koh samui", "ho chi minh", "da nang", "hoi an", "ha long",
    "nha trang", "phu quoc", "da lat", "phnom penh", "siem reap", "angkor wat",
    "luang prabang", "kuala lumpur", "coober pedy", "bora bora",
]
_MULTIWORD_SET = set(_MULTIWORD)
for _iso, _blob in _CITY_TABLE.items():
    toks = _blob.split()
    i = 0
    while i < len(toks):
        for n in (4, 3, 2):
            cand = " ".join(toks[i:i + n])
            if len(toks[i:i + n]) == n and cand in _MULTIWORD_SET:
                PLACE_ALIASES.setdefault(cand, _iso)
                i += n
                break
        else:
            PLACE_ALIASES.setdefault(toks[i], _iso)
            i += 1

# Same-name places resolved by their qualifier.
PLACE_ALIASES.update({
    "atlanta georgia": "USA", "savannah georgia": "USA", "georgia usa": "USA",
    "birmingham alabama": "USA", "manchester new hampshire": "USA",
    "london ontario": "CAN", "paris texas": "USA", "moscow idaho": "USA",
    "perth scotland": "GBR", "indian reservation": "USA",
    "native american": "USA", "new south wales": "AUS",
    "western australia": "AUS", "south australia": "AUS",
    "northern territory": "AUS", "west bengal": "IND",
    "beverly hills": "USA", "route 66": "USA", "us 50": "USA",
    "royal enfield": None, "sabah": "MYS", "lima peru": "PER",
    # California places one channel names without the state (Dec 2026).
    "malibu": "USA", "big sur": "USA", "yosemite": "USA", "socal": "USA",
    "joshua tree": "USA", "slab city": "USA",
})

# Vietnamese (diacritics stripped) for one Vietnamese-language channel. Only
# unambiguous multi-syllable names: single syllables such as "my" (USA),
# "nga" (Russia) or "phap" (France) are ordinary words once accents go.
PLACE_ALIASES.update({
    "sai gon": "VNM", "ha noi": "VNM", "mien tay": "VNM", "ben tre": "VNM",
    "vung tau": "VNM", "can tho": "VNM", "nhat ban": "JPN", "han quoc": "KOR",
    "trieu tien": "PRK", "trung quoc": "CHN", "thuong hai": "CHN",
    "bac kinh": "CHN", "tu xuyen": "CHN", "thanh do": "CHN", "dai loan": "TWN",
    "thai lan": "THA", "campuchia": "KHM", "hy lap": "GRC", "ai cap": "EGY",
    "tho nhi ky": "TUR", "an do": "IND", "tay ban nha": "ESP",
    "bo dao nha": "PRT", "thuy si": "CHE", "ha lan": "NLD", "ba lan": "POL",
    "nam phi": "ZAF", "ma roc": "MAR", "mong co": "MNG", "hoa ky": "USA",
    "nuoc my": "USA", "tu my": "USA", "sang my": "USA", "nuoc nga": "RUS",
    "nuoc phap": "FRA", "nuoc anh": "GBR", "nuoc duc": "DEU", "nuoc uc": "AUS",
    "nuoc y": "ITA", "a rap xe ut": "SAU", "dai bac": "TWN", "nha trang": "VNM",
    "cai trang": None,
})

# Arabic for one Arabic-language channel. Matched as substrings of the
# normalised text because Arabic attaches prepositions and the article to the
# word ("bil-maghrib"), which defeats word-boundary matching.
ARABIC_ALIASES = {
    "المغرب": "MAR", "مراكش": "MAR", "الدار البيضاء": "MAR", "طنجه": "MAR",
    "طنجة": "MAR", "اكادير": "MAR", "الرباط": "MAR", "الهند": "IND",
    "ماليزيا": "MYS", "كوريا الشماليه": "PRK", "كوريا الشمالية": "PRK",
    "كوريا": "KOR", "تركيا": "TUR", "اسطنبول": "TUR", "اليابان": "JPN",
    "الصين": "CHN", "امريكا": "USA", "الولايات المتحده": "USA",
    "الولايات المتحدة": "USA", "فرنسا": "FRA", "باريس": "FRA",
    "اسبانيا": "ESP", "ايطاليا": "ITA", "روسيا": "RUS", "تايلاند": "THA",
    "اندونيسيا": "IDN", "الامارات": "ARE", "السعوديه": "SAU",
    "السعودية": "SAU", "الجزائر": "DZA", "تونس": "TUN", "ليبيا": "LBY",
    "سوريا": "SYR", "لبنان": "LBN", "الاردن": "JOR", "العراق": "IRQ",
    "ايران": "IRN", "باكستان": "PAK", "افغانستان": "AFG", "بنغلاديش": "BGD",
    "الفلبين": "PHL", "فيتنام": "VNM", "سنغافوره": "SGP", "سنغافورة": "SGP",
    "هولندا": "NLD", "امستردام": "NLD", "بلجيكا": "BEL", "المانيا": "DEU",
    "بريطانيا": "GBR", "لندن": "GBR", "كندا": "CAN", "البرازيل": "BRA",
    "المكسيك": "MEX", "نيبال": "NPL", "سريلانكا": "LKA", "المالديف": "MDV",
    "كينيا": "KEN", "تنزانيا": "TZA", "زنجبار": "TZA", "جنوب افريقيا": "ZAF",
    "نيجيريا": "NGA", "السنغال": "SEN", "موريتانيا": "MRT", "اثيوبيا": "ETH",
    "الصومال": "SOM", "السودان": "SDN", "اليمن": "YEM", "الكويت": "KWT",
    "البحرين": "BHR", "قطر": "QAT", "دبي": "ARE", "مصر": "EGY",
    "القاهره": "EGY", "القاهرة": "EGY", "جورجيا": "GEO", "اوكرانيا": "UKR",
    "كازاخستان": "KAZ", "اوزبكستان": "UZB", "منغوليا": "MNG",
    "استراليا": "AUS", "نيوزيلندا": "NZL", "البرتغال": "PRT",
    "اليونان": "GRC", "سويسرا": "CHE", "النمسا": "AUT", "السويد": "SWE",
    "النرويج": "NOR", "ايسلندا": "ISL", "الارجنتين": "ARG", "كولومبيا": "COL",
    "البيرو": "PER", "بوليفيا": "BOL", "كوبا": "CUB", "تايوان": "TWN",
    "هونغ كونغ": "HKG", "كمبوديا": "KHM", "لاوس": "LAO", "ميانمار": "MMR",
    "الفيلبين": "PHL", "الفلبين": "PHL", "التركي": "TUR", "روسيه": "RUS",
    "روسية": "RUS", "الروسي": "RUS", "الكوري": "KOR", "الياباني": "JPN",
    "اسطمبول": "TUR", "بانكوك": "THA", "بالي اندونيسيا": "IDN",
}

# Nationality adjectives: weaker evidence than a place name ("Chinese food in
# London" is a London video), so they score 1.2 in a title, not 3.0.
DEMONYMS = {
    "russian": "RUS", "russians": "RUS", "ukrainian": "UKR", "colombian": "COL",
    "mexican": "MEX", "venezuelan": "VEN", "brazilian": "BRA",
    "argentine": "ARG", "argentinian": "ARG", "peruvian": "PER",
    "bolivian": "BOL", "chilean": "CHL", "ecuadorian": "ECU", "cuban": "CUB",
    "haitian": "HTI", "jamaican": "JAM", "guatemalan": "GTM",
    "honduran": "HND", "salvadoran": "SLV", "nicaraguan": "NIC",
    "panamanian": "PAN", "japanese": "JPN", "chinese": "CHN",
    "north korean": "PRK", "south korean": "KOR", "korean": "KOR",
    "vietnamese": "VNM", "thai": "THA", "cambodian": "KHM", "laotian": "LAO",
    "filipino": "PHL", "philippine": "PHL", "indonesian": "IDN",
    "malaysian": "MYS", "burmese": "MMR", "indian": "IND",
    "pakistani": "PAK", "afghan": "AFG", "bangladeshi": "BGD",
    "nepali": "NPL", "nepalese": "NPL", "sri lankan": "LKA", "iranian": "IRN",
    "persian": "IRN", "iraqi": "IRQ", "syrian": "SYR", "lebanese": "LBN",
    "israeli": "ISR", "palestinian": "PSE", "jordanian": "JOR",
    "saudi": "SAU", "emirati": "ARE", "qatari": "QAT", "omani": "OMN",
    "yemeni": "YEM", "kuwaiti": "KWT", "turkish": "TUR", "kurdish": "IRQ",
    "egyptian": "EGY", "moroccan": "MAR", "algerian": "DZA",
    "tunisian": "TUN", "libyan": "LBY", "sudanese": "SDN", "nigerian": "NGA",
    "ghanaian": "GHA", "kenyan": "KEN", "ethiopian": "ETH", "somali": "SOM",
    "ugandan": "UGA", "rwandan": "RWA", "tanzanian": "TZA",
    "south african": "ZAF", "zimbabwean": "ZWE", "mongolian": "MNG",
    "kazakh": "KAZ", "uzbek": "UZB", "kyrgyz": "KGZ", "tajik": "TJK",
    "turkmen": "TKM", "georgian": "GEO", "armenian": "ARM",
    "azerbaijani": "AZE", "azeri": "AZE", "polish": "POL", "czech": "CZE",
    "slovak": "SVK", "hungarian": "HUN", "romanian": "ROU",
    "bulgarian": "BGR", "serbian": "SRB", "croatian": "HRV",
    "bosnian": "BIH", "albanian": "ALB", "macedonian": "MKD",
    "montenegrin": "MNE", "slovenian": "SVN", "greek": "GRC",
    "italian": "ITA", "spanish": "ESP", "portuguese": "PRT", "french": "FRA",
    "german": "DEU", "dutch": "NLD", "belgian": "BEL", "swiss": "CHE",
    "austrian": "AUT", "irish": "IRL", "scottish": "GBR", "british": "GBR",
    "welsh": "GBR", "american": "USA", "americans": "USA", "canadian": "CAN",
    "australian": "AUS", "icelandic": "ISL", "norwegian": "NOR",
    "swedish": "SWE", "finnish": "FIN", "danish": "DNK", "estonian": "EST",
    "latvian": "LVA", "lithuanian": "LTU", "belarusian": "BLR",
    "moldovan": "MDA", "chechen": "RUS", "siberian": "RUS", "tibetan": "CHN",
    "uyghur": "CHN", "taiwanese": "TWN", "maltese": "MLT", "cypriot": "CYP",
    "malagasy": "MDG", "congolese": "COD", "senegalese": "SEN",
    "malian": "MLI", "greenlandic": "GRL", "inuit": "GRL", "alaskan": "USA",
    "texan": "USA", "hawaiian": "USA", "californian": "USA", "aussie": "AUS",
    "mexicans": "MEX", "colombians": "COL", "brazilians": "BRA",
}

# Names whose everyday sense dominates the travel sense.
NAME_BLOCKLIST = {"chad", "jersey", "guinea", "niger", "reunion", "mayotte",
                  "male", "batman", "tabasco", "reading", "derby", "lincoln",
                  "richmond", "newport", "camden", "brent", "victoria",
                  "guernsey", "nice", "split", "cali", "granada", "cordoba",
                  "darwin", "cork", "durham", "georgetown", "santiago",
                  "san jose", "santa cruz", "kingston", "hyderabad", "aurora",
                  "central", "capital", "eastern", "western", "northern",
                  "southern", "north", "south", "east", "west", "unity",
                  "lakes", "islands", "coast"}

# ---------------------------------------------------------------------------
# Data and normalisation
# ---------------------------------------------------------------------------
_TOKEN_SPLIT = re.compile(r"[^\w]+", re.UNICODE)
# Letters NFKD does not decompose into base + accent.
_LETTER_FOLD = str.maketrans({"đ": "d", "Đ": "D", "ı": "i", "ł": "l", "Ł": "L",
                              "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE",
                              "œ": "oe", "ß": "ss", "þ": "th", "ð": "d"})
_ARABIC_RANGE = re.compile(r"[\u0600-\u06FF]")


def normalize(text: str) -> str:
    """Lower-case, strip accents (Türkiye -> turkiye, Sài Gòn -> sai gon),
    collapse punctuation. Keeps non-Latin letters (Arabic stays Arabic)."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text.translate(_LETTER_FOLD))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = t.lower().replace("'", " ").replace("\u2019", " ")
    return " ".join(w for w in _TOKEN_SPLIT.split(t) if w and w != "_")


def _load():
    # build_geo_data.py imports this module to write the file, so a missing
    # file is tolerated here and only fails where the data is actually used.
    if not _DATA_PATH.exists():
        return {"countries": {}}, {}, {}
    data = json.loads(_DATA_PATH.read_text("utf-8"))
    countries = data["countries"]
    a2_to_a3 = {v["a2"]: k for k, v in countries.items() if v.get("a2")}
    a2_to_a3["XK"] = "XKX"
    return data, countries, a2_to_a3


GEO_DATA, COUNTRIES, A2_TO_A3 = _load()


def _load_overrides():
    if not _OVERRIDES_PATH.exists():
        return {}
    raw = json.loads(_OVERRIDES_PATH.read_text("utf-8"))
    return {vid: rec for vid, rec in raw.get("videos", {}).items()
            if rec.get("country") in COUNTRIES or rec.get("country") == "UNK"}


OVERRIDES = _load_overrides()
VOCAB_COUNTRIES = sorted(COUNTRIES)          # target classes, UNK prepended by callers

_missing = [c for c in VOCAB_COUNTRIES if c not in COUNTRY_TO_REGION]
if _missing:
    raise SystemExit(f"countries without a region: {_missing}")


def region_of(iso3: str) -> str:
    return COUNTRY_TO_REGION.get(iso3, "UNK")


def rep_point(iso3: str):
    c = COUNTRIES.get(iso3)
    return (c["lat"], c["lon"]) if c else None


def haversine(lat1, lon1, lat2, lon2):
    """Great-circle km. Mirrored in creator-predictor/features.mjs."""
    p = math.pi / 180.0
    h = (0.5 - math.cos((lat2 - lat1) * p) / 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2)
    return 12742.0 * math.asin(math.sqrt(max(0.0, min(1.0, h))))


# ---------------------------------------------------------------------------
# Phrase matcher: greedy longest-match over word n-grams.
# ---------------------------------------------------------------------------
KIND_RANK = {"alias": 0, "name": 1, "subdiv": 2, "demonym": 3}


def _build_phrase_table():
    table = {}

    def add(phrase, iso, kind):
        p = normalize(phrase)
        if not p or p in NAME_BLOCKLIST:
            return
        cur = table.get(p)
        if cur is None or KIND_RANK[kind] < KIND_RANK[cur[1]]:
            table[p] = (iso, kind)

    for phrase, iso in GEO_DATA.get("name_phrases", {}).items():
        add(phrase, iso, "name")
    for phrase, iso in GEO_DATA.get("subdivision_phrases", {}).items():
        add(phrase, iso, "subdiv")
    for phrase, iso in DEMONYMS.items():
        add(phrase, iso, "demonym")
    for phrase, iso in PLACE_ALIASES.items():
        if iso is None:
            table[normalize(phrase)] = (None, "alias")
        else:
            add(phrase, iso, "alias")
    for phrase in IGNORE_PHRASES:
        table[normalize(phrase)] = (None, "alias")
    return table


PHRASES = _build_phrase_table()
_MAX_N_BY_FIRST = {}
for _p in PHRASES:
    _w = _p.split()
    _MAX_N_BY_FIRST[_w[0]] = max(_MAX_N_BY_FIRST.get(_w[0], 0), len(_w))
_ARABIC_NORM = sorted(((normalize(k), v) for k, v in ARABIC_ALIASES.items()),
                      key=lambda kv: -len(kv[0]))


def find_places(text: str):
    """[(iso3, kind, token_position)] for every place named in `text`."""
    norm = normalize(text)
    if not norm:
        return []
    toks = norm.split()
    hits, i = [], 0
    while i < len(toks):
        max_n = _MAX_N_BY_FIRST.get(toks[i], 0)
        for n in range(min(max_n, len(toks) - i), 0, -1):
            hit = PHRASES.get(" ".join(toks[i:i + n]))
            if hit is not None:
                if hit[0] is not None:
                    hits.append((hit[0], hit[1], i))
                i += n
                break
        else:
            i += 1
    if _ARABIC_RANGE.search(norm):
        rest = norm
        for phrase, iso in _ARABIC_NORM:
            if phrase in rest:
                hits.append((iso, "alias", norm.find(phrase) // 6))
                rest = rest.replace(phrase, " ")
    return hits


def find_flags(text: str):
    """ISO3 codes from regional-indicator flag emoji, plus the UK nation flags."""
    out = []
    if not text:
        return out
    chars = list(text)
    i = 0
    while i < len(chars) - 1:
        c1, c2 = ord(chars[i]), ord(chars[i + 1])
        if 0x1F1E6 <= c1 <= 0x1F1FF and 0x1F1E6 <= c2 <= 0x1F1FF:
            a2 = chr(c1 - 0x1F1E6 + 65) + chr(c2 - 0x1F1E6 + 65)
            if a2 in A2_TO_A3:
                out.append(A2_TO_A3[a2])
            i += 2
        else:
            i += 1
    if "\U0001F3F4\U000E0067\U000E0062" in text:      # England/Scotland/Wales
        out.append("GBR")
    return out


# ---------------------------------------------------------------------------
# Reverse geocoding of uploader-declared coordinates
# ---------------------------------------------------------------------------
def reverse_geocode(points):
    """[(lat, lon)] -> [iso3 or None]. Offline GeoNames lookup; None if the
    package is unavailable (labelling then falls back to text alone)."""
    if not points:
        return []
    try:
        import reverse_geocoder as rg
    except ImportError:
        print("  reverse_geocoder not installed: coordinates not used for labels")
        return [None] * len(points)
    res = rg.search([tuple(p) for p in points], mode=1, verbose=False)
    return [A2_TO_A3.get(r.get("cc")) for r in res]


# ---------------------------------------------------------------------------
# Evidence scoring
# ---------------------------------------------------------------------------
W_GEO, W_LOCDESC = 6.0, 4.0
W_TITLE = {"flag": 4.0, "alias": 3.0, "name": 3.0, "subdiv": 2.0, "demonym": 1.2}
W_TAG = {"flag": 0.75, "alias": 0.75, "name": 0.75, "subdiv": 0.5, "demonym": 0.3}
W_DESC = {"flag": 0.5, "alias": 0.5, "name": 0.5, "subdiv": 0.3, "demonym": 0.2}
CAP_TAG, CAP_DESC = 2.25, 1.5
# A tag string or description line repeated across this share of a creator's
# uploads describes the channel, not the video, and is dropped before scanning.
BOILER_STRING_SHARE = 0.15
# Backstop for boilerplate that varies slightly between uploads: a country
# still mentioned in this share of a creator's cleaned tags/descriptions has
# its tag/description votes discounted.
BOILERPLATE_SHARE = 0.40
BOILERPLATE_FACTOR = 0.15
MIN_SCORE = 0.75
DESC_CHARS = 2000


def _field_mentions(text: str, is_tags=False):
    """Country -> list of kinds mentioned. Tags are scanned one tag at a time
    so a phrase can't straddle two tags."""
    out = defaultdict(list)
    parts = text if is_tags else [text]
    for part in parts:
        seen_here = set()
        for iso in find_flags(part):
            if iso not in seen_here:
                out[iso].append("flag")
                seen_here.add(iso)
        for iso, kind, _ in find_places(part):
            if (iso, kind) not in seen_here:
                out[iso].append(kind)
                seen_here.add((iso, kind))
    return out


def _desc_lines(v):
    return [ln.strip() for ln in (v.get("description") or "")[:DESC_CHARS].splitlines()
            if ln.strip()]


def label_corpus(videos_by_creator):
    """Assign `country`, `label_source` and `label_score` to every video.

    videos_by_creator: {creator: [record]} where a record has title, tags
    (list), description, geo ([lat, lon] or None) and location_description.
    Also sets `tags_clean` / `desc_clean` (channel boilerplate removed) and
    `_geo_iso`. Returns a summary Counter for logging.
    """
    flat = [(c, v) for c, vids in videos_by_creator.items() for v in vids]
    geo_iso = reverse_geocode([v["geo"] for _, v in flat if v.get("geo")])
    it = iter(geo_iso)
    for _, v in flat:
        v["_geo_iso"] = next(it) if v.get("geo") else None

    # Drop channel boilerplate: tag strings and description lines that recur
    # across many of the creator's uploads (a fixed tag list, a bio footer).
    for creator, vids in videos_by_creator.items():
        n = max(1, len(vids))
        tag_df, line_df = Counter(), Counter()
        for v in vids:
            tag_df.update({normalize(t) for t in (v.get("tags") or [])})
            line_df.update({normalize(ln) for ln in _desc_lines(v)})
        btags = {t for t, k in tag_df.items() if k >= 3 and k / n > BOILER_STRING_SHARE}
        blines = {ln for ln, k in line_df.items() if k >= 3 and k / n > BOILER_STRING_SHARE}
        for v in vids:
            # Kept on the record: the semantic embedding reads these too.
            v["tags_clean"] = [t for t in (v.get("tags") or []) if normalize(t) not in btags]
            v["desc_clean"] = "\n".join(ln for ln in _desc_lines(v)
                                        if normalize(ln) not in blines)

    # Per-field mentions, then per-creator boilerplate shares.
    for _, v in flat:
        v["_m_title"] = _field_mentions(v["title"])
        v["_m_tags"] = _field_mentions(v["tags_clean"], is_tags=True)
        v["_m_desc"] = _field_mentions(v["desc_clean"])
        v["_m_loc"] = _field_mentions(v.get("location_description") or "")
    boiler = {}
    for creator, vids in videos_by_creator.items():
        n = max(1, len(vids))
        for field in ("_m_tags", "_m_desc"):
            df = Counter(iso for v in vids for iso in v[field])
            boiler[(creator, field)] = {iso for iso, k in df.items() if k / n > BOILERPLATE_SHARE}

    summary = Counter()
    for creator, v in flat:
        score = defaultdict(float)
        best_field = {}

        def vote(iso, w, rank):
            score[iso] += w
            best_field[iso] = min(best_field.get(iso, 9), rank)

        if v["_geo_iso"]:
            vote(v["_geo_iso"], W_GEO, 0)
        for iso in v["_m_loc"]:
            vote(iso, W_LOCDESC, 1)
        for iso, kinds in v["_m_title"].items():
            vote(iso, max(W_TITLE[k] for k in kinds) + 0.5 * (len(set(kinds)) - 1), 2)
        for field, weights, cap, rank in (("_m_tags", W_TAG, CAP_TAG, 3),
                                          ("_m_desc", W_DESC, CAP_DESC, 4)):
            for iso, kinds in v[field].items():
                w = min(cap, sum(weights[k] for k in kinds))
                if iso in boiler[(creator, field)]:
                    w *= BOILERPLATE_FACTOR
                vote(iso, w, rank)

        ov = OVERRIDES.get(v.get("video_id"))
        if ov:
            # "media": read from the video itself. "review": judged by hand from
            # the upload's own title and description and the uploads around it;
            # UNK for uploads filmed in no single country (compilations, Q&As).
            src = "media" if str(ov.get("evidence", "")).startswith("transcript") else "review"
            v["country"], v["label_score"], v["label_source"] = (
                ov["country"], 9.0 if ov["country"] != "UNK" else 0.0, src)
            summary[src] += 1
        elif score:
            ranked = sorted(score, key=lambda c: (-score[c], best_field[c]))
            top = ranked[0]
            if score[top] >= MIN_SCORE and top in COUNTRIES:
                v["country"] = top
                v["label_score"] = round(score[top], 2)
                v["label_source"] = ["geo", "locdesc", "title", "tags", "desc"][best_field[top]]
                summary[v["label_source"]] += 1
            else:
                v["country"], v["label_score"], v["label_source"] = "UNK", 0.0, "weak"
                summary["weak"] += 1
        else:
            v["country"], v["label_score"], v["label_source"] = "UNK", 0.0, "none"
            summary["none"] += 1
        for k in ("_m_title", "_m_tags", "_m_desc", "_m_loc"):
            v.pop(k, None)
    summary["geo_points"] = len(geo_iso)
    summary["geo_resolved"] = sum(1 for g in geo_iso if g)
    return summary
