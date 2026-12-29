"""One primary category per OSM primitive. Separate entrances from stations."""
KEYS = ("building", "highway", "railway", "public_transport", "shop", "amenity",
        "healthcare", "leisure", "landuse", "natural", "waterway", "sport")


def category(t):
    if t.get("access") == "no" and t.get("highway"):
        return None
    rail, highway = t.get("railway"), t.get("highway")
    amenity, leisure = t.get("amenity"), t.get("leisure")
    if rail == "subway_entrance":
        return "entrance"
    if (rail == "station" or t.get("public_transport") == "station") and (
        t.get("station") == "subway" or t.get("subway") == "yes"
    ):
        return "metro"
    if highway == "bus_stop" or rail == "tram_stop" or t.get("public_transport") == "platform":
        return "stop"
    if t.get("shop")=="mall":
        return "mall"
    if t.get("shop") in {"supermarket", "convenience", "grocery", "greengrocer"}:
        return "grocery"
    if amenity == "pharmacy" or t.get("healthcare") == "pharmacy":
        return "pharmacy"
    if amenity in {"hospital", "clinic", "dentist", "doctors"} or t.get("healthcare") in {
        "clinic", "hospital", "dentist", "doctor", "centre", "laboratory"
    }:
        return "health"
    if amenity in {"school", "kindergarten", "parking"}:
        return amenity
    if amenity in {"restaurant", "cafe"}:
        return "food"
    if leisure == "pitch" and set(t.get("sport", "").split(";")) & {"soccer", "football", "futsal"}:
        return "football"
    if leisure in {"sports_centre", "fitness_centre", "pitch", "stadium", "fitness_station"}:
        return "sport"
    if leisure in {"park", "garden"}:
        return "park"
    if t.get("natural") == "water" or t.get("waterway") == "riverbank":
        return "water"
    if t.get("landuse") == "industrial":
        return "industrial"
    if t.get("building") in {"apartments", "residential", "house", "detached",
                             "terrace", "semidetached_house", "dormitory"}:
        return "residential"
    if highway in {"path", "pedestrian", "steps", "footway"}:
        return "foot"
    if highway in {"residential", "living_street", "service", "unclassified", "track",
                   "cycleway", "road", "motorway", "trunk", "primary", "secondary",
                   "tertiary", "motorway_link", "trunk_link", "primary_link",
                   "secondary_link", "tertiary_link"}:
        return "road"
    return None
