"""Tools the model can use while it writes a text (the "ask" process). The engine wrote every
one, so these are the only things the model can do.

To add one: write a function that takes the arguments and returns text, and add it to TOOLS
with a description the model can read.
"""
import json
import urllib.parse
import urllib.request
from datetime import date

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
# What the forecast's weather codes mean (the World Meteorological Organization's list).
SKIES = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
         51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
         71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
         82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
         96: "thunderstorms with hail", 99: "thunderstorms with hail"}


def fetch(url, params):
    """GET a public JSON page. Only what's in `params` leaves this Mac."""
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "subroutiner"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def weather(place):
    """Today's and tomorrow's forecast for a place, from Open-Meteo (free, no account)."""
    found = fetch(GEOCODE, {"name": place, "count": 1, "language": "en", "format": "json"}).get("results")
    if not found:
        return f"no place called {place!r} was found"
    spot = found[0]
    daily = fetch(FORECAST, {
        "latitude": spot["latitude"], "longitude": spot["longitude"], "timezone": "auto", "forecast_days": 2,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph"})["daily"]
    lines = [", ".join(part for part in (spot["name"], spot.get("admin1"), spot.get("country")) if part)]
    for i, day in enumerate(daily["time"]):
        lines.append(f"{date.fromisoformat(day).strftime('%A %b %d')}: {SKIES.get(daily['weather_code'][i], 'unknown')}, "
                     f"high {round(daily['temperature_2m_max'][i])}°F, low {round(daily['temperature_2m_min'][i])}°F, "
                     f"{daily['precipitation_probability_max'][i]}% chance of rain or snow, "
                     f"wind up to {round(daily['wind_speed_10m_max'][i])} mph")
    return "\n".join(lines)


TOOLS = {
    "weather": (weather, "Today's and tomorrow's weather forecast for a place.",
                {"place": {"type": "string", "description": "A city or town, like 'New York City'."}}),
}


def schemas():
    """The tools as the model is told about them."""
    return [{"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": list(properties)}}}
            for name, (_, description, properties) in TOOLS.items()]


def run(name, arguments):
    """Run one tool. A failure comes back as words, so the model can say so and not guess."""
    try:
        return TOOLS[name][0](**arguments)
    except Exception as e:   # the weather service down, a made-up tool name, wrong arguments
        return f"error: the {name} tool failed ({type(e).__name__})"
