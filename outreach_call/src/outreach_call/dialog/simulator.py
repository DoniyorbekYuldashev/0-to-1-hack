"""Simulated guests for dry-run calls: a text dialog instead of a phone call."""

from __future__ import annotations

import hashlib

from .script import AFTER_OBJECTION, CONFIRM, GREET, OFFER

# persona -> language -> state -> list of replies (used in order when a state repeats)
PERSONAS: dict[str, dict[str, dict[str, list[str]]]] = {
    "interested": {
        "uz": {GREET: ["Ha, eshitaman"], OFFER: ["Ha, buyurtma beraman"], CONFIRM: ["Ha, takrorlang"]},
        "ru": {GREET: ["Да, слушаю"], OFFER: ["Да, давайте закажу"], CONFIRM: ["Да, повторите"]},
    },
    "objection_then_yes": {
        "uz": {GREET: ["Ha, gapiring"], OFFER: ["Hmm, sizlarda biroz qimmat-da"], AFTER_OBJECTION: ["Mayli, sinab ko'raman"],
               CONFIRM: ["Yo'q, yozib oldim, rahmat"]},
        "ru": {GREET: ["Да, говорите"], OFFER: ["Ну, у вас дороговато"], AFTER_OBJECTION: ["Ладно, попробую"],
               CONFIRM: ["Нет, записал, спасибо"]},
    },
    "question_then_yes": {
        "uz": {GREET: ["Kim bu?", "Ha, mayli"], OFFER: ["Qachongacha amal qiladi?", "Ha, olaman"], CONFIRM: ["Ha"]},
        "ru": {GREET: ["А кто это?", "Да, хорошо"], OFFER: ["До скольки действует?", "Да, закажу"], CONFIRM: ["Да"]},
    },
    "not_interested": {
        "uz": {GREET: ["Ha"], OFFER: ["Yo'q, kerak emas"]},
        "ru": {GREET: ["Да"], OFFER: ["Нет, не надо"]},
    },
    "two_objections": {
        "uz": {GREET: ["Ha"], OFFER: ["Hozir ovqatlandim"], AFTER_OBJECTION: ["Baribir qimmat"]},
        "ru": {GREET: ["Да"], OFFER: ["Я уже поел"], AFTER_OBJECTION: ["Всё равно дорого"]},
    },
    "callback": {
        "uz": {GREET: ["Hozir bandman, keyinroq qo'ng'iroq qiling"]},
        "ru": {GREET: ["Я сейчас занят, перезвоните позже"]},
    },
    "opt_out": {
        "uz": {GREET: ["Menga boshqa qo'ng'iroq qilmang"]},
        "ru": {GREET: ["Больше мне не звоните"]},
    },
    "silent": {
        "uz": {GREET: ["", ""]},
        "ru": {GREET: ["", ""]},
    },
}

# Picked deterministically from request_id when the request does not name a persona.
_WEIGHTS = [("interested", 25), ("objection_then_yes", 15), ("question_then_yes", 5), ("not_interested", 20),
            ("two_objections", 5), ("callback", 10), ("opt_out", 3), ("no_answer", 17)]


def pick_persona(request_id: str, requested: str | None = None) -> str:
    if requested in PERSONAS or requested == "no_answer":
        return requested
    bucket = int(hashlib.sha256(request_id.encode()).hexdigest(), 16) % sum(w for _, w in _WEIGHTS)
    for name, weight in _WEIGHTS:
        if bucket < weight:
            return name
        bucket -= weight
    return "interested"


class SimulatedGuest:
    def __init__(self, persona: str, lang: str) -> None:
        self.lines = PERSONAS[persona]["ru" if lang == "ru" else "uz"]
        self.used: dict[str, int] = {}

    def reply(self, state: str) -> str:
        options = self.lines.get(state) or [""]
        i = self.used.get(state, 0)
        self.used[state] = i + 1
        return options[min(i, len(options) - 1)]
