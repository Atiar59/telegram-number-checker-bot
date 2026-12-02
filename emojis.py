"""
Telegram Premium Custom Emojis Manager
Provides custom emoji IDs for Service Apps and 192 Country Flags.
"""

from typing import Optional, Dict
import re
from telethon.tl.types import MessageEntityCustomEmoji
import telethon.extensions.markdown as tmd

def custom_emoji(char: str, emoji_id: str) -> str:
    """Formats a Telegram custom emoji tag."""
    return f"[{char}](tg://emoji?id={emoji_id})"

# --- Core Service & Brand Custom Emojis ---
EMOJI_TG = custom_emoji("✈️", "5330237710655306682")        # Telegram
EMOJI_BINANCE = custom_emoji("💹", "5888561507557447441")   # Binance
EMOJI_USDT = custom_emoji("💵", "5359437015752401733")      # Tether (USDT)
EMOJI_CARD = custom_emoji("💳", "5364036341610858181")      # Mastercard / Card
EMOJI_PAYPAL = custom_emoji("💰", "5364111181415996352")    # PayPal / Cash
EMOJI_PHONE = custom_emoji("📞", "5334998226636390258")     # WhatsApp / Phone
EMOJI_LOCK = custom_emoji("🔒", "5328050550099427291")      # Signal / Security
EMOJI_META = custom_emoji("🌐", "5321447183910716259")      # Meta / Web
EMOJI_BOT = custom_emoji("🤖", "5359726582447487916")       # ChatGPT / Bot
EMOJI_GITHUB = custom_emoji("💻", "5303382121967001310")    # GitHub / Code
EMOJI_GMAIL = custom_emoji("📧", "5303416490295304868")     # Gmail
EMOJI_DRIVE = custom_emoji("📁", "5303051181851943323")     # Google Drive
EMOJI_WINDOWS = custom_emoji("🪟", "5370857634440170316")   # Microsoft
EMOJI_APPLE = custom_emoji("🍎", "5307884768111631358")     # Apple
EMOJI_DISCORD = custom_emoji("🎮", "5325612636467903082")   # Discord
EMOJI_FACEBOOK = custom_emoji("📘", "5323261730283863478")  # Facebook
EMOJI_INSTA = custom_emoji("📸", "5319160079465857105")     # Instagram
EMOJI_X = custom_emoji("✖️", "5330337435500951363")         # X/Twitter
EMOJI_MSG = custom_emoji("💬", "5323687726615119535")       # Messenger
EMOJI_NOTE = custom_emoji("📝", "5334707727933390944")      # Note

# --- 192 Country Flags Map ---
COUNTRY_FLAGS: Dict[str, Dict[str, str]] = {
  "AF": {
    "name": "Afghanistan",
    "dial": "93",
    "emoji": "🇦🇫",
    "id": "5291937511591925566"
  },
  "FI": {
    "name": "Finland",
    "dial": "358",
    "emoji": "🇫🇮",
    "id": "5294049961191690629"
  },
  "AL": {
    "name": "Albania",
    "dial": "355",
    "emoji": "🇦🇱",
    "id": "5294202819077756005"
  },
  "DZ": {
    "name": "Algeria",
    "dial": "213",
    "emoji": "🇩🇿",
    "id": "5294048127240655242"
  },
  "AS": {
    "name": "American Samoa",
    "dial": "1684",
    "emoji": "🇦🇸",
    "id": "5291994273879709721"
  },
  "AD": {
    "name": "Andorra",
    "dial": "376",
    "emoji": "🇦🇩",
    "id": "5294215205763434181"
  },
  "AO": {
    "name": "Angola",
    "dial": "244",
    "emoji": "🇦🇴",
    "id": "5294516785482062829"
  },
  "AI": {
    "name": "Anguilla",
    "dial": "1264",
    "emoji": "🇦🇮",
    "id": "5292186323342350940"
  },
  "AG": {
    "name": "Antigua & Barbuda",
    "dial": "1268",
    "emoji": "🇦🇬",
    "id": "5294005972136647964"
  },
  "AR": {
    "name": "Argentina",
    "dial": "54",
    "emoji": "🇦🇷",
    "id": "5292208210495689627"
  },
  "AM": {
    "name": "Armenia",
    "dial": "374",
    "emoji": "🇦🇲",
    "id": "5291978717508164018"
  },
  "AW": {
    "name": "Aruba",
    "dial": "297",
    "emoji": "🇦🇼",
    "id": "5294007002928798927"
  },
  "AU": {
    "name": "Australia",
    "dial": "61",
    "emoji": "🇦🇺",
    "id": "5294444247779399477"
  },
  "AT": {
    "name": "Austria",
    "dial": "43",
    "emoji": "🇦🇹",
    "id": "5291975174160145850"
  },
  "AZ": {
    "name": "Azerbaijan",
    "dial": "994",
    "emoji": "🇦🇿",
    "id": "5294323533428579078"
  },
  "BS": {
    "name": "Bahamas",
    "dial": "1242",
    "emoji": "🇧🇸",
    "id": "5294031587321600012"
  },
  "BH": {
    "name": "Bahrain",
    "dial": "973",
    "emoji": "🇧🇭",
    "id": "5294108398516720753"
  },
  "BD": {
    "name": "Bangladesh",
    "dial": "880",
    "emoji": "🇧🇩",
    "id": "5291824687096027834"
  },
  "BB": {
    "name": "Barbados",
    "dial": "1246",
    "emoji": "🇧🇧",
    "id": "5294526187165471742"
  },
  "BY": {
    "name": "Belarus",
    "dial": "375",
    "emoji": "🇧🇾",
    "id": "5294134426018536120"
  },
  "BE": {
    "name": "Belgium",
    "dial": "32",
    "emoji": "🇧🇪",
    "id": "5291774466043435275"
  },
  "BZ": {
    "name": "Belize",
    "dial": "501",
    "emoji": "🇧🇿",
    "id": "5294171848068584842"
  },
  "BJ": {
    "name": "Benin",
    "dial": "229",
    "emoji": "🇧🇯",
    "id": "5293984969746566866"
  },
  "BT": {
    "name": "Bhutan",
    "dial": "975",
    "emoji": "🇧🇹",
    "id": "5294121983498277263"
  },
  "BO": {
    "name": "Bolivia",
    "dial": "591",
    "emoji": "🇧🇴",
    "id": "5294201479047957700"
  },
  "BW": {
    "name": "Botswana",
    "dial": "267",
    "emoji": "🇧🇼",
    "id": "5294026179957772585"
  },
  "BR": {
    "name": "Brazil",
    "dial": "55",
    "emoji": "🇧🇷",
    "id": "5291892229751723900"
  },
  "BN": {
    "name": "Brunei",
    "dial": "673",
    "emoji": "🇧🇳",
    "id": "5292098293692650297"
  },
  "BG": {
    "name": "Bulgaria",
    "dial": "359",
    "emoji": "🇧🇬",
    "id": "5294308947719640437"
  },
  "BF": {
    "name": "Burkina Faso",
    "dial": "226",
    "emoji": "🇧🇫",
    "id": "5294153164960848949"
  },
  "BI": {
    "name": "Burundi",
    "dial": "257",
    "emoji": "🇧🇮",
    "id": "5294051631933967760"
  },
  "KH": {
    "name": "Cambodia",
    "dial": "855",
    "emoji": "🇰🇭",
    "id": "5294225191562400452"
  },
  "CM": {
    "name": "Cameroon",
    "dial": "237",
    "emoji": "🇨🇲",
    "id": "5291997306126626950"
  },
  "US": {
    "name": "United States",
    "dial": "1",
    "emoji": "🇺🇸",
    "id": "5294244076533600593"
  },
  "CV": {
    "name": "Cape Verde",
    "dial": "238",
    "emoji": "🇨🇻",
    "id": "5292203503211535593"
  },
  "CF": {
    "name": "Central African Republic",
    "dial": "236",
    "emoji": "🇨🇫",
    "id": "5294210571493724819"
  },
  "TD": {
    "name": "Chad",
    "dial": "235",
    "emoji": "🇹🇩",
    "id": "5291780728105753403"
  },
  "CL": {
    "name": "Chile",
    "dial": "56",
    "emoji": "🇨🇱",
    "id": "5294231037012888049"
  },
  "CN": {
    "name": "China",
    "dial": "86",
    "emoji": "🇨🇳",
    "id": "5294068833277990704"
  },
  "CO": {
    "name": "Colombia",
    "dial": "57",
    "emoji": "🇨🇴",
    "id": "5294010206974397371"
  },
  "KM": {
    "name": "Comoros",
    "dial": "269",
    "emoji": "🇰🇲",
    "id": "5294351381996521508"
  },
  "CG": {
    "name": "Congo",
    "dial": "242",
    "emoji": "🇨🇬",
    "id": "5294035229453865597"
  },
  "CK": {
    "name": "Cook Islands",
    "dial": "682",
    "emoji": "🇨🇰",
    "id": "5292098684534675100"
  },
  "CR": {
    "name": "Costa Rica",
    "dial": "506",
    "emoji": "🇨🇷",
    "id": "5292063805105263554"
  },
  "CI": {
    "name": "Cote d Ivoire",
    "dial": "225",
    "emoji": "🇨🇮",
    "id": "5293991322003200135"
  },
  "HR": {
    "name": "Croatia",
    "dial": "385",
    "emoji": "🇭🇷",
    "id": "5291999676948569127"
  },
  "CU": {
    "name": "Cuba",
    "dial": "53",
    "emoji": "🇨🇺",
    "id": "5291963947115631526"
  },
  "CY": {
    "name": "Cyprus",
    "dial": "357",
    "emoji": "🇨🇾",
    "id": "5294062721539526918"
  },
  "CZ": {
    "name": "Czech Republic",
    "dial": "420",
    "emoji": "🇨🇿",
    "id": "5294242852467923382"
  },
  "DK": {
    "name": "Denmark",
    "dial": "45",
    "emoji": "🇩🇰",
    "id": "5294531860817268837"
  },
  "DJ": {
    "name": "Djibouti",
    "dial": "253",
    "emoji": "🇩🇯",
    "id": "5294127214768468283"
  },
  "DM": {
    "name": "Dominica",
    "dial": "1767",
    "emoji": "🇩🇲",
    "id": "5294485513825178032"
  },
  "DO": {
    "name": "Dominican Republic",
    "dial": "1809",
    "emoji": "🇩🇴",
    "id": "5294522197140857947"
  },
  "EC": {
    "name": "Ecuador",
    "dial": "593",
    "emoji": "🇪🇨",
    "id": "5292083733753517221"
  },
  "EG": {
    "name": "Egypt",
    "dial": "20",
    "emoji": "🇪🇬",
    "id": "5293992082212409502"
  },
  "SV": {
    "name": "El Salvador",
    "dial": "503",
    "emoji": "🇸🇻",
    "id": "5294337307388695687"
  },
  "GQ": {
    "name": "Equatorial Guinea",
    "dial": "240",
    "emoji": "🇬🇶",
    "id": "5292170045416297012"
  },
  "ER": {
    "name": "Eritrea",
    "dial": "291",
    "emoji": "🇪🇷",
    "id": "5291922054004625949"
  },
  "EE": {
    "name": "Estonia",
    "dial": "372",
    "emoji": "🇪🇪",
    "id": "5291951143818123103"
  },
  "ET": {
    "name": "Ethiopia",
    "dial": "251",
    "emoji": "🇪🇹",
    "id": "5292245976143124155"
  },
  "EU": {
    "name": "European Union",
    "dial": "388",
    "emoji": "🇪🇺",
    "id": "5291992809295861098"
  },
  "GI": {
    "name": "Gibraltar",
    "dial": "350",
    "emoji": "🇬🇮",
    "id": "5292055799286224027"
  },
  "GM": {
    "name": "Gambia",
    "dial": "220",
    "emoji": "🇬🇲",
    "id": "5294399820637688352"
  },
  "GL": {
    "name": "Greenland",
    "dial": "299",
    "emoji": "🇬🇱",
    "id": "5292014752283774878"
  },
  "FR": {
    "name": "France",
    "dial": "33",
    "emoji": "🇫🇷",
    "id": "5291817660529533837"
  },
  "GA": {
    "name": "Gabon",
    "dial": "241",
    "emoji": "🇬🇦",
    "id": "5294321325815389139"
  },
  "GE": {
    "name": "Georgia",
    "dial": "995",
    "emoji": "🇬🇪",
    "id": "5294349389131697267"
  },
  "DE": {
    "name": "Germany",
    "dial": "49",
    "emoji": "🇩🇪",
    "id": "5292013274815028523"
  },
  "GH": {
    "name": "Ghana",
    "dial": "233",
    "emoji": "🇬🇭",
    "id": "5294347396266873249"
  },
  "GR": {
    "name": "Greece",
    "dial": "30",
    "emoji": "🇬🇷",
    "id": "5291948395039054764"
  },
  "GW": {
    "name": "Guinea-Bissau",
    "dial": "245",
    "emoji": "🇬🇼",
    "id": "5294409819321550432"
  },
  "GT": {
    "name": "Guatemala",
    "dial": "502",
    "emoji": "🇬🇹",
    "id": "5294336633078831209"
  },
  "GN": {
    "name": "Guinea",
    "dial": "224",
    "emoji": "🇬🇳",
    "id": "5291892096607739008"
  },
  "GY": {
    "name": "Guyana",
    "dial": "592",
    "emoji": "🇬🇾",
    "id": "5292062692708736193"
  },
  "HT": {
    "name": "Haiti",
    "dial": "509",
    "emoji": "🇭🇹",
    "id": "5292045130587462814"
  },
  "HN": {
    "name": "Honduras",
    "dial": "504",
    "emoji": "🇭🇳",
    "id": "5291901034434682297"
  },
  "HK": {
    "name": "Hong Kong",
    "dial": "852",
    "emoji": "🇭🇰",
    "id": "5292166459118606932"
  },
  "HU": {
    "name": "Hungary",
    "dial": "36",
    "emoji": "🇭🇺",
    "id": "5294229581018975260"
  },
  "IS": {
    "name": "Iceland",
    "dial": "354",
    "emoji": "🇮🇸",
    "id": "5294354358408859664"
  },
  "IN": {
    "name": "India",
    "dial": "91",
    "emoji": "🇮🇳",
    "id": "5291933173674957761"
  },
  "IR": {
    "name": "Iran",
    "dial": "98",
    "emoji": "🇮🇷",
    "id": "5294220170745630736"
  },
  "IQ": {
    "name": "Iraq",
    "dial": "964",
    "emoji": "🇮🇶",
    "id": "5294325010897327367"
  },
  "IE": {
    "name": "Ireland",
    "dial": "353",
    "emoji": "🇮🇪",
    "id": "5294471971793293647"
  },
  "GB": {
    "name": "United Kingdom",
    "dial": "44",
    "emoji": "🇬🇧",
    "id": "5293993521026453119"
  },
  "IL": {
    "name": "Israel",
    "dial": "972",
    "emoji": "🇮🇱",
    "id": "5294069056616289553"
  },
  "IT": {
    "name": "Italy",
    "dial": "39",
    "emoji": "🇮🇹",
    "id": "5291826830284709120"
  },
  "JM": {
    "name": "Jamaica",
    "dial": "1876",
    "emoji": "🇯🇲",
    "id": "5294505107465982830"
  },
  "JP": {
    "name": "Japan",
    "dial": "81",
    "emoji": "🇯🇵",
    "id": "5291799063321139445"
  },
  "JO": {
    "name": "Jordan",
    "dial": "962",
    "emoji": "🇯🇴",
    "id": "5291988613112814801"
  },
  "RU": {
    "name": "Russia",
    "dial": "7",
    "emoji": "🇷🇺",
    "id": "5294335323113807278"
  },
  "KE": {
    "name": "Kenya",
    "dial": "254",
    "emoji": "🇰🇪",
    "id": "5292111852904416801"
  },
  "KI": {
    "name": "Kiribati",
    "dial": "686",
    "emoji": "🇰🇮",
    "id": "5294538934628405146"
  },
  "KP": {
    "name": "North Korea",
    "dial": "850",
    "emoji": "🇰🇵",
    "id": "5294193812531333564"
  },
  "KR": {
    "name": "South Korea",
    "dial": "82",
    "emoji": "🇰🇷",
    "id": "5294408281723262763"
  },
  "KW": {
    "name": "Kuwait",
    "dial": "965",
    "emoji": "🇰🇼",
    "id": "5292066437920218075"
  },
  "KG": {
    "name": "Kyrgyzstan",
    "dial": "996",
    "emoji": "🇰🇬",
    "id": "5292091954320922577"
  },
  "LA": {
    "name": "Laos",
    "dial": "856",
    "emoji": "🇱🇦",
    "id": "5291981530711746037"
  },
  "LV": {
    "name": "Latvia",
    "dial": "371",
    "emoji": "🇱🇻",
    "id": "5292236016113966127"
  },
  "LB": {
    "name": "Lebanon",
    "dial": "961",
    "emoji": "🇱🇧",
    "id": "5294193108156699621"
  },
  "LS": {
    "name": "Lesotho",
    "dial": "266",
    "emoji": "🇱🇸",
    "id": "5292040693886247604"
  },
  "LR": {
    "name": "Liberia",
    "dial": "231",
    "emoji": "🇱🇷",
    "id": "5291793810576137439"
  },
  "LY": {
    "name": "Libya",
    "dial": "218",
    "emoji": "🇱🇾",
    "id": "5291858711826946840"
  },
  "LI": {
    "name": "Liechtenstein",
    "dial": "423",
    "emoji": "🇱🇮",
    "id": "5292048742654957785"
  },
  "LT": {
    "name": "Lithuania",
    "dial": "370",
    "emoji": "🇱🇹",
    "id": "5294343084119708700"
  },
  "LU": {
    "name": "Luxembourg",
    "dial": "352",
    "emoji": "🇱🇺",
    "id": "5294423709245787718"
  },
  "MK": {
    "name": "Macedonia",
    "dial": "389",
    "emoji": "🇲🇰",
    "id": "5294023611567332075"
  },
  "MG": {
    "name": "Madagascar",
    "dial": "261",
    "emoji": "🇲🇬",
    "id": "5291991568050312348"
  },
  "MW": {
    "name": "Malawi",
    "dial": "265",
    "emoji": "🇲🇼",
    "id": "5294241881805312589"
  },
  "MY": {
    "name": "Malaysia",
    "dial": "60",
    "emoji": "🇲🇾",
    "id": "5291858351049696702"
  },
  "MV": {
    "name": "Maldives",
    "dial": "960",
    "emoji": "🇲🇻",
    "id": "5292004203844097218"
  },
  "ML": {
    "name": "Mali",
    "dial": "223",
    "emoji": "🇲🇱",
    "id": "5292086972158858331"
  },
  "MT": {
    "name": "Malta",
    "dial": "356",
    "emoji": "🇲🇹",
    "id": "5294532213004588353"
  },
  "MH": {
    "name": "Marshall Islands",
    "dial": "692",
    "emoji": "🇲🇭",
    "id": "5294180730060954484"
  },
  "MR": {
    "name": "Mauritania",
    "dial": "222",
    "emoji": "🇲🇷",
    "id": "5294429743674840973"
  },
  "MU": {
    "name": "Mauritius",
    "dial": "230",
    "emoji": "🇲🇺",
    "id": "5294127824653797277"
  },
  "MX": {
    "name": "Mexico",
    "dial": "52",
    "emoji": "🇲🇽",
    "id": "5294535073452809778"
  },
  "FM": {
    "name": "Micronesia",
    "dial": "691",
    "emoji": "🇫🇲",
    "id": "5291838156113470124"
  },
  "MD": {
    "name": "Moldova",
    "dial": "373",
    "emoji": "🇲🇩",
    "id": "5294158486425325375"
  },
  "MC": {
    "name": "Monaco",
    "dial": "377",
    "emoji": "🇲🇨",
    "id": "5294378161117614233"
  },
  "MN": {
    "name": "Mongolia",
    "dial": "976",
    "emoji": "🇲🇳",
    "id": "5294316532631883496"
  },
  "MA": {
    "name": "Morocco",
    "dial": "212",
    "emoji": "🇲🇦",
    "id": "5292108962391414885"
  },
  "MZ": {
    "name": "Mozambique",
    "dial": "258",
    "emoji": "🇲🇿",
    "id": "5294086708931874940"
  },
  "MM": {
    "name": "Myanmar",
    "dial": "95",
    "emoji": "🇲🇲",
    "id": "5294254478944393569"
  },
  "NA": {
    "name": "Namibia",
    "dial": "264",
    "emoji": "🇳🇦",
    "id": "5292021761670404922"
  },
  "NR": {
    "name": "Nauru",
    "dial": "674",
    "emoji": "🇳🇷",
    "id": "5294463274484521342"
  },
  "NP": {
    "name": "Nepal",
    "dial": "977",
    "emoji": "🇳🇵",
    "id": "5294458756178924088"
  },
  "NL": {
    "name": "Netherlands",
    "dial": "31",
    "emoji": "🇳🇱",
    "id": "5291917797692042265"
  },
  "NZ": {
    "name": "New Zealand",
    "dial": "64",
    "emoji": "🇳🇿",
    "id": "5294189019347833274"
  },
  "NI": {
    "name": "Nicaragua",
    "dial": "505",
    "emoji": "🇳🇮",
    "id": "5294240825243358100"
  },
  "NE": {
    "name": "Niger",
    "dial": "227",
    "emoji": "🇳🇪",
    "id": "5291809418487290691"
  },
  "NG": {
    "name": "Nigeria",
    "dial": "234",
    "emoji": "🇳🇬",
    "id": "5294456308047563965"
  },
  "NU": {
    "name": "Niue",
    "dial": "683",
    "emoji": "🇳🇺",
    "id": "5294471336138134209"
  },
  "NO": {
    "name": "Norway",
    "dial": "47",
    "emoji": "🇳🇴",
    "id": "5291761718580502030"
  },
  "OM": {
    "name": "Oman",
    "dial": "968",
    "emoji": "🇴🇲",
    "id": "5291813666209946812"
  },
  "PK": {
    "name": "Pakistan",
    "dial": "92",
    "emoji": "🇵🇰",
    "id": "5291825606219029010"
  },
  "PS": {
    "name": "Palestine",
    "dial": "970",
    "emoji": "🇵🇸",
    "id": "5294289826525238172"
  },
  "PA": {
    "name": "Panama",
    "dial": "507",
    "emoji": "🇵🇦",
    "id": "5291959935616178405"
  },
  "PG": {
    "name": "Papua New Guinea",
    "dial": "675",
    "emoji": "🇵🇬",
    "id": "5291917995260533077"
  },
  "PY": {
    "name": "Paraguay",
    "dial": "595",
    "emoji": "🇵🇾",
    "id": "5294525611639852679"
  },
  "PH": {
    "name": "Philippines",
    "dial": "63",
    "emoji": "🇵🇭",
    "id": "5291798075478661634"
  },
  "PE": {
    "name": "Peru",
    "dial": "51",
    "emoji": "🇵🇪",
    "id": "5292099427564018941"
  },
  "PL": {
    "name": "Poland",
    "dial": "48",
    "emoji": "🇵🇱",
    "id": "5292190970496963836"
  },
  "PT": {
    "name": "Portugal",
    "dial": "351",
    "emoji": "🇵🇹",
    "id": "5294436555492973610"
  },
  "PR": {
    "name": "Puerto Rico",
    "dial": "1787",
    "emoji": "🇵🇷",
    "id": "5292121516580820347"
  },
  "QA": {
    "name": "Qatar",
    "dial": "974",
    "emoji": "🇶🇦",
    "id": "5292166360334357676"
  },
  "RO": {
    "name": "Romania",
    "dial": "40",
    "emoji": "🇷🇴",
    "id": "5294107724206856227"
  },
  "RW": {
    "name": "Rwanda",
    "dial": "250",
    "emoji": "🇷🇼",
    "id": "5294191265615729158"
  },
  "SM": {
    "name": "San Marino",
    "dial": "378",
    "emoji": "🇸🇲",
    "id": "5292147350809106831"
  },
  "ST": {
    "name": "Sao Tome & Principe",
    "dial": "239",
    "emoji": "🇸🇹",
    "id": "5292183188016222701"
  },
  "SA": {
    "name": "Saudi Arabia",
    "dial": "966",
    "emoji": "🇸🇦",
    "id": "5294163983983463099"
  },
  "SN": {
    "name": "Senegal",
    "dial": "221",
    "emoji": "🇸🇳",
    "id": "5292087023698466689"
  },
  "RS": {
    "name": "Serbia",
    "dial": "381",
    "emoji": "🇷🇸",
    "id": "5294458584380230360"
  },
  "SC": {
    "name": "Seychelles",
    "dial": "248",
    "emoji": "🇸🇨",
    "id": "5291891186074672309"
  },
  "SL": {
    "name": "Sierra Leone",
    "dial": "232",
    "emoji": "🇸🇱",
    "id": "5294494314213167952"
  },
  "SG": {
    "name": "Singapore",
    "dial": "65",
    "emoji": "🇸🇬",
    "id": "5294451304410663668"
  },
  "SK": {
    "name": "Slovakia",
    "dial": "421",
    "emoji": "🇸🇰",
    "id": "5294538440707166931"
  },
  "SI": {
    "name": "Slovenia",
    "dial": "386",
    "emoji": "🇸🇮",
    "id": "5294279359689938006"
  },
  "SB": {
    "name": "Solomon Islands",
    "dial": "677",
    "emoji": "🇸🇧",
    "id": "5294283890880433237"
  },
  "SO": {
    "name": "Somalia",
    "dial": "252",
    "emoji": "🇸🇴",
    "id": "5294058817414255960"
  },
  "ZA": {
    "name": "South Africa",
    "dial": "27",
    "emoji": "🇿🇦",
    "id": "5294325281480266304"
  },
  "ES": {
    "name": "Spain",
    "dial": "34",
    "emoji": "🇪🇸",
    "id": "5294513087515216901"
  },
  "LK": {
    "name": "Sri Lanka",
    "dial": "94",
    "emoji": "🇱🇰",
    "id": "5292102670264328257"
  },
  "SD": {
    "name": "Sudan",
    "dial": "249",
    "emoji": "🇸🇩",
    "id": "5294177148058228060"
  },
  "SR": {
    "name": "Suriname",
    "dial": "597",
    "emoji": "🇸🇷",
    "id": "5294396668131692138"
  },
  "SZ": {
    "name": "Swaziland",
    "dial": "268",
    "emoji": "🇸🇿",
    "id": "5294312482477724867"
  },
  "SE": {
    "name": "Sweden",
    "dial": "46",
    "emoji": "🇸🇪",
    "id": "5291737091238026321"
  },
  "CH": {
    "name": "Switzerland",
    "dial": "41",
    "emoji": "🇨🇭",
    "id": "5291791748991835084"
  },
  "SY": {
    "name": "Syria",
    "dial": "963",
    "emoji": "🇸🇾",
    "id": "5294013428199869487"
  },
  "TW": {
    "name": "Taiwan",
    "dial": "886",
    "emoji": "🇹🇼",
    "id": "5294095745543069603"
  },
  "TJ": {
    "name": "Tajikistan",
    "dial": "992",
    "emoji": "🇹🇯",
    "id": "5294120269806328883"
  },
  "TZ": {
    "name": "Tanzania",
    "dial": "255",
    "emoji": "🇹🇿",
    "id": "5292146096678658977"
  },
  "TH": {
    "name": "Thailand",
    "dial": "66",
    "emoji": "🇹🇭",
    "id": "5293994384314882755"
  },
  "TG": {
    "name": "Togo",
    "dial": "228",
    "emoji": "🇹🇬",
    "id": "5294097669688415562"
  },
  "TO": {
    "name": "Tonga",
    "dial": "676",
    "emoji": "🇹🇴",
    "id": "5294283689016973348"
  },
  "TT": {
    "name": "Trinidad & Tobago",
    "dial": "1868",
    "emoji": "🇹🇹",
    "id": "5294362935458548705"
  },
  "TN": {
    "name": "Tunisia",
    "dial": "216",
    "emoji": "🇹🇳",
    "id": "5294484680601521871"
  },
  "TR": {
    "name": "Turkey",
    "dial": "90",
    "emoji": "🇹🇷",
    "id": "5293993400767367408"
  },
  "TM": {
    "name": "Turkmenistan",
    "dial": "993",
    "emoji": "🇹🇲",
    "id": "5294098958178603764"
  },
  "TC": {
    "name": "Turks & Caicos",
    "dial": "1649",
    "emoji": "🇹🇨",
    "id": "5294320866253884749"
  },
  "UG": {
    "name": "Uganda",
    "dial": "256",
    "emoji": "🇺🇬",
    "id": "5294192317882716626"
  },
  "AE": {
    "name": "UAE",
    "dial": "971",
    "emoji": "🇦🇪",
    "id": "5294314831824835370"
  },
  "UA": {
    "name": "Ukraine",
    "dial": "380",
    "emoji": "🇺🇦",
    "id": "5294263837678131580"
  },
  "VU": {
    "name": "Vanuatu",
    "dial": "678",
    "emoji": "🇻🇺",
    "id": "5294448585696368047"
  },
  "UZ": {
    "name": "Uzbekistan",
    "dial": "998",
    "emoji": "🇺🇿",
    "id": "5294217645304864345"
  },
  "UY": {
    "name": "Uruguay",
    "dial": "598",
    "emoji": "🇺🇾",
    "id": "5291928449210932974"
  },
  "VE": {
    "name": "Venezuela",
    "dial": "58",
    "emoji": "🇻🇪",
    "id": "5294476442854247878"
  },
  "VN": {
    "name": "Vietnam",
    "dial": "84",
    "emoji": "🇻🇳",
    "id": "5294235963340379688"
  },
  "VI": {
    "name": "US Virgin Islands",
    "dial": "1340",
    "emoji": "🇻🇮",
    "id": "5294228039125718124"
  },
  "YE": {
    "name": "Yemen",
    "dial": "967",
    "emoji": "🇾🇪",
    "id": "5294058972033076492"
  },
  "ZM": {
    "name": "Zambia",
    "dial": "260",
    "emoji": "🇿🇲",
    "id": "5294100109229838880"
  },
  "ZW": {
    "name": "Zimbabwe",
    "dial": "263",
    "emoji": "🇿🇼",
    "id": "5294422158762592930"
  },
  "ID": {
    "name": "Indonesia",
    "dial": "62",
    "emoji": "🇮🇩",
    "id": "5224405893960969756"
  }
}


def get_country_flag(country_code: Optional[str], fallback: str = "🌐") -> str:
    """
    Returns custom premium animated flag emoji for a country code (e.g., 'BD', 'US', 'GB').
    Falls back to regular emoji or fallback string if country not found.
    """
    if not country_code:
        return fallback
    clean_code = country_code.strip().upper()
    info = COUNTRY_FLAGS.get(clean_code)
    if info and info.get("id"):
        return custom_emoji(info.get("emoji", "🏳️"), info["id"])
    return fallback


def get_country_name(country_code: Optional[str]) -> str:
    """Returns friendly country name from ISO code."""
    if not country_code:
        return "Unknown"
    info = COUNTRY_FLAGS.get(country_code.strip().upper())
    return info["name"] if info else country_code


class CustomMarkdownParser:
    """
    Telethon-compatible Markdown parser that recognizes Telegram custom emojis
    in [emoji](tg://emoji?id=12345) format and turns them into MessageEntityCustomEmoji.
    """
    @staticmethod
    def parse(text: str):
        if not text:
            return text, []

        clean_text, entities = tmd.parse(text)
        new_entities = []
        for ent in entities:
            if hasattr(ent, 'url') and ent.url and ent.url.startswith('tg://emoji?id='):
                raw_id = ent.url.split('tg://emoji?id=')[1]
                if raw_id.isdigit():
                    new_entities.append(MessageEntityCustomEmoji(
                        offset=ent.offset,
                        length=ent.length,
                        document_id=int(raw_id)
                    ))
                    continue
            new_entities.append(ent)
        return clean_text, new_entities

    @staticmethod
    def unparse(text: str, entities):
        return tmd.unparse(text, entities)
