"""Which OpenStreetMap types we look at, and which category of the app they belong to."""


def shops(*values):
    return {f"shop={v}" for v in values}


# First hit decides the category of a chain that nobody has described by hand.
CATEGORY_OF = {}
for category, types in {
    "groceries": shops("supermarket", "convenience", "greengrocer", "butcher", "deli", "beverages", "alcohol", "wine",
                       "frozen_food", "health_food", "cheese", "seafood", "dairy", "nuts", "spices", "general",
                       "country_store", "wholesale", "kiosk", "food", "farm"),
    "drugstore": shops("chemist", "nutrition_supplements", "herbalist") | {"amenity=pharmacy"},
    "electronics": shops("electronics", "computer", "mobile_phone", "mobile_phone_accessories", "telecommunication",
                         "hifi", "appliance", "camera", "photo", "printer_ink", "electrical", "vacuum_cleaner"),
    "fashion": shops("clothes", "shoes", "department_store", "jewelry", "watches", "bag", "fashion_accessories",
                     "boutique", "leather", "baby_goods", "fabric", "second_hand", "charity", "mall"),
    "books": shops("books", "stationery", "newsagent"),
    "home": shops("furniture", "interior_decoration", "houseware", "bed", "variety_store", "gift", "pet", "kitchen",
                  "household_linen", "carpet", "curtain", "lighting", "candles", "florist", "bathroom_furnishing",
                  "pottery", "antiques", "window_blind"),
    "diy": shops("doityourself", "hardware", "garden_centre", "paint", "tiles", "trade", "agrarian", "flooring",
                 "power_tools"),
    "sports": shops("sports", "outdoor", "bicycle", "fishing", "golf", "ski", "hunting"),
    "beauty": shops("cosmetics", "perfumery", "optician", "beauty", "hairdresser", "hairdresser_supply", "massage"),
    "leisure": shops("toys", "video_games", "games", "music", "musical_instrument", "video", "party", "art", "craft",
                     "model", "anime", "erotic")
    | {"amenity=cinema", "leisure=bowling_alley", "leisure=trampoline_park", "leisure=indoor_play",
       "leisure=amusement_arcade", "leisure=miniature_golf", "leisure=escape_game", "tourism=theme_park"},
    "food": shops("bakery", "pastry", "confectionery", "chocolate", "coffee", "tea", "ice_cream")
    | {"amenity=restaurant", "amenity=fast_food", "amenity=cafe", "amenity=ice_cream", "amenity=bar", "amenity=pub",
       "amenity=food_court"},
    "travel": shops("travel_agency", "ticket") | {"amenity=fuel", "tourism=hotel", "tourism=hostel", "tourism=motel"},
}.items():
    for t in types:
        CATEGORY_OF[t] = category

# Types under which the shops of a category are mapped as well.
ALLOWED = {
    "groceries": shops("supermarket", "convenience", "department_store"),
    "drugstore": shops("chemist", "department_store"),
    "electronics": shops("electronics", "computer"),
    "fashion": shops("clothes", "shoes", "department_store", "jewelry", "bag", "fashion_accessories", "boutique",
                     "sports", "variety_store"),
    "books": shops("books"),
    "home": shops("furniture", "interior_decoration", "houseware", "bed", "variety_store", "department_store", "gift",
                  "pet", "kitchen", "coffee"),
    "diy": shops("doityourself", "garden_centre", "hardware"),
    "sports": shops("sports", "outdoor", "clothes", "shoes"),
    "beauty": shops("cosmetics", "perfumery", "optician"),
    "leisure": shops("toys", "video_games") | {"amenity=cinema"},
    "food": {"amenity=restaurant", "amenity=fast_food", "amenity=cafe"} | shops("coffee"),
    "travel": shops("travel_agency", "ticket"),
}
FUEL = {"amenity=fuel"} | shops("convenience", "kiosk")

# Chains whose voucher is not known to be valid in all of their formats. Beverage markets, DIY stores of a
# supermarket chain and the like stay out.
ONLY = {
    "rewe": ALLOWED["groceries"], "edeka": ALLOWED["groceries"], "nettomd": ALLOWED["groceries"],
    "globus": ALLOWED["groceries"], "ikea": ALLOWED["home"], "budni": shops("chemist"),
    "deutschebahn": shops("ticket"), "flixbus": shops("ticket", "travel_agency"),
}

KEYS = ("shop", "amenity", "leisure", "tourism")


def types_of(tags):
    """Known types of an object. A tag may list several values."""
    found = (f"{k}={v.strip()}" for k in KEYS if k in tags for v in tags[k].split(";"))
    return [t for t in found if t in CATEGORY_OF]


def allowed_types(key, category, listed):
    """Types that count as a shop of this chain. `listed`: its types in the name-suggestion-index."""
    if key in ONLY:
        return ONLY[key]
    allowed = ALLOWED.get(category, set()) | listed
    if not allowed:  # An online brand that NSI does not know, with pick-up shops for example.
        return set(CATEGORY_OF)
    if category != "drugstore":
        allowed = allowed - {"amenity=pharmacy"}
    return allowed | FUEL if "amenity=fuel" in listed and category == "travel" else allowed
