import pytest

from outreach_sms.messages import TEMPLATES, build_message
from outreach_sms.segments import count_segments, is_gsm7, normalize


@pytest.mark.parametrize(
    "length, segments", [(1, 1), (160, 1), (161, 2), (306, 2), (307, 3)]
)
def test_latin_boundaries(length, segments):
    info = count_segments("a" * length)
    assert (info.encoding, info.segments) == ("gsm7", segments)


@pytest.mark.parametrize("length, segments", [(1, 1), (70, 1), (71, 2), (134, 2), (135, 3)])
def test_cyrillic_boundaries(length, segments):
    info = count_segments("ш" * length)
    assert (info.encoding, info.segments) == ("ucs2", segments)


def test_one_cyrillic_letter_makes_the_whole_message_ucs2():
    assert count_segments("a" * 100 + "ю").segments == 2


def test_ascii_apostrophe_is_gsm7():
    info = count_segments("o'zbek g'isht")
    assert info.encoding == "gsm7" and info.units == len("o'zbek g'isht")


@pytest.mark.parametrize("apostrophe", ["ʻ", "ʼ", "‘", "’", "`"])
def test_other_apostrophes_force_ucs2_until_normalized(apostrophe):
    raw = "o" + apostrophe + "zbek " + "a" * 100
    assert count_segments(raw).encoding == "ucs2"
    assert count_segments(raw).segments == 2
    fixed = normalize(raw, "uz_latn")
    assert fixed.startswith("o'zbek")
    assert count_segments(fixed).segments == 1


def test_extension_characters_cost_two_septets():
    assert count_segments("€" * 80).segments == 1
    assert count_segments("€" * 81).segments == 2
    # 306 septets would fit in two parts, but an extension character is never split.
    assert count_segments("a" * 152 + "€" + "a" * 152).segments == 3


def test_emoji_counts_as_two_ucs2_units():
    assert count_segments("😀" * 35).segments == 1
    assert count_segments("😀" * 36).segments == 2


def test_empty_message_has_no_segments():
    assert count_segments("").segments == 0


def test_normalize_leaves_russian_punctuation_alone():
    assert normalize("«Плов» — вкусно…", "ru") == "«Плов» — вкусно…"
    assert normalize("“Osh” — 15%…", "ru") == '"Osh" - 15%...'


@pytest.mark.parametrize("language", TEMPLATES)
def test_templates_build(language):
    offer = {
        "promo_code": "QYT-1",
        "discount_pct": 15,
        "dish": "Manti",
        "valid_from": "2026-12-19T10:00:00Z",
        "valid_to": "2026-12-19T12:00:00Z",
    }
    message = build_message(language, "Rayhon", offer, "Aziz", "STOP")
    # UTC in the request, Tashkent time in the text.
    for part in ("Rayhon", "Aziz", "Manti", "15%", "QYT-1", "15:00-17:00", "STOP"):
        assert part in message
    assert "{" not in message
    assert "  " not in build_message(language, "Rayhon", None, None)


def test_uzbek_latin_template_stays_gsm7_with_fancy_apostrophes():
    message = build_message("uz_latn", "Oʻzbegim", {"discount_pct": 10, "dish": "Toʻy oshi"})
    assert is_gsm7(message) and "To'y oshi" in message


def test_restaurant_name_is_required():
    with pytest.raises(ValueError):
        build_message("ru", "")
