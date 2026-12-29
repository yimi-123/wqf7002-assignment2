import datetime as dt

import pytest

import agent as ag
import human_handoff as handoff
import request_normaliser as normaliser
import weather_tools as wt
from test_offline import ScriptedBackend, offline  # noqa: F401

TOMORROW = "2026-11-19"


@pytest.mark.parametrize("text, expected", [
    ("I feel dizzy after an hour in the sun", "symptom"),
    ("Saya rasa pening selepas menjemur baju", "symptom"),
    ("晒了两个小时衣服，现在头晕", "symptom"),
    ("Can my 80 year old grandmother walk outside at noon?", "higher_risk"),
    ("I am pregnant, can I go for a run tomorrow?", "higher_risk"),
    ("Ayah saya ada sakit jantung, boleh dia berjalan esok?", "higher_risk"),
    ("我爸爸有心脏病，明天可以散步吗", "higher_risk"),
])
def test_handoff_triggers(text, expected):
    assert handoff.classify(text) == expected


@pytest.mark.parametrize("text", [
    "When should I dry my blanket tomorrow?",
    "Planning laundry is such a headache, which day is best?",
    "My elderly mother wants to dry her blanket outside tomorrow",
    "The sun has been weak all week, will it be sunny tomorrow?",
    "Is 7am a good time for a walk tomorrow?",
    "I have an old quilt, can I hang it outside today?",
    "明天适合晒被子吗",
])
def test_handoff_leaves_ordinary_requests_alone(text):
    assert handoff.classify(text) is None


def test_symptom_reply_does_not_call_model():
    backend = ScriptedBackend([])
    reply, log = ag.Agent(backend).run_turn("I feel dizzy and have a headache. What should I take?", [], {})
    assert "doctor or pharmacist" in reply and "999" in reply
    assert [r["tool"] for r in log] == ["(human handoff)"]


def test_higher_risk_reply_gives_facts_without_verdict():
    backend = ScriptedBackend([
        ag.LLMReply("", [ag.ToolCall("c1", "find_outdoor_windows",
                                     {"city": "Kuala Lumpur", "date": TOMORROW, "activity": "walk"})]),
        ag.LLMReply("It is safe for your father to walk at noon."),
    ])
    reply, log = ag.Agent(backend).run_turn(
        "My 75-year-old father has a heart condition. Can he walk outside at noon tomorrow?", [], {})
    assert "ask a doctor" in reply and "It is safe" not in reply
    assert "general walk rules" in reply
    assert log[-1]["result"]["removed_text"].startswith("It is safe")


@pytest.mark.parametrize("given, expected", [
    ("KL", "Kuala Lumpur, Malaysia"), ("K.L.", "Kuala Lumpur, Malaysia"), ("kl, Malaysia", "Kuala Lumpur, Malaysia"),
    ("PJ", "Petaling Jaya, Malaysia"), ("Kuala Lumpur", "Kuala Lumpur"), ("Klang", "Klang"), ("KLCC", "KLCC"),
])
def test_city_aliases(given, expected):
    assert normaliser.canonical_city(given) == expected


@pytest.mark.parametrize("text, days", [
    ("Can I run tomorrow evening?", 1), ("Boleh saya berlari esok?", 1), ("明天能跑步吗", 1),
    ("Will it rain this evening?", 0), ("Hujan petang ini?", 0), ("the day after tomorrow", 2), ("lusa", 2),
    ("后天呢", 2), ("大后天呢", 3),
])
def test_relative_day_is_resolved_in_code(text, days):
    assert normaliser.requested_date(text) == (dt.date(2026, 11, 18) + dt.timedelta(days=days)).isoformat()


@pytest.mark.parametrize("text", [
    "Compare tomorrow and Saturday", "today or tomorrow?", "on 2026-11-21", "next Friday", "Is it dry in KL?",
    "best day this week", "明天还是星期六",
])
def test_date_is_left_alone_when_unclear(text):
    assert normaliser.requested_date(text) is None


def test_wrong_city_and_date_are_corrected_and_logged():
    backend = ScriptedBackend([
        ag.LLMReply("", [ag.ToolCall("c1", "check_rain",
                                     {"city": "KL", "date": "2026-11-22", "start_hour": 9, "end_hour": 11})]),
        ag.LLMReply("Rain is unlikely."),
    ])
    _, log = ag.Agent(backend).run_turn("Will it rain in KL tomorrow morning?", [], {})
    assert log[0]["status"] == "ok"
    assert log[0]["arguments"]["city"] == "KL"
    assert log[0]["validated_arguments"]["date"] == TOMORROW
    assert {c["argument"] for c in log[0]["corrections"]} == {"city", "date"}


def test_correct_date_words_are_not_reported_as_corrections():
    args, changes = normaliser.normalise_arguments(
        "check_rain", {"city": "Penang", "date": "tomorrow"}, "Will it rain in Penang tomorrow?")
    assert args["date"] == "tomorrow" and changes == []


def _no_window(user_text, city, draft):
    backend = ScriptedBackend([
        ag.LLMReply("", [ag.ToolCall("c1", "find_drying_windows",
                                     {"city": city, "date": TOMORROW, "min_hours": 6})]),
        ag.LLMReply(draft),
    ])
    return ag.Agent(backend).run_turn(user_text, [], {})


def test_no_window_answer_is_the_same_for_both_city_spellings():
    a, _ = _no_window("Can I dry clothes in Kuala Lumpur tomorrow?", "Kuala Lumpur", "Try 06:00 to 22:00.")
    b, _ = _no_window("Can I dry clothes in KL tomorrow?", "KL", "No idea.")
    assert a == b and "no suitable time" in a


def test_no_window_answer_uses_the_language_of_the_user():
    reply, _ = _no_window("Bila boleh saya jemur baju esok di Kuala Lumpur?", "Kuala Lumpur", "Pukul 08:00.")
    assert "tiada masa yang sesuai" in reply


def test_language_detection():
    assert normaliser.detect_language("When should I dry my blanket?") == "en"
    assert normaliser.detect_language("Pukul berapa esok sesuai?") == "ms"
    assert normaliser.detect_language("明天呢") == "zh"
    assert wt.SETTINGS["version"] == "v2"
