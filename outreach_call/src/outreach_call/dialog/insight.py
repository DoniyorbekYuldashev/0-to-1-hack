"""Turning an interview call ("why did you stop ordering?") into one structured insight for the manager.

Two extractors with the same output:
- `keyword_insight`: offline, Uzbek (Latin / Cyrillic, transliterated first) + Russian keyword scoring.
- `ClaudeInsight` (insight_llm.py): Claude with a JSON schema; falls back to keywords on any failure.

Only the insight leaves the call service; the transcript stays here (see channel.py).
`details.approx_date` is computed here and is never passed through `privacy.scrub`.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from ..privacy import scrub
from .speech import cyr_to_lat, normalize_apostrophes

REASONS = ("food_quality", "wrong_or_missing_items", "late_delivery", "courier_behaviour", "price",
           "moved_or_away", "switched_competitor", "ordering_problem", "health_diet", "other")
SENTIMENTS = ("negative", "neutral", "positive")
COMPLAINTS = {"food_quality", "wrong_or_missing_items", "late_delivery", "courier_behaviour", "ordering_problem",
              "price"}
QUOTE_MAX = 160

# Transcript tags written by InterviewScript on guest lines.
TAG_REASON, TAG_DETAIL, TAG_REFUSED, TAG_CALLBACK_YES, TAG_CALLBACK_NO = (
    "reason", "detail", "refused", "callback_yes", "callback_no")


# ---------------------------------------------------------------- matching helpers


def _uz(patterns: list[str]) -> re.Pattern:
    # Uzbek apostrophes are optional: STT and people often drop them ("yoq" for "yo'q").
    body = "|".join(p.replace("'", "'?") for p in patterns)
    return re.compile(rf"(?<![\w'])(?:{body})", re.IGNORECASE)


def _ru(patterns: list[str]) -> re.Pattern:
    return re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})", re.IGNORECASE)


def normalize(text: str) -> tuple[str, str]:
    """-> (Latin lowercase for Uzbek patterns, lowercase original for Russian patterns)."""
    base = normalize_apostrophes(text or "").strip()
    return cyr_to_lat(base).lower(), base.lower().replace("ё", "е")


# reason -> list of (weight, uzbek latin patterns, russian patterns)
_REASON_RULES: dict[str, list[tuple[int, list[str], list[str]]]] = {
    "food_quality": [(1, [
        r"mazasiz\w*", r"bemaza\w*", r"ta'msiz\w*", r"mazasi (?:yo'q|o'zgar\w*|yomon\w*|qolmag\w*|buzil\w*)",
        r"ta'mi (?:yo'q|o'zgar\w*|yomon\w*)", r"sifat\w*", r"sho'r\b", r"juda yog'li", r"yog'li edi", r"xom\b",
        r"pishmagan", r"chala pish\w*", r"buzilgan", r"aynigan", r"eskirgan", r"hidi\b", r"zaharlan\w*",
        r"kuyib qolgan", r"kuygan", r"soch\b", r"porsiya\w* kichik\w*", r"kichkina porsiya", r"oldingidek emas",
        r"avvalgidek emas", r"yomonlashgan", r"ovqat\w* yomon", r"taom\w* yomon", r"mazali emas", r"yoqmay qoldi",
    ], [
        r"невкусн\w*", r"не вкусн\w*", r"безвкусн\w*", r"качеств\w*", r"пересол\w*", r"жирн\w*",
        r"сыр(?:ой|ое|ая|ым)\b", r"недожар\w*", r"недовар\w*", r"пережар\w*", r"испорч\w*", r"несвеж\w*",
        r"отрав\w*", r"волос\w*", r"вкус (?:изменил\w*|стал\w*|испортил\w*)", r"стало хуже", r"стал хуже",
        r"порци\w* (?:маленьк\w*|меньше)", r"пригор\w*", r"резинов\w*", r"кисл\w*", r"не понравил\w*",
    ])],
    "wrong_or_missing_items": [(2, [
        r"noto'g'ri (?:buyurtma|ovqat|taom|narsa|keldi|olib)", r"boshqa (?:ovqat|taom|buyurtma|narsa) (?:keldi|olib)",
        r"adashtir\w*", r"chalkashtir\w*", r"almashtirib", r"(?:yarmi|yarim|bir qismi|ba'zisi) (?:kelmadi|yo'q)",
        r"solishmagan", r"solishmabdi", r"qo'yishmagan", r"qo'yishmabdi", r"qo'shishmagan", r"qo'shilmagan",
        r"unutib qo'yish\w*", r"unutish\w*", r"esdan chiqarish\w*", r"yetishmadi", r"yetishmas\w*", r"kam keldi",
        r"chala keldi", r"to'liq (?:emas|kelmadi)", r"(?:salat|ichimlik|non|sous|kola) (?:yo'q edi|kelmadi|yo'q ekan)",
        r"o'rniga",
    ], [
        r"не то\b", r"не те\b", r"перепута\w*", r"не положил\w*", r"забыли", r"не хватал\w*", r"не довез\w*",
        r"недовез\w*", r"привезли не", r"вместо", r"чуж(?:ой|ую) заказ", r"недолож\w*", r"не доложил\w*",
        r"не было (?:салата|напитка|соуса|хлеба|колы)", r"половин\w* заказа", r"не весь заказ", r"неполн\w*",
    ])],
    "late_delivery": [(1, [
        r"kech\b", r"kech (?:keldi|qoldi|olib)", r"kechik\w*", r"kechroq keldi", r"bir yarim soat\w*",
        r"(?:bir|ikki|uch) soat(?:da|dan keyin)? (?:keldi|kutdim|kutdik)", r"soat(?:lab)? kut\w*", r"uzoq kut\w*",
        r"kutdim", r"kutib qoldim", r"kutaverib", r"sovuq (?:keldi|edi|bo'lib|holda)", r"sovib (?:qol\w*|ket\w*|keldi)",
        r"sovigan", r"muzdek", r"sekin\w*", r"vaqtida (?:kelmadi|yetkaz\w*)", r"yetkazish (?:uzoq|sekin)",
        r"(?:ikki|uch|bir yarim) soat\w*",
    ], [
        r"опозда\w*", r"опоздани\w*", r"задерж\w*", r"долго\w*", r"ждал\w*", r"жду\b", r"ждать", r"прожд\w*",
        r"полтора часа", r"через (?:час|два часа|полтора)", r"холодн\w*", r"остыл\w*", r"остывш\w*",
        r"медленн\w*", r"поздно (?:привез|приехал|доставил)\w*", r"не вовремя",
        r"(?:два|три|полтора|целый|почти|больше) час\w*", r"(?:вез|везли|ехал)\w* (?:почти |целый |больше )?(?:час|два|полтора)",
    ])],
    "courier_behaviour": [(1, [
        r"kur'?y?er\w*", r"yetkazib beruvchi\w*", r"dostavkachi\w*", r"haydovchi\w*",
    ], [
        r"курьер\w*", r"доставщик\w*", r"водител\w*",
    ]), (2, [
        r"qo'pol\w*", r"hurmatsiz\w*", r"baqir\w*", r"odobsiz\w*", r"beadab\w*", r"so'kin\w*", r"xunuk gapir\w*",
    ], [
        r"груб\w*", r"нагруб\w*", r"хам\w*", r"невежлив\w*", r"кричал\w*", r"наорал\w*", r"не поздоровал\w*",
    ])],
    "price": [(2, [
        r"qimmat\w*", r"narx\w*", r"pulim yo'q", r"pul yo'q", r"arzon emas", r"arzonroq", r"tejay\w*", r"tejash\w*",
        r"byudjet\w*", r"hamyonbop emas", r"yetkazib berish puli", r"dostavka puli",
    ], [
        r"дорог\w*", r"цен[аыуе]\b", r"ценник\w*", r"дешевл\w*", r"подорожал\w*", r"стоимост\w*", r"эконом\w*",
        r"бюджет\w*", r"денег", r"платн\w* доставк\w*", r"доставк\w* платн\w*", r"наценк\w*",
    ]), (1, [r"chegirma\w*"], [r"скид\w*"])],
    "moved_or_away": [(2, [
        r"ko'chib", r"ko'chdim", r"ko'chdik", r"boshqa (?:shahar|tuman|viloyat|davlat|mamlakat|mahalla)\w*",
        r"chet ?el\w*", r"xorij\w*", r"safarda", r"safarga", r"komandirovka\w*", r"ta'til\w*", r"otpusk\w*",
        r"toshkentda (?:emas|yo'q)", r"shaharda (?:emas|yo'q)", r"yashamay\w*", r"uzoqda", r"yetkazib berishmaydi",
        r"yetkazishmaydi", r"ketgan edim", r"ketgandim",
    ], [
        r"переехал\w*", r"переезд\w*", r"в другом (?:городе|районе|стране)", r"в друг(?:ой|ую) (?:город|район|страну)",
        r"уехал\w*", r"командировк\w*", r"в отъезде", r"не было в (?:городе|ташкенте)", r"за границ\w*",
        r"в отпуск\w*", r"не живу", r"далеко", r"не доставляете", r"зон\w* доставки", r"меня не было",
    ])],
    "switched_competitor": [(2, [
        r"boshqa (?:restoran|kafe|oshxona)\w*", r"boshqa joydan", r"yandex\w*", r"yandeks\w*", r"uzum\w*",
        r"tezkor\w*", r"e?xpress ?24", r"ekspress ?24", r"agregator\w*", r"raqobatchi\w*",
        r"yangi (?:restoran|kafe|oshxona|joy)\w*", r"yaqinroq\w* (?:joy|restoran|kafe)\w*",
    ], [
        r"в другом (?:месте|ресторане|кафе|заведении)", r"друг(?:ой|ом|ие|их|ое) (?:ресторан|кафе|заведени)\w*",
        r"яндекс\w*", r"узум\w*", r"тезкор\w*", r"экспресс ?24", r"агрегатор\w*", r"конкурент\w*",
        r"нов(?:ое|ый|ую) (?:кафе|ресторан|место)", r"рядом (?:открыл\w*|есть)", r"ближе к дому",
    ])],
    "ordering_problem": [(2, [
        r"ilova\w*", r"sayt\w*", r"dastur\w*", r"telegram ?bot\w*", r"operator\w*",
        r"telefonni? (?:ko'tarmay\w*|ko'tarishma\w*|olishma\w*)", r"ko'tarishmadi",
        r"buyurtma (?:bera olmadim|berolmadim|o'tmadi|qabul qilinmadi|qabul qilishmadi|qilolmadim)",
        r"to'lov\w* (?:o'tmadi|ishlamadi|o'tmay)", r"karta\w* (?:o'tmadi|ishlamadi)", r"ochilmay\w*",
        r"ishlamay qol\w*", r"xato (?:chiqdi|berdi|chiqar\w*)", r"bog'lanib bo'lmadi",
    ], [
        r"приложени\w*", r"сайт\w*", r"бот\b", r"бота\b", r"телеграм\w*", r"оператор\w*", r"не дозвон\w*",
        r"не бер(?:ут|ет) трубку", r"трубку не бер\w*", r"не (?:смог|смогла|получилось) (?:заказать|оформить|оплатить)",
        r"оплат\w* не прош\w*", r"не прошла оплата", r"карт\w* не прош\w*", r"не работал\w*", r"не работает",
        r"глюч\w*", r"завис\w*", r"ошибк\w*", r"не принял\w* заказ", r"неудобно заказывать", r"сложно заказ\w*",
    ])],
    "health_diet": [(2, [
        r"parhez\w*", r"dieta\w*", r"ozish\w*", r"ozyapman", r"ozmoqchi\w*", r"vazn\w*", r"shifokor\w*",
        r"doktor\w*", r"vrach\w*", r"kasal\w*", r"sog'lig'\w*", r"sog'lom ovqat\w*", r"qand\b", r"qandli\w*", r"qand kasal\w*", r"diabet\w*",
        r"homilador\w*", r"oshqozon\w*", r"to'g'ri ovqatlan\w*",
    ], [
        r"диет\w*", r"худе\w*", r"похуде\w*", r"вес\b", r"веса\b", r"врач\w*", r"доктор\w*", r"здоровь\w*",
        r"здоров(?:ое|ая) (?:питани|еда)\w*", r"болел\w*", r"болезн\w*", r"диабет\w*", r"сахар\w*", r"беремен\w*",
        r"правильн\w* питани\w*", r"слежу за питанием", r"желуд\w*", r"жирное нельзя", r"запретил жирное",
    ])],
}

_COMPILED = {reason: [(w, _uz(uz), _ru(ru)) for w, uz, ru in rules] for reason, rules in _REASON_RULES.items()}
# On a tie the earlier reason wins: specific complaints before broad ones.
_TIE_ORDER = ["late_delivery", "courier_behaviour", "wrong_or_missing_items", "food_quality", "ordering_problem",
              "health_diet", "switched_competitor", "price", "moved_or_away", "other"]


def reason_scores(text: str) -> dict[str, int]:
    latin, russian = normalize(text)
    scores: dict[str, int] = {}
    for reason, rules in _COMPILED.items():
        total = 0
        for weight, uz_rx, ru_rx in rules:
            total += weight * (len(uz_rx.findall(latin)) + len(ru_rx.findall(russian)))
        if total:
            scores[reason] = total
    return scores


def _best(scores: dict[str, int]) -> tuple[str, int, int]:
    """-> (reason, top score, margin over the runner-up)."""
    if not scores:
        return "other", 0, 0
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], _TIE_ORDER.index(kv[0])))
    top = ranked[0][1]
    second = ranked[1][1] if len(ranked) > 1 else 0
    return ranked[0][0], top, top - second


def guess_reason(text: str) -> tuple[str, int]:
    """Quick guess for one utterance (the script uses it to pick the follow-up probe)."""
    reason, score, _ = _best(reason_scores(text))
    return reason, score


# ---------------------------------------------------------------- details

_DISHES: list[tuple[str, list[str], list[str]]] = [
    ("Osh", [r"osh(?:ni|ning|da|dan|ga|imiz|i)?\b", r"palov\w*", r"plov\w*"], [r"плов\w*"]),
    ("Lag'mon", [r"lag'mon\w*"], [r"лагман\w*"]),
    ("Manti", [r"manti\w*", r"manty\w*"], [r"мант(?:ы|ов|ами|ах|и)\b"]),
    ("Shashlik", [r"shashlik\w*", r"kabob\w*"], [r"шашлык\w*"]),
    ("Lavash", [r"lavash\w*"], [r"лаваш\w*"]),
    ("Shaurma", [r"shaurma\w*", r"shaverma\w*"], [r"шаурм\w*", r"шаверм\w*"]),
    ("Burger", [r"(?:gam)?burger\w*"], [r"(?:гам)?бургер\w*"]),
    ("Norin", [r"norin\w*"], [r"нарын\w*"]),
    ("Sho'rva", [r"sho'rva\w*", r"shurpa\w*"], [r"шурп\w*"]),
    ("Chuchvara", [r"chuchvara\w*"], [r"чучвар\w*"]),
    ("Somsa", [r"somsa\w*", r"samsa\w*"], [r"самс\w*"]),
    ("Pitsa", [r"pitsa\w*", r"pizza\w*"], [r"пицц\w*"]),
    ("Dimlama", [r"dimlama\w*"], [r"димлам\w*"]),
    ("Mastava", [r"mastava\w*"], [r"мастав\w*"]),
    ("Hot-dog", [r"hot-?dog\w*"], [r"хот-?дог\w*"]),
]
_BRANCHES: list[tuple[str, list[str], list[str]]] = [
    ("Chilonzor", [r"chilonzor\w*", r"chilanzar\w*"], [r"чиланзар\w*"]),
    ("Yunusobod", [r"yunusobod\w*", r"yunusabad\w*"], [r"юнусабад\w*"]),
    ("Mirzo Ulug'bek", [r"mirzo[- ]?ulug'bek\w*", r"ulug'bek\w*"], [r"(?:мирзо[- ]?)?улугбек\w*"]),
    ("Yakkasaroy", [r"yakkasaro?y\w*", r"yakkasaray\w*"], [r"яккасара\w*"]),
    ("Shayxontohur", [r"shay[xh]ontoh?ur\w*", r"shayxanta[xh]ur\w*"], [r"шайхантах?ур\w*"]),
    ("Olmazor", [r"olmazor\w*", r"almazar\w*"], [r"алмазар\w*"]),
    ("Sergeli", [r"sergeli\w*"], [r"сергел\w*"]),
    ("Uchtepa", [r"uchtepa\w*"], [r"учтеп\w*"]),
    ("Yashnobod", [r"yashnobod\w*", r"yashnabad\w*"], [r"яшнабад\w*"]),
    ("Mirobod", [r"mirobod\w*", r"mirabad\w*"], [r"мирабад\w*"]),
    ("Bektemir", [r"bektemir\w*"], [r"бектемир\w*"]),
    ("Yangihayot", [r"yangihayot\w*"], [r"янгихаёт\w*", r"янгихает\w*"]),
    ("Chorsu", [r"chorsu\w*"], [r"чорсу\w*"]),
]
_DISH_RX = [(name, _uz(uz), _ru(ru)) for name, uz, ru in _DISHES]
_BRANCH_RX = [(name, _uz(uz), _ru(ru)) for name, uz, ru in _BRANCHES]

# Russian spoken forms, used by the simulated guest.
DISH_RU = {"Osh": "плов", "Lag'mon": "лагман", "Manti": "манты", "Shashlik": "шашлык", "Lavash": "лаваш",
           "Shaurma": "шаурма", "Burger": "бургер", "Norin": "нарын", "Sho'rva": "шурпа", "Chuchvara": "чучвара",
           "Somsa": "самса", "Pitsa": "пицца", "Dimlama": "димлама", "Mastava": "мастава", "Hot-dog": "хот-дог"}
BRANCH_RU = {"Chilonzor": "Чиланзар", "Yunusobod": "Юнусабад", "Mirzo Ulug'bek": "Мирзо-Улугбек",
             "Yakkasaroy": "Яккасарай", "Shayxontohur": "Шайхантахур", "Olmazor": "Алмазар", "Sergeli": "Сергели",
             "Uchtepa": "Учтепа", "Yashnobod": "Яшнабад", "Mirobod": "Мирабад", "Bektemir": "Бектемир",
             "Yangihayot": "Янгихаёт", "Chorsu": "Чорсу"}


def _first(table, text: str) -> str | None:
    latin, russian = normalize(text)
    hits = []
    for name, uz_rx, ru_rx in table:
        positions = [m.start() for m in uz_rx.finditer(latin)] + [m.start() for m in ru_rx.finditer(russian)]
        if positions:
            hits.append((min(positions), name))
    return min(hits)[1] if hits else None


def find_dish(text: str, menu: list[str] | None = None) -> str | None:
    latin = normalize(text)[0]
    for item in menu or []:  # menu words given by the caller win over the built-in list
        if item and cyr_to_lat(normalize_apostrophes(item)).lower() in latin:
            return item
    return _first(_DISH_RX, text)


def find_branch(text: str) -> str | None:
    return _first(_BRANCH_RX, text)


_UZ_MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr",
              "dekabr"]
_RU_MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
                  "ноября", "декабря"]
_RU_MONTHS_PREP = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре", "октябре",
                   "ноябре", "декабре"]
_UZ_NUM = {"bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "besh": 5}
_RU_NUM = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5}

_UZ_DAY_MONTH = re.compile(rf"(\d{{1,2}})\s*-?\s*({'|'.join(_UZ_MONTHS)})")
_UZ_MONTH = re.compile(rf"(?<![\w'])((?:{'|'.join(m for m in _UZ_MONTHS if m != 'may')})\w*|may(?:da| oyida| oyi)\b)")
_RU_DAY_MONTH = re.compile(rf"(\d{{1,2}})\s+({'|'.join(_RU_MONTHS_GEN)})")
_RU_MONTH = re.compile(rf"в ({'|'.join(_RU_MONTHS_PREP)})")


def _shift_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def _year_for(month: int, today: date) -> int:
    return today.year if month <= today.month else today.year - 1


def _count(word: str, table: dict[str, int]) -> int:
    return int(word) if word.isdigit() else table.get(word, 1)


def find_date(text: str, today: date) -> str | None:
    """Rough date of the bad experience: 'YYYY-MM-DD' when a day is known, else 'YYYY-MM'."""
    latin, russian = normalize(text)
    if m := _UZ_DAY_MONTH.search(latin):
        month = _UZ_MONTHS.index(m.group(2)) + 1
        return _safe_date(_year_for(month, today), month, int(m.group(1)))
    if m := _RU_DAY_MONTH.search(russian):
        month = _RU_MONTHS_GEN.index(m.group(2)) + 1
        return _safe_date(_year_for(month, today), month, int(m.group(1)))
    if m := _RU_MONTH.search(russian):
        month = _RU_MONTHS_PREP.index(m.group(1)) + 1
        return f"{_year_for(month, today)}-{month:02d}"
    if re.search(r"o'?tgan (?:oy|oyda)", latin) or re.search(r"в прошлом месяце|месяц назад", russian):
        return _shift_months(today, 1).strftime("%Y-%m")
    if re.search(r"o'?tgan hafta", latin) or re.search(r"на прошлой неделе|неделю назад", russian):
        return (today - timedelta(days=7)).isoformat()
    if m := re.search(r"(bir|ikki|uch|to'?rt|besh|\d) (hafta|oy) (?:oldin|avval)", latin):
        n = _count(m.group(1), _UZ_NUM)
        return (today - timedelta(days=7 * n)).isoformat() if m.group(2) == "hafta" else \
            _shift_months(today, n).strftime("%Y-%m")
    if m := re.search(r"(\w+) (недел[иью]|месяц\w*) назад", russian):
        n = _count(m.group(1), _RU_NUM)
        return (today - timedelta(days=7 * n)).isoformat() if m.group(2).startswith("недел") else \
            _shift_months(today, n).strftime("%Y-%m")
    if m := _UZ_MONTH.search(latin):
        word = m.group(1)
        month = next(i + 1 for i, name in enumerate(_UZ_MONTHS) if word.startswith(name))
        return f"{_year_for(month, today)}-{month:02d}"
    return None


def _safe_date(year: int, month: int, day: int) -> str:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return f"{year}-{month:02d}"


# (english note, uzbek words for the summary, uzbek-latin patterns, russian patterns)
_NOTES: list[tuple[str, str, list[str], list[str]]] = [
    ("food arrived cold", "ovqat sovuq kelgan", [r"sovuq\w*", r"sovib", r"sovigan", r"muzdek"],
     [r"холодн\w*", r"остыл\w*", r"остывш\w*"]),
    ("waited about 1.5 hours", "1,5 soatcha kutgan", [r"bir yarim soat\w*"], [r"полтора часа"]),
    ("waited about 2 hours", "2 soatcha kutgan", [r"ikki soat\w*"], [r"два часа"]),
    ("courier was rude", "kuryer qo'pol muomala qilgan",
     [r"qo'pol\w*", r"baqir\w*", r"hurmatsiz\w*", r"odobsiz\w*"],
     [r"груб\w*", r"нагруб\w*", r"хам\w*", r"кричал\w*", r"невежлив\w*"]),
    ("items missing", "buyurtmaning bir qismi kelmagan", [r"(?:yarmi|bir qismi) kelmadi", r"solishmagan", r"kelmadi"],
     [r"забыли", r"не положил\w*", r"половин\w* заказа", r"не было"]),
    ("wrong items", "boshqa taom kelgan", [r"adashtir\w*", r"o'rniga", r"chalkashtir\w*"],
     [r"перепута\w*", r"вместо", r"не то\b"]),
    ("problem with the app or website", "ilova yoki saytda muammo", [r"ilova\w*", r"sayt\w*"],
     [r"приложени\w*", r"сайт\w*"]),
    ("could not reach the operator", "operatorga ulanib bo'lmagan", [r"operator\w*", r"ko'tarishmadi"],
     [r"оператор\w*", r"не дозвон\w*", r"трубку"]),
    ("uses Yandex Eats", "Yandex Eats'dan foydalanmoqda", [r"yandex\w*", r"yandeks\w*"], [r"яндекс\w*"]),
    ("uses Uzum Tezkor", "Uzum Tezkor'dan foydalanmoqda", [r"uzum\w*", r"tezkor\w*"], [r"узум\w*", r"тезкор\w*"]),
    ("delivery fee too high", "yetkazib berish puli qimmat", [r"yetkazib berish puli", r"dostavka puli"],
     [r"платн\w* доставк\w*", r"доставк\w* платн\w*"]),
]
_NOTE_RX = [(en, uz_words, _uz(uz), _ru(ru)) for en, uz_words, uz, ru in _NOTES]
_NOTE_FOR = {  # which notes make sense for which reason
    "late_delivery": {"food arrived cold", "waited about 1.5 hours", "waited about 2 hours"},
    "courier_behaviour": {"courier was rude", "food arrived cold"},
    "wrong_or_missing_items": {"items missing", "wrong items"},
    "ordering_problem": {"problem with the app or website", "could not reach the operator"},
    "switched_competitor": {"uses Yandex Eats", "uses Uzum Tezkor"},
    "price": {"delivery fee too high"},
    "food_quality": {"food arrived cold"},
}


def find_notes(text: str, reason: str) -> list[tuple[str, str]]:
    latin, russian = normalize(text)
    allowed = _NOTE_FOR.get(reason, set())
    return [(en, uz) for en, uz, uz_rx, ru_rx in _NOTE_RX
            if en in allowed and (uz_rx.search(latin) or ru_rx.search(russian))]


_POSITIVE = (_uz([r"mazali edi", r"yoqardi", r"yaxshi edi", r"zo'r edi", r"hammasi yaxshi", r"hammasi joyida"]),
             _ru([r"вкусно было", r"нравил\w*", r"вс[её] было (?:хорошо|нормально|отлично)", r"отличн\w*"]))

SUMMARY_UZ = {
    "food_quality": "Mehmon taom sifatidan norozi bo'lgani uchun buyurtma bermay qo'ygan",
    "wrong_or_missing_items": "Mehmonga buyurtma noto'g'ri yoki to'liq bo'lmagan holda kelgan",
    "late_delivery": "Mehmon yetkazib berish kechikkani uchun buyurtma bermay qo'ygan",
    "courier_behaviour": "Mehmon kuryerning muomalasidan norozi",
    "price": "Mehmon narxlarni qimmat deb hisoblaydi",
    "moved_or_away": "Mehmon boshqa joyga ko'chgan yoki shaharda bo'lmagan",
    "switched_competitor": "Mehmon boshqa restoran yoki yetkazib berish xizmatiga o'tgan",
    "ordering_problem": "Mehmon buyurtma berishda muammoga duch kelgan (ilova, sayt yoki telefon)",
    "health_diet": "Mehmon sog'lig'i yoki parhez sababli buyurtma bermayapti",
    "other": "Mehmon boshqa sabab aytdi",
}


def summary_uz(reason: str, details: dict, wants_callback: bool | None, note_uz: str | None = None) -> str:
    parts = [p for p in (note_uz, f"taom: {details['dish']}" if details.get("dish") else None,
                         f"filial: {details['branch']}" if details.get("branch") else None,
                         f"sana: {details['approx_date']}" if details.get("approx_date") else None) if p]
    text = SUMMARY_UZ.get(reason, SUMMARY_UZ["other"]) + (f" ({'; '.join(parts)})" if parts else "") + "."
    if wants_callback is True:
        text += " Menejer bog'lanishini xohlaydi."
    elif wants_callback is False:
        text += " Qayta bog'lanishni xohlamaydi."
    return text


def make_quote(texts: list[str]) -> str:
    parts = [re.sub(r"\s+", " ", t.strip()) for t in texts if t and t.strip()]
    quote = scrub(" ".join(part if part[-1] in ".!?…" or i == len(parts) - 1 else part + "."
                           for i, part in enumerate(parts)))
    if len(quote) > QUOTE_MAX:
        quote = quote[: QUOTE_MAX - 1].rstrip() + "…"
    return quote


# ---------------------------------------------------------------- transcript helpers


def guest_lines(transcript: list[dict], *tags: str) -> list[str]:
    return [line.get("text") or "" for line in transcript if line.get("role") == "guest" and line.get("tag") in tags]


def heard_reason(transcript: list[dict]) -> bool:
    return bool(guest_lines(transcript, TAG_REASON))


def callback_answer(transcript: list[dict]) -> bool | None:
    answer = None
    for line in transcript:
        if line.get("role") == "guest" and line.get("tag") in (TAG_CALLBACK_YES, TAG_CALLBACK_NO):
            answer = line["tag"] == TAG_CALLBACK_YES
    return answer


def to_date(now: datetime | date | None) -> date:
    if isinstance(now, datetime):
        return now.date()
    if isinstance(now, date):
        return now
    return date.today()


def keyword_insight(transcript: list[dict], *, language: str, now: datetime | date | None = None,
                    menu: list[str] | None = None) -> dict | None:
    """Offline insight from an interview transcript; None when the guest gave no reason."""
    reasons = guest_lines(transcript, TAG_REASON)
    if not reasons:
        return None
    detail_lines = guest_lines(transcript, TAG_DETAIL)
    primary, secondary = " ".join(reasons), " ".join(detail_lines)
    # The answer to "why?" counts double; the follow-up answer adds detail and breaks ties.
    scores = {reason: 2 * score for reason, score in reason_scores(primary).items()}
    for reason, score in reason_scores(secondary).items():
        scores[reason] = scores.get(reason, 0) + score
    reason, top, margin = _best(scores)
    everything = f"{primary} {secondary}"
    notes = find_notes(everything, reason)
    details = {
        "dish": find_dish(everything, menu),
        "branch": find_branch(everything),
        "approx_date": find_date(everything, to_date(now)),
        "note": "; ".join(en for en, _ in notes) or None,
    }
    latin, russian = normalize(everything)
    if reason in COMPLAINTS:
        sentiment = "negative"
    elif _POSITIVE[0].search(latin) or _POSITIVE[1].search(russian):
        sentiment = "positive"
    else:
        sentiment = "neutral"
    wants_callback = callback_answer(transcript)
    confidence = 0.3 if top == 0 else round(min(0.85, 0.45 + 0.05 * top + (0.1 if margin >= 2 else 0)), 2)
    return {
        "reason": reason,
        "details": details,
        "sentiment": sentiment,
        "summary": summary_uz(reason, details, wants_callback, "; ".join(uz for _, uz in notes) or None),
        "quote": make_quote(reasons + detail_lines),
        "wants_callback": wants_callback,
        "language": language,
        "source": "keywords",
        "model": None,
        "confidence": confidence,
    }
