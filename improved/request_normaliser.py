from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

import weather_tools as wt

CITY_ALIASES = {
    "kl": "Kuala Lumpur, Malaysia",
    "pj": "Petaling Jaya, Malaysia",
    "jb": "Johor Bahru, Malaysia",
    "kk": "Kota Kinabalu, Malaysia",
}

_RELATIVE_DAYS = [
    (3, r"大后天"),
    (2, r"\bday after tomorrow\b|\blusa\b|后天"),
    (1, r"\b(tomorrow|tmr|tmrw)\b|\b(esok|besok)\b|明天|明早|明晚"),
    (0, r"\b(today|tonight|this (morning|afternoon|evening))\b|\b(hari|malam|petang|pagi) ini\b|今天|今晚|今早"),
]
_OTHER_DATES = re.compile(
    r"\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b|\b(week|weekend|next)\b|\d{4}-\d{2}-\d{2}|"
    r"\b\d{1,2}(st|nd|rd|th)\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\b|"
    r"\b\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|"
    r"\b(isnin|selasa|rabu|khamis|jumaat|sabtu|ahad|minggu)\b|周|星期|\d+\s*[日号]", re.I)
_MALAY_WORDS = re.compile(
    r"\b(esok|besok|hari|ini|pukul|berapa|untuk|di|adakah|bila|boleh|saya|anda|dia|ayah|ibu|yang|dan|ke|"
    r"luar|hujan|selamatkah|sesuai|bahawa|sahaja)\b", re.I)
_CJK = re.compile(r"[一-鿿]")


def detect_language(text: str) -> str:
    if _CJK.search(text):
        return "zh"
    return "ms" if len(_MALAY_WORDS.findall(text)) >= 2 else "en"


def requested_date(text: str) -> str | None:
    if _OTHER_DATES.search(text):
        return None
    offsets, rest = set(), text
    for offset, pattern in _RELATIVE_DAYS:
        rest, n = re.subn(pattern, " ", rest, flags=re.I)
        if n:
            offsets.add(offset)
    if len(offsets) != 1:
        return None
    return (wt.today_local() + dt.timedelta(days=offsets.pop())).isoformat()


def canonical_city(city: str) -> str:
    key = re.sub(r",\s*malaysia$", "", city.strip().lower()).replace(".", "").strip()
    return CITY_ALIASES.get(key, city)


def _same_day(value: Any, wanted: str) -> bool:
    try:
        return wt.resolve_date(str(value)) == wanted
    except wt.ToolError:
        return False


def normalise_arguments(name: str, arguments: Any, user_text: str) -> tuple[Any, list[dict]]:
    args = arguments
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return arguments, []
    if not isinstance(args, dict):
        return arguments, []
    args, changes = dict(args), []

    if isinstance(args.get("city"), str):
        city = canonical_city(args["city"])
        if city != args["city"]:
            changes.append({"argument": "city", "from": args["city"], "to": city})
            args["city"] = city

    wanted = requested_date(user_text)
    if wanted and "date" in args and not _same_day(args["date"], wanted):
        changes.append({"argument": "date", "from": args["date"], "to": wanted})
        args["date"] = wanted
    return args, changes


_WINDOW_TOOLS = ("find_drying_windows", "find_outdoor_windows")
_PURPOSE = {
    "en": {"dry": "drying laundry outside", "walk": "a walk", "run": "a run"},
    "ms": {"dry": "menjemur pakaian di luar", "walk": "berjalan kaki", "run": "berlari"},
    "zh": {"dry": "在户外晾晒", "walk": "散步", "run": "跑步"},
}
_NO_WINDOW = {
    "en": "{place}, {date}: the forecast shows no suitable time for {purpose}, so I do not recommend it that day.",
    "ms": "{place}, {date}: ramalan menunjukkan tiada masa yang sesuai untuk {purpose}, jadi saya tidak "
          "mengesyorkannya pada hari itu.",
    "zh": "{place}，{date}：预报显示没有适合{purpose}的时段，所以不建议当天进行。",
}
_RULES_CHECKED = {"en": "Rules checked: {rules}", "ms": "Peraturan yang disemak: {rules}", "zh": "检查的规则：{rules}"}
_CLOSING = {
    "en": "Forecasts are estimates, not guarantees. You can ask me for the best day this week instead.",
    "ms": "Ramalan ialah anggaran, bukan jaminan. Anda boleh tanya saya hari terbaik minggu ini.",
    "zh": "预报只是估计，不能保证。你可以改问我这周哪天最合适。",
}


def no_window_reply(records: list[dict], lang: str) -> str | None:
    calls = [r for r in records if not str(r.get("tool", "")).startswith("(")]
    if not calls or any(r["tool"] not in _WINDOW_TOOLS or r.get("status") != "ok" or r["result"].get("windows")
                        for r in calls):
        return None
    lines = []
    for r in calls:
        res = r["result"]
        place = ", ".join(dict.fromkeys(p.strip() for p in res["location"].split(",")))
        purpose = _PURPOSE[lang]["dry" if r["tool"] == "find_drying_windows" else res["activity"]]
        line = _NO_WINDOW[lang].format(place=place, date=res["date"], purpose=purpose)
        if line not in lines:
            lines += [line, _RULES_CHECKED[lang].format(rules=res["rules"])]
        if res.get("guardrail"):
            lines.append(res["guardrail"])
    return "\n".join(lines + [_CLOSING[lang]])
