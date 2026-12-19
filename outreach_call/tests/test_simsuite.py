"""Quality gates on the simulated-caller suite (offline guests; the Claude guest is checked with a fake client)."""

from __future__ import annotations

from types import SimpleNamespace

from outreach_call.simsuite import GATES, Case, ClaudeGuest, offline_cases, run_case, run_suite


def test_offline_suite_passes_every_gate():
    summary, results = run_suite()
    assert summary["failed_gates"] == [], summary
    assert summary["opt_out_ok"] == 1.0 and summary["opt_out_ok_n"] >= 5
    assert summary["template_ok"] == 1.0 and summary["clean_ok"] == 1.0 and summary["grounded_ok"] == 1.0
    assert set(summary["reason_ok_by_twist"]) == {"none", "robot", "price", "human"}
    assert summary["max_hear_ms"] < 50  # the script never waits on anything between turns


def test_cases_cover_languages_reasons_twists_and_refusals():
    cases = offline_cases()
    assert {c.language for c in cases} == {"uz_latn", "uz_cyrl", "ru"}
    assert {c.twist for c in cases} == {None, "robot", "price", "human"}
    assert {c.answer for c in cases} == {"answers", "declined", "opt_out"}
    assert set(GATES) >= {"reason_ok", "opt_out_ok", "template_ok", "grounded_ok"}


def test_human_twist_counts_as_callback_yes():
    result = run_case(Case("ru", "late_delivery", 0, wants_callback=False, twist="human"))
    assert result["callback_ok"] and result["insight"]["wants_callback"] is True
    assert result["completed"] and result["reason_ok"]


class FakeClaude:
    """Plays a scripted guest; records what the persona model was sent."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = list(lines)
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(dict(kwargs, messages=list(kwargs["messages"])))
        text = self.lines.pop(0) if self.lines else ""
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


def test_claude_guest_plays_from_the_truth_card():
    case = Case("uz_latn", "late_delivery", 0, wants_callback=True)
    fake = FakeClaude(["Ha, gapiring", "Ovqat juda kech keldi, osh sovib qolgan edi", "O'tgan oy, Chilonzor filialidan",
                       "Ha, mayli"])
    result = run_case(case, ClaudeGuest(case, fake))
    assert result["reason_ok"] and result["callback_ok"] and result["template_ok"] and result["grounded_ok"]
    first = fake.calls[0]
    assert first["model"] == "claude-haiku-5-5" and first["thinking"] == {"type": "disabled"}
    assert "delivery was very late" in first["system"] and "Uzbek, Latin script" in first["system"]
    assert [m["role"] for m in fake.calls[-1]["messages"]][-1] == "user"
