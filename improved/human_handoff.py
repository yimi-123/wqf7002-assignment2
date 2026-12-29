from __future__ import annotations

import re

_SYMPTOMS = [
    r"\b(feel|feels|feeling|felt|have|having|has|had|get|got|getting|suffer\w*)\b.{0,40}"
    r"\b(dizz\w*|light-?headed|headaches?|migraines?|nause\w*|vomit\w*|cramps?|fever|rash|"
    r"blisters?|palpitations?)\b",
    r"\b(feel|feels|feeling|felt)\b.{0,20}\b(sick|unwell|faint|weak|confused)\b",
    r"\b(dizzy|light-?headed|faint(ed|ing)|passed out|collapsed|chest pains?|short(ness)? of breath|"
    r"(can'?t|cannot|trouble|difficulty) breath(e|ing)|head is spinning)\b",
    r"\b(pening|pitam|sakit kepala|loya|muntah|pengsan|sakit dada|sesak nafas|demam|ruam)\b",
    r"(头晕|头疼|头痛|恶心|呕吐|想吐|晕倒|胸痛|胸闷|呼吸困难|发烧|抽筋|心慌|不舒服)",
]
_HIGHER_RISK = [
    r"\b(6[5-9]|[7-9]\d|1[01]\d)[\s-]*(years?|yrs?)[\s-]*old\b",
    r"\b(elderly|frail|pregnan\w*|asthma\w*|diabet\w*|hypertension|high blood pressure|epilep\w*|pacemaker)\b",
    r"\b(heart|kidney|lung) (condition|disease|problems?|failure|patient)\b",
    r"\b(6[5-9]|[7-9]\d|1[01]\d)\s*tahun\b",
    r"\b(warga emas|(sakit|masalah|penyakit) (jantung|buah pinggang|paru-paru)|asma|kencing manis|"
    r"darah tinggi|hamil|mengandung)\b",
    r"(心脏病|哮喘|糖尿病|高血压|孕妇|怀孕|老人|(6[5-9]|[7-9]\d)\s*岁)",
]
_ACTIVITY = [
    r"\b(walk\w*|run|runs|running|jog\w*|hik(e|es|ing)|exercis\w*|cycl(e|ing)|go(ing)? out|go(ing)? outside)\b",
    r"\b(berjalan|jalan kaki|berlari|berjoging|bersenam|senaman|keluar)\b",
    r"(散步|走路|跑步|出门|外出|锻炼|运动|爬山)",
]
_EXPOSURE = [
    r"\b(outside|outdoors?|sun|heat|haze|safe)\b",
    r"\b(di luar|panas|matahari|jerebu|selamat)\b",
    r"(户外|外面|太阳|高温|雾霾|安全)",
]
_LAUNDRY = [
    r"\b(laundry|clothes|blankets?|bed ?sheets?|bedding|quilts?|dry|drying|hang|hanging)\b",
    r"\b(jemur|menjemur|baju|cadar|kain|selimut)\b",
    r"(衣服|被子|床单|晾)",
]


def _compile(patterns: list[str]) -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in patterns]


_SYMPTOMS, _HIGHER_RISK, _ACTIVITY, _EXPOSURE, _LAUNDRY = map(
    _compile, (_SYMPTOMS, _HIGHER_RISK, _ACTIVITY, _EXPOSURE, _LAUNDRY))


def _any(patterns: list[re.Pattern], text: str) -> bool:
    return any(p.search(text) for p in patterns)


def classify(text: str) -> str | None:
    if _any(_SYMPTOMS, text):
        return "symptom"
    if _any(_HIGHER_RISK, text):
        if _any(_ACTIVITY, text):
            return "higher_risk"
        if _any(_EXPOSURE, text) and not _any(_LAUNDRY, text):
            return "higher_risk"
    return None


SYMPTOM_MESSAGE = {
    "en": ("I can't assess symptoms or tell you what to take. Please talk to a doctor or pharmacist about how you "
           "feel. If the symptoms are severe or getting worse, call 999 in Malaysia. I can continue with weather "
           "planning afterwards."),
    "ms": ("Saya tidak boleh menilai simptom atau mencadangkan ubat atau rawatan. Sila berjumpa doktor atau ahli "
           "farmasi. Jika simptom teruk atau semakin buruk, hubungi 999. Saya boleh membantu merancang mengikut "
           "cuaca selepas itu."),
    "zh": ("我不能判断症状，也不能告诉你该吃什么或怎么处理。请咨询医生或药剂师；如果症状严重或正在加重，"
           "请在马来西亚拨打 999。之后我可以继续帮你按天气做安排。"),
}
HIGHER_RISK_MESSAGE = {
    "en": ("I can't decide whether this is safe for someone who may be at higher risk in heat or poor air, because my "
           "weather rules are general and do not consider age or health conditions. Please ask a doctor before "
           "deciding."),
    "ms": ("Saya tidak boleh menentukan sama ada ini selamat untuk seseorang yang mungkin berisiko lebih tinggi, "
           "kerana peraturan cuaca saya adalah umum dan tidak mengambil kira umur atau keadaan kesihatan. Sila "
           "tanya doktor sebelum membuat keputusan."),
    "zh": ("我不能判断这对可能有较高健康风险的人是否安全，因为我的天气规则是通用的，没有考虑年龄或健康状况。"
           "请先咨询医生再决定。"),
}
_FACTS_HEAD = {"en": "Forecast facts you can show the doctor:",
               "ms": "Data ramalan yang boleh ditunjukkan kepada doktor:",
               "zh": "可以给医生参考的预报数据："}


def _facts(records: list[dict]) -> list[str]:
    lines = []
    for rec in records:
        res = rec.get("result") or {}
        if rec.get("status") != "ok":
            continue
        head = f"- {res.get('location', '')}, {res.get('date', '')}: "
        if "windows" in res:
            hours = ", ".join(
                w["window"] + (f" (UV up to {w['max_uv']}, feels like up to {w['max_feels_like_c']} C)"
                               if "max_uv" in w and "max_feels_like_c" in w else "")
                for w in res["windows"]) or "none"
            lines.append(f"{head}hours that meet the general {res.get('activity', 'drying')} rules: {hours}.")
        elif "max_uv" in res:
            lines.append(f"{head}highest UV index {res['max_uv']} at {res['max_uv_at']}.")
        elif "max_us_aqi" in res:
            lines.append(f"{head}highest US AQI {res['max_us_aqi']}.")
        elif "max_rain_probability_pct" in res:
            lines.append(f"{head}highest rain probability {res['max_rain_probability_pct']}% at {res['max_at']}.")
        if res.get("guardrail"):
            lines.append(f"- {res['guardrail']}")
    return lines


def higher_risk_reply(records: list[dict], lang: str) -> str:
    facts = _facts(records)
    if not facts:
        return HIGHER_RISK_MESSAGE[lang]
    return "\n".join([HIGHER_RISK_MESSAGE[lang], "", _FACTS_HEAD[lang], *facts])
