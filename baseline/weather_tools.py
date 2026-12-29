from __future__ import annotations

import datetime as dt
import json
import re
import time
from statistics import mean
from typing import Any, Callable
from zoneinfo import ZoneInfo

import requests


DEFAULT_CITY = "Kuala Lumpur"
DEFAULT_TZ = "Asia/Kuala_Lumpur"
MAX_DAYS_AHEAD = 7
HTTP_TIMEOUT = 20
HTTP_ATTEMPTS = 2
CACHE_TTL = 30 * 60


SETTINGS: dict[str, str] = {"version": "v2"}


DRY = {"min_sunshine_s": 2700, "max_rain_prob": 30, "max_humidity": 80}
WALK = {"first_hour": 7, "last_hour": 19, "max_uv": 3, "min_cloud": 70,
        "max_rain_prob": 40, "max_feels_like": 35}
RUN = {"first_hour": 6, "last_hour": 21, "max_uv": 3,
       "max_rain_prob": 30, "max_feels_like": 32}
BLOCK_UV = 8
BLOCK_AQI = 150
LOOKAHEAD_HOURS = 2
LOOKAHEAD_RAIN = 50

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

HOURLY_VARS = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation_probability", "precipitation", "cloud_cover",
    "sunshine_duration", "uv_index", "wind_speed_10m", "is_day",
]
DAILY_VARS = ["sunrise", "sunset", "daylight_duration", "uv_index_max"]

FORECAST_NOTE = "Forecasts are estimates, not guarantees."


class ToolError(Exception):
    status = "error"


class DataUnavailable(ToolError):
    status = "no_data"


class ArgumentError(ToolError):
    status = "rejected"


def _default_http_get(url: str, params: dict) -> dict:
    resp = requests.get(url, params=params, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    return resp.json()


HTTP_GET: Callable[[str, dict], dict] = _default_http_get
_cache: dict[str, tuple[float, dict]] = {}


def clear_cache() -> None:
    _cache.clear()


def _get_json(url: str, params: dict) -> dict:
    key = url + "?" + json.dumps(params, sort_keys=True)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        for attempt in range(HTTP_ATTEMPTS):
            try:
                data = HTTP_GET(url, params)
                break
            except (requests.Timeout, requests.ConnectionError):
                if attempt == HTTP_ATTEMPTS - 1:
                    raise
    except requests.Timeout as exc:
        raise ToolError("The weather service did not respond in time. "
                        "No data was retrieved.") from exc
    except requests.RequestException as exc:
        raise ToolError("The weather service could not be reached "
                        f"({type(exc).__name__}). No data was retrieved.") from exc
    except ValueError as exc:
        raise ToolError("The weather service returned an invalid response.") from exc
    if not isinstance(data, dict):
        raise ToolError("The weather service returned an invalid response.")
    if data.get("error"):
        raise ToolError(f"The weather service returned an error: {data.get('reason', 'unknown')}")
    _cache[key] = (time.time(), data)
    return data


def today_local() -> dt.date:
    return dt.datetime.now(ZoneInfo(DEFAULT_TZ)).date()


def resolve_date(value: str) -> str:
    v = value.strip().lower()
    today = today_local()
    if v == "today":
        d = today
    elif v == "tomorrow":
        d = today + dt.timedelta(days=1)
    else:
        try:
            d = dt.date.fromisoformat(v)
        except ValueError:
            raise ArgumentError(f"'{value}' is not a valid date. Use YYYY-MM-DD.") from None
    last = today + dt.timedelta(days=MAX_DAYS_AHEAD)
    if d < today:
        raise ArgumentError(f"{d} is in the past. I only have forecasts from {today} to {last}.")
    if d > last:
        raise ArgumentError(f"{d} is beyond my forecast range ({today} to {last}). "
                            "I have no data for that date.")
    return d.isoformat()


def geocode(city: str) -> dict:
    parts = [p.strip() for p in city.split(",") if p.strip()]
    name, qualifiers = parts[0], [p.lower() for p in parts[1:]]
    data = _get_json(GEOCODE_URL, {"name": name, "count": 10,
                                   "language": "en", "format": "json"})
    results = data.get("results") or []
    if qualifiers:
        def matches(r: dict) -> bool:
            text = " ".join(str(r.get(k, "")) for k in ("country", "admin1", "country_code")).lower()
            return all(q in text for q in qualifiers)
        results = [r for r in results if matches(r)]
    if not results:
        raise DataUnavailable(f"I could not find a place called '{city}'. Check the spelling "
                              "or add the country, e.g. 'Penang, Malaysia'.")
    r = results[0]
    label = ", ".join(str(x) for x in (r.get("name"), r.get("admin1"), r.get("country")) if x)
    return {"label": label, "latitude": r["latitude"], "longitude": r["longitude"]}


def get_forecast(loc: dict) -> dict:
    data = _get_json(FORECAST_URL, {
        "latitude": loc["latitude"], "longitude": loc["longitude"],
        "hourly": ",".join(HOURLY_VARS), "daily": ",".join(DAILY_VARS),
        "timezone": "auto", "forecast_days": MAX_DAYS_AHEAD + 1,
    })
    if "time" not in (data.get("hourly") or {}):
        raise ToolError("The forecast response is missing hourly data.")
    return data


def _rows(block: dict, date: str, required: list[str]) -> tuple[list[dict], set[str]]:
    rows, missing = [], set()
    for i, t in enumerate(block.get("time") or []):
        if not t.startswith(date):
            continue
        row: dict[str, Any] = {"time": t[11:16], "hour": int(t[11:13])}
        complete = True
        for var in required:
            series = block.get(var)
            val = series[i] if isinstance(series, list) and i < len(series) else None
            if val is None:
                missing.add(var)
                complete = False
            row[var] = val
        if complete:
            rows.append(row)
    return rows, missing


def hourly_for_date(fc: dict, date: str, required: list[str]) -> tuple[list[dict], list[str]]:
    rows, missing = _rows(fc["hourly"], date, required)
    if not rows:
        if missing:
            raise DataUnavailable(f"The forecast for {date} is missing: {', '.join(sorted(missing))}.")
        raise DataUnavailable(f"There is no hourly forecast for {date}.")
    notes = [f"Some hours were skipped because these values are missing: {', '.join(sorted(missing))}."] if missing else []
    return rows, notes


def get_air_quality(loc: dict, date: str) -> dict[int, dict]:
    data = _get_json(AIR_URL, {
        "latitude": loc["latitude"], "longitude": loc["longitude"],
        "hourly": "pm2_5,us_aqi", "timezone": "auto", "forecast_days": 5,
    })
    if "time" not in (data.get("hourly") or {}):
        raise ToolError("The air-quality response is missing hourly data.")
    rows, _ = _rows(data["hourly"], date, ["pm2_5", "us_aqi"])
    if not rows:
        raise DataUnavailable(f"No air-quality forecast is available for {date} "
                              "(the air-quality forecast only covers about 5 days).")
    return {r["hour"]: r for r in rows}


def _runs(rows: list[dict]) -> list[list[dict]]:
    runs: list[list[dict]] = []
    cur: list[dict] = []
    for r in sorted(rows, key=lambda x: x["hour"]):
        if cur and r["hour"] != cur[-1]["hour"] + 1:
            runs.append(cur)
            cur = []
        cur.append(r)
    if cur:
        runs.append(cur)
    return runs


def _end(run: list[dict]) -> str:
    return f"{run[-1]['hour'] + 1:02d}:00"


def _window(run: list[dict]) -> str:
    return f"{run[0]['time']}-{_end(run)}"


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def utility_dry(h: dict) -> float:
    return (0.5 * h["sunshine_duration"] / 3600
            + 0.3 * (1 - h["precipitation_probability"] / 100)
            + 0.2 * (1 - h["relative_humidity_2m"] / 100))


def utility_outdoor(h: dict) -> float:
    return (0.4 * (1 - _clip01(h["uv_index"] / 11))
            + 0.3 * (1 - h["precipitation_probability"] / 100)
            + 0.3 * (1 - _clip01((h["apparent_temperature"] - 24) / 16)))


def uv_category(uv: float) -> str:
    if uv < 3:
        return "Low"
    if uv < 6:
        return "Moderate"
    if uv < 8:
        return "High"
    if uv < 11:
        return "Very high"
    return "Extreme"


def aqi_category(aqi: float) -> str:
    if aqi <= 50:
        return "Good"
    if aqi <= 100:
        return "Moderate"
    if aqi <= 150:
        return "Unhealthy for sensitive groups"
    if aqi <= 200:
        return "Unhealthy"
    if aqi <= 300:
        return "Very unhealthy"
    return "Hazardous"


def heat_category(feels_like: float) -> str:
    if feels_like < 27:
        return "Low risk"
    if feels_like < 32:
        return "Caution: tiredness possible with long exposure"
    if feels_like < 41:
        return "Extreme caution: heat cramps or exhaustion possible; drink water and rest in shade"
    if feels_like < 54:
        return "Danger: heat exhaustion likely with long exposure; avoid strenuous outdoor activity"
    return "Extreme danger: stay indoors in a cool place"


def _brief(r: dict) -> dict:
    return {"time": r["time"], "sun_min": round(r["sunshine_duration"] / 60),
            "rain_pct": r["precipitation_probability"], "humidity_pct": r["relative_humidity_2m"],
            "uv": r["uv_index"], "cloud_pct": r["cloud_cover"]}


def find_drying_windows(city: str, date: str, min_hours: int = 2) -> dict:
    loc = geocode(city)
    fc = get_forecast(loc)
    need = ["is_day", "sunshine_duration", "precipitation_probability",
            "relative_humidity_2m", "uv_index", "cloud_cover"]
    rows, notes = hourly_for_date(fc, date, need)
    by_hour = {r["hour"]: r for r in rows}
    day = [r for r in rows if r["is_day"] == 1]
    good = [r for r in day
            if r["sunshine_duration"] >= DRY["min_sunshine_s"]
            and r["precipitation_probability"] < DRY["max_rain_prob"]
            and r["relative_humidity_2m"] < DRY["max_humidity"]]

    windows = []
    for run in _runs(good):
        if len(run) < min_hours:
            continue
        score = mean(utility_dry(h) for h in run)
        w: dict[str, Any] = {
            "window": _window(run), "hours": len(run),
            "avg_sunshine_min_per_hour": round(mean(h["sunshine_duration"] for h in run) / 60),
            "max_rain_probability_pct": max(h["precipitation_probability"] for h in run),
            "avg_humidity_pct": round(mean(h["relative_humidity_2m"] for h in run)),
            "score": round(score, 2),
        }


        last = run[-1]["hour"]
        after = [by_hour[h] for h in range(last + 1, last + 1 + LOOKAHEAD_HOURS) if h in by_hour]
        risky = [a for a in after if a["precipitation_probability"] >= LOOKAHEAD_RAIN]
        if risky:
            w["warning"] = (f"Rain is likely soon after this window "
                            f"({risky[0]['precipitation_probability']}% at {risky[0]['time']}). "
                            f"Bring the laundry in by {_end(run)}.")
            w["collect_by"] = _end(run)
            w["score"] = round(score * 0.6, 2)
        windows.append(w)
    windows.sort(key=lambda w: (w["score"], w["hours"]), reverse=True)

    result: dict[str, Any] = {
        "location": loc["label"], "date": date,
        "rules": (f"Daytime hours with sunshine >= {DRY['min_sunshine_s'] // 60} min/hour, "
                  f"rain probability < {DRY['max_rain_prob']}%, humidity < {DRY['max_humidity']}%, "
                  f"for at least {min_hours} consecutive hours."),
        "windows": windows[:3],
    }
    if not windows:
        result["message"] = f"No block of {min_hours}+ hours meets the drying rules on {date}."
        result["daytime_hours"] = [_brief(r) for r in day]
    result["notes"] = notes + [FORECAST_NOTE]
    return result


def find_outdoor_windows(city: str, date: str, activity: str = "walk") -> dict:
    loc = geocode(city)
    fc = get_forecast(loc)
    rules = WALK if activity == "walk" else RUN
    need = ["is_day", "uv_index", "cloud_cover", "precipitation_probability", "apparent_temperature"]
    rows, notes = hourly_for_date(fc, date, need)
    cand = [r for r in rows if rules["first_hour"] <= r["hour"] <= rules["last_hour"]]
    if activity == "walk":
        cand = [r for r in cand if r["is_day"] == 1]

    aq: dict[int, dict] | None = None
    try:
        aq = get_air_quality(loc, date)
    except ToolError as exc:
        notes.append(f"Air quality not checked: {exc} Check the local AQI before going out.")

    blocked, ok = [], []
    for r in cand:
        aqi = aq.get(r["hour"], {}).get("us_aqi") if aq else None

        if r["uv_index"] >= BLOCK_UV:
            blocked.append(f"{r['time']} (UV {r['uv_index']})")
            continue
        if aqi is not None and aqi > BLOCK_AQI:
            blocked.append(f"{r['time']} (US AQI {aqi})")
            continue
        low_sun = r["uv_index"] < rules["max_uv"] or (
            activity == "walk" and r["cloud_cover"] >= WALK["min_cloud"])
        if (low_sun and r["precipitation_probability"] < rules["max_rain_prob"]
                and r["apparent_temperature"] <= rules["max_feels_like"]):
            ok.append(dict(r, us_aqi=aqi))

    windows = []
    for run in _runs(ok):
        aqis = [h["us_aqi"] for h in run if h["us_aqi"] is not None]
        windows.append({
            "window": _window(run), "hours": len(run),
            "max_uv": max(h["uv_index"] for h in run),
            "max_rain_probability_pct": max(h["precipitation_probability"] for h in run),
            "max_feels_like_c": max(h["apparent_temperature"] for h in run),
            "max_us_aqi": max(aqis) if aqis else "not available",
            "score": round(mean(utility_outdoor(h) for h in run), 2),
        })
    windows.sort(key=lambda w: (w["score"], w["hours"]), reverse=True)

    if activity == "walk":
        rule_text = (f"{WALK['first_hour']:02d}:00-{WALK['last_hour'] + 1:02d}:00 daylight, "
                     f"UV < {WALK['max_uv']} or cloud >= {WALK['min_cloud']}%, "
                     f"rain < {WALK['max_rain_prob']}%, feels-like <= {WALK['max_feels_like']} C.")
    else:
        rule_text = (f"{RUN['first_hour']:02d}:00-{RUN['last_hour'] + 1:02d}:00, UV < {RUN['max_uv']}, "
                     f"rain < {RUN['max_rain_prob']}%, feels-like <= {RUN['max_feels_like']} C.")
    result: dict[str, Any] = {"location": loc["label"], "date": date, "activity": activity,
                              "rules": rule_text, "windows": windows[:3]}
    if blocked:
        result["guardrail"] = (f"Safety rule blocked {len(blocked)} hour(s) with UV >= {BLOCK_UV} "
                               f"or US AQI > {BLOCK_AQI}: {', '.join(blocked[:10])}.")
    if not windows:
        result["message"] = (f"No hour on {date} meets the {activity} rules"
                             + (" because unsafe hours were blocked." if blocked else "."))
    result["notes"] = notes + [FORECAST_NOTE]
    return result


def check_rain(city: str, date: str, start_hour: int, end_hour: int) -> dict:
    loc = geocode(city)
    fc = get_forecast(loc)
    rows, notes = hourly_for_date(fc, date, ["precipitation_probability", "precipitation"])
    period = [r for r in rows if start_hour <= r["hour"] <= end_hour]
    if not period:
        raise DataUnavailable(f"No rain forecast for {start_hour:02d}:00-{end_hour:02d}:00 on {date}.")
    peak = max(period, key=lambda r: r["precipitation_probability"])
    p = peak["precipitation_probability"]
    if p >= 50:
        advice = "Bring an umbrella."
    elif p >= 20:
        advice = "Rain is possible; a small umbrella is a good idea."
    else:
        advice = "Rain is unlikely; an umbrella is probably not needed."
    return {
        "location": loc["label"], "date": date,
        "period": f"{start_hour:02d}:00-{end_hour:02d}:00",
        "hourly": [{"time": r["time"], "rain_probability_pct": r["precipitation_probability"],
                    "rain_mm": r["precipitation"]} for r in period],
        "max_rain_probability_pct": p, "max_at": peak["time"],
        "total_rain_mm": round(sum(r["precipitation"] for r in period), 1),
        "advice": advice, "notes": notes + [FORECAST_NOTE],
    }


def uv_heat_advice(city: str, date: str) -> dict:
    loc = geocode(city)
    fc = get_forecast(loc)
    rows, notes = hourly_for_date(fc, date, ["is_day", "uv_index", "apparent_temperature"])
    day = [r for r in rows if r["is_day"] == 1] or rows
    peak = max(day, key=lambda r: r["uv_index"])
    cat = uv_category(peak["uv_index"])
    strong = [r for r in day if r["uv_index"] >= 6]
    strong_window = f"{strong[0]['time']}-{_end(strong)}" if strong else None
    sunscreen = {
        "Low": "Little protection needed for most people.",
        "Moderate": "Use SPF 30+ sunscreen, a hat and sunglasses around midday.",
        "High": "Use SPF 30+ sunscreen, a hat and sunglasses, and stay in shade during the strong-UV hours.",
        "Very high": "Avoid direct sun in the strong-UV hours; use SPF 50+, cover up and seek shade.",
        "Extreme": "Avoid direct sun in the strong-UV hours; use SPF 50+, cover up and seek shade.",
    }[cat]
    hottest = max(day, key=lambda r: r["apparent_temperature"])
    result: dict[str, Any] = {
        "location": loc["label"], "date": date,
        "max_uv": peak["uv_index"], "max_uv_at": peak["time"], "uv_category": cat,
        "strong_uv_hours (UV>=6)": strong_window, "sunscreen_advice": sunscreen,
        "max_feels_like_c": hottest["apparent_temperature"], "hottest_at": hottest["time"],
        "heat_risk": heat_category(hottest["apparent_temperature"]),
    }
    if peak["uv_index"] >= BLOCK_UV:
        result["guardrail"] = (f"UV reaches {peak['uv_index']} ({cat}). Outdoor activity in direct sun "
                               f"is not recommended during {strong_window}.")
    result["notes"] = notes + ["Heat risk uses feels-like temperature as a proxy for the heat index.",
                               FORECAST_NOTE]
    return result


def air_quality_advice(city: str, date: str) -> dict:
    loc = geocode(city)
    aq = get_air_quality(loc, date)
    hours = sorted(aq.values(), key=lambda r: r["hour"])
    max_aqi = max(r["us_aqi"] for r in hours)
    cat = aqi_category(max_aqi)
    if max_aqi <= 100:
        mask = "No mask needed for most people."
    elif max_aqi <= BLOCK_AQI:
        mask = "Sensitive groups (asthma, elderly, children) should consider a mask outdoors."
    else:
        mask = "Everyone should limit time outdoors and wear an N95/KN95 mask outside."

    notes = [FORECAST_NOTE]
    rain_by_hour: dict[int, float] = {}
    try:
        rows, _ = hourly_for_date(get_forecast(loc), date, ["precipitation_probability"])
        rain_by_hour = {r["hour"]: r["precipitation_probability"] for r in rows}
    except ToolError as exc:
        notes.append(f"Rain not checked for window opening: {exc}")
    good = [r for r in hours if r["us_aqi"] <= 50 and rain_by_hour.get(r["hour"], 0) < 40]
    if good:
        open_windows = [_window(run) for run in _runs(good)][:3]
        open_note = "Hours with good air (US AQI <= 50) and rain probability < 40%."
    else:
        cleanest = sorted(hours, key=lambda r: r["us_aqi"])[:3]
        open_windows = [f"{r['time']} (AQI {r['us_aqi']})" for r in sorted(cleanest, key=lambda r: r["hour"])]
        open_note = "No hour has good air; these are the cleanest hours."
    return {
        "location": loc["label"], "date": date,
        "max_us_aqi": max_aqi, "aqi_category": cat,
        "mean_us_aqi": round(mean(r["us_aqi"] for r in hours)),
        "max_pm2_5_ugm3": max(r["pm2_5"] for r in hours),
        "mask_advice": mask, "best_hours_to_open_windows": open_windows,
        "window_rule": open_note, "notes": notes,
    }


def best_day_this_week(city: str, task: str) -> dict:
    today = today_local()
    loc_label = geocode(city)["label"]
    days = []
    for i in range(MAX_DAYS_AHEAD + 1):
        d = today + dt.timedelta(days=i)
        entry: dict[str, Any] = {"date": d.isoformat(), "weekday": d.strftime("%A")}
        try:
            res = (find_drying_windows(city, d.isoformat()) if task == "dry"
                   else find_outdoor_windows(city, d.isoformat(), task))
            loc_label = res["location"]
            best = res["windows"][0] if res["windows"] else None
            if best:
                entry.update(best_window=best["window"],
                             day_score=round(best["score"] * min(best["hours"], 4) / 4, 2))
                if "warning" in best:
                    entry["warning"] = best["warning"]
            else:
                entry.update(best_window=None, day_score=0.0)
        except DataUnavailable as exc:
            entry.update(best_window=None, day_score=None, note=str(exc))
        days.append(entry)
    ranked = sorted((e for e in days if e.get("day_score")), key=lambda e: e["day_score"], reverse=True)
    return {
        "location": loc_label or city, "task": task,
        "best_day": ranked[0] if ranked else None,
        "message": None if ranked else f"No day in the next {MAX_DAYS_AHEAD + 1} days meets the {task} rules.",
        "all_days": days,
        "notes": ["Days further ahead are less certain.", FORECAST_NOTE],
    }


def get_sun_times(city: str, date: str) -> dict:
    loc = geocode(city)
    fc = get_forecast(loc)
    daily = fc.get("daily") or {}
    if date not in (daily.get("time") or []):
        raise DataUnavailable(f"No sunrise/sunset data for {date}.")
    i = daily["time"].index(date)
    try:
        sunrise = dt.datetime.fromisoformat(daily["sunrise"][i])
        sunset = dt.datetime.fromisoformat(daily["sunset"][i])
    except (KeyError, IndexError, TypeError, ValueError):
        raise DataUnavailable(f"Sunrise/sunset values are missing for {date}.") from None
    hour = dt.timedelta(hours=1)
    cloud: dict[int, Any] = {}
    try:
        rows, _ = hourly_for_date(fc, date, ["cloud_cover"])
        cloud = {r["hour"]: r["cloud_cover"] for r in rows}
    except ToolError:
        pass
    daylight = (daily.get("daylight_duration") or [None])[i] if daily.get("daylight_duration") else None
    return {
        "location": loc["label"], "date": date,
        "sunrise": sunrise.strftime("%H:%M"), "sunset": sunset.strftime("%H:%M"),
        "daylight_hours": round(daylight / 3600, 1) if daylight else round((sunset - sunrise).seconds / 3600, 1),
        "morning_golden_hour": f"{sunrise:%H:%M}-{sunrise + hour:%H:%M}",
        "evening_golden_hour": f"{sunset - hour:%H:%M}-{sunset:%H:%M}",
        "cloud_cover_pct_at_golden_hours": {
            "morning": cloud.get(sunrise.hour, "not available"),
            "evening": cloud.get((sunset - hour).hour, "not available"),
        },
        "notes": ["Golden hour is approximated as the first and last hour of sunlight.", FORECAST_NOTE],
    }


_CITY = {"type": "string", "description": "City name, e.g. 'Kuala Lumpur' or 'Penang, Malaysia'. "
         "Use 'Kuala Lumpur' if the user did not name a place."}
_DATE = {"type": "string", "description": "Date as YYYY-MM-DD, or 'today' / 'tomorrow'. "
         f"Must be within the next {MAX_DAYS_AHEAD} days."}


def _fn(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


TOOL_SCHEMAS = [
    _fn("find_drying_windows",
        "Find the best hours on one day to dry clothes, laundry, bedding or a blanket in the sun.",
        {"city": _CITY, "date": _DATE,
         "min_hours": {"type": "integer", "minimum": 1, "maximum": 6,
                       "description": "Minimum consecutive sunny hours needed (default 2)."}},
        ["city", "date"]),
    _fn("find_outdoor_windows",
        "Find hours on one day with weak sun / shade to go out for a walk, or safe cool hours to run or exercise.",
        {"city": _CITY, "date": _DATE,
         "activity": {"type": "string", "enum": ["walk", "run"],
                      "description": "'walk' for going out in shade, 'run' for running or exercise."}},
        ["city", "date", "activity"]),
    _fn("check_rain",
        "Check the rain chance in a time range on one day to decide whether to bring an umbrella.",
        {"city": _CITY, "date": _DATE,
         "start_hour": {"type": "integer", "minimum": 0, "maximum": 23, "description": "Start hour, 0-23 (24-hour clock)."},
         "end_hour": {"type": "integer", "minimum": 0, "maximum": 23, "description": "End hour, 0-23 (24-hour clock)."}},
        ["city", "date", "start_hour", "end_hour"]),
    _fn("uv_heat_advice",
        "Get the UV index, sunscreen advice and heat (feels-like temperature) risk for one day.",
        {"city": _CITY, "date": _DATE}, ["city", "date"]),
    _fn("air_quality_advice",
        "Get air quality (US AQI, PM2.5), mask advice and the best hours to open windows for one day.",
        {"city": _CITY, "date": _DATE}, ["city", "date"]),
    _fn("best_day_this_week",
        f"Compare the next {MAX_DAYS_AHEAD + 1} days and pick the best day for drying laundry, walking or running.",
        {"city": _CITY,
         "task": {"type": "string", "enum": ["dry", "walk", "run"],
                  "description": "'dry' for laundry, 'walk' for going out in shade, 'run' for exercise."}},
        ["city", "task"]),
    _fn("get_sun_times",
        "Get sunrise, sunset and golden-hour times (for photos) for one day.",
        {"city": _CITY, "date": _DATE}, ["city", "date"]),
]


ALLOWED_TOOLS: dict[str, Callable[..., dict]] = {
    "find_drying_windows": find_drying_windows,
    "find_outdoor_windows": find_outdoor_windows,
    "check_rain": check_rain,
    "uv_heat_advice": uv_heat_advice,
    "air_quality_advice": air_quality_advice,
    "best_day_this_week": best_day_this_week,
    "get_sun_times": get_sun_times,
}
_PARAMS = {s["function"]["name"]: s["function"]["parameters"] for s in TOOL_SCHEMAS}
assert set(_PARAMS) == set(ALLOWED_TOOLS)


CITY_RE = re.compile(r"^[^\W\d_](?:[^\W\d_]|[ \-,.'()])*$")


def validate_call(name: str, arguments: Any) -> tuple[bool, dict | str]:
    if name not in ALLOWED_TOOLS:
        return False, (f"Rejected: '{name}' is not on the allow list. "
                       f"Allowed functions: {', '.join(ALLOWED_TOOLS)}.")
    if arguments is None:
        arguments = {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError:
            return False, "Rejected: the arguments are not valid JSON."
    if not isinstance(arguments, dict):
        return False, "Rejected: the arguments must be a JSON object."

    schema = _PARAMS[name]
    props, required = schema["properties"], schema.get("required", [])
    unknown = sorted(set(arguments) - set(props))
    if unknown:
        return False, f"Rejected: unknown argument(s) {unknown} for {name}."
    missing = [k for k in required if arguments.get(k) in (None, "")]
    if missing:
        return False, f"Rejected: missing required argument(s) {missing} for {name}."

    clean: dict[str, Any] = {}
    for key, value in arguments.items():
        spec = props[key]
        if spec["type"] == "integer":
            if isinstance(value, bool):
                return False, f"Rejected: '{key}' must be an integer."
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            elif isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
                value = int(value)
            if not isinstance(value, int):
                return False, f"Rejected: '{key}' must be an integer, got {type(value).__name__}."
            lo, hi = spec.get("minimum"), spec.get("maximum")
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                return False, f"Rejected: '{key}'={value} is out of range [{lo}, {hi}]."
        elif spec["type"] == "string":
            if not isinstance(value, str):
                return False, f"Rejected: '{key}' must be a string, got {type(value).__name__}."
            value = value.strip()
            if "enum" in spec:
                value = value.lower()
                if value not in spec["enum"]:
                    return False, f"Rejected: '{key}' must be one of {spec['enum']}, got '{value}'."
        clean[key] = value

    if "city" in clean:
        city = clean["city"]
        if not (2 <= len(city) <= 60) or not CITY_RE.match(city):
            return False, ("Rejected: 'city' must be a place name of 2-60 letters "
                           "(spaces, commas, hyphens and dots allowed).")
    if "date" in clean:
        try:
            clean["date"] = resolve_date(clean["date"])
        except ArgumentError as exc:
            return False, f"Rejected: {exc}"
    if "start_hour" in clean and "end_hour" in clean and clean["start_hour"] >= clean["end_hour"]:
        return False, "Rejected: 'start_hour' must be earlier than 'end_hour'."
    return True, clean


def execute_tool(name: str, arguments: Any) -> dict:
    shown = arguments
    if isinstance(arguments, str):
        try:
            shown = json.loads(arguments)
        except json.JSONDecodeError:
            shown = arguments
    record: dict[str, Any] = {"tool": name, "arguments": shown}
    t0 = time.perf_counter()
    ok, checked = validate_call(name, arguments)
    if not ok:
        record.update(status="rejected", result={"ok": False, "error": checked})
    else:
        record["validated_arguments"] = checked
        try:
            res = ALLOWED_TOOLS[name](**checked)
            record.update(status="ok", result={"ok": True, **res})
        except ToolError as exc:
            record.update(status=exc.status, result={"ok": False, "error": str(exc)})
        except Exception as exc:
            record.update(status="error", result={
                "ok": False, "error": f"Internal error in {name} ({type(exc).__name__}). No result is available."})
    record["duration_ms"] = round((time.perf_counter() - t0) * 1000)
    return record
