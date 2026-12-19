"""refill-sms: dry-run a batch, preview templates, send a test SMS, run the service."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .channel import Channel
from .config import Settings
from .messages import TASHKENT, TEMPLATES, build_message, parse_time, templates_for_moderation
from .phone import mask_phone, normalize_phone
from .providers import Provider, make_provider
from .segments import count_segments, normalize
from .store import Store


def _settings(**overrides) -> Settings:
    return replace(Settings.from_env(), **overrides)


def dry_run(path: str, now: str | None) -> None:
    requests = json.loads(Path(path).read_text(encoding="utf-8"))
    # Forced dry run and an in-memory store: repeatable and it can never send.
    moment = parse_time(now)
    channel = Channel(
        _settings(dry_run=True), store=Store(), clock=(lambda: moment) if moment else None
    )
    total = messages = 0
    print(f"Price: {channel.settings.price_uzs_per_segment} UZS per segment. Nothing is sent.\n")
    for index, request in enumerate(requests, 1):
        request = {**request, "dry_run": True}
        estimate = channel.estimate(request)
        seen = channel.status(request["request_id"])
        result = channel.send(request)
        duplicate = seen["reason"] != "unknown_request" and seen["status"] != "blocked"
        print(
            f"#{index} {request['request_id']} guest={request['guest_ref']} "
            f"{request.get('language')} variant={request.get('variant')}"
        )
        print(f"    {estimate['message']}")
        forced = f", UCS-2 because of {estimate['non_gsm7'][:8]!r}" if estimate["non_gsm7"] else ""
        print(
            f"    {estimate['encoding']}: {estimate['chars']} chars, {estimate['segments']} segment(s), "
            f"{estimate['segments'] * estimate['price_uzs_per_segment']} UZS{forced}"
        )
        if duplicate:
            print(f"    -> duplicate request_id, not sent again (status {result['status']})\n")
            continue
        reason = f" ({result['reason']})" if result["reason"] else ""
        detail = result["events"][-1]["detail"]
        note = f": {detail}" if detail and detail != result["reason"] else ""
        print(f"    -> {result['status']}{reason}{note}\n")
        if result["status"] in ("sent", "queued"):
            messages += 1
            total += estimate["cost_uzs"]
    print(f"Would send {messages} message(s) for {total} UZS.")


def preview(restaurant: str, dish: str, discount: int, first_name: str) -> None:
    channel = Channel(_settings(dry_run=True), store=Store())
    offer = {
        "promo_code": "QYT-7F3K",
        "discount_pct": discount,
        "dish": dish,
        "valid_from": "2026-12-19T15:00:00+05:00",
        "valid_to": "2026-12-19T17:00:00+05:00",
    }
    for language in TEMPLATES:
        for label, value in (("offer", offer), ("no offer", None)):
            message = build_message(
                language, restaurant, value, first_name or None, channel.settings.opt_out_contact
            )
            info = channel.estimate({"message": message, "language": language})
            print(
                f"{language} {label}: {info['encoding']}, {info['chars']} chars, "
                f"{info['segments']} segment(s), {info['cost_uzs']} UZS\n    {message}"
            )


def templates() -> None:
    for language, texts in templates_for_moderation(Settings.from_env().opt_out_contact).items():
        print(language)
        for text in texts:
            print(f"    {text}")


def _test_text(provider: Provider, language: str, settings: Settings) -> str:
    if provider.name == "eskiz":
        return "Bu Eskiz dan test"  # an Eskiz test account accepts only its fixed texts
    today = datetime.now(TASHKENT).date().isoformat()
    offer = {
        "promo_code": "QYT-TEST",
        "discount_pct": 15,
        "dish": "Osh",
        "valid_from": f"{today}T15:00:00",
        "valid_to": f"{today}T17:00:00",
    }
    return build_message(language, "Demo Osh", offer, opt_out_contact=settings.opt_out_contact)


def send_test(
    language: str,
    text: str | None,
    *,
    provider: Provider | None = None,
    ask: Callable[[str], str] = input,
    wait_seconds: float = 30,
) -> int:
    """One real SMS to a number typed at the prompt: never an argument, so it stays out of history."""
    settings = Settings.from_env()
    try:
        provider = provider or make_provider(settings)
    except ValueError as error:
        print(f"Not configured: {error}. Put them in outreach_sms/.env (see .env.example).")
        return 1
    text = normalize(text or _test_text(provider, language, settings), language)
    try:
        phone = normalize_phone(ask("Phone number to send to (+998...): "))
        if not phone:
            print("That is not an Uzbek number (+998 and 9 digits). Nothing sent.")
            return 1
        info = count_segments(text)
        print(f"Via {provider.name} to {mask_phone(phone)}, {info.segments} segment(s):\n    {text}")
        if ask("Send this one real SMS? Type yes: ").strip().lower() != "yes":
            print("Nothing sent.")
            return 0
    except (EOFError, KeyboardInterrupt):
        print("\nNothing sent. Run this yourself in a terminal.")
        return 1
    receipt = provider.send(phone, text, f"test-{uuid.uuid4()}", ttl_seconds=600)
    if not receipt.ok:
        print(f"Failed: {receipt.detail}")
        return 1
    print(f"Accepted by {provider.name}.")
    state_of = getattr(provider, "state", None)
    seen, deadline = None, time.monotonic() + wait_seconds
    while state_of and time.monotonic() < deadline:
        state = state_of(receipt.provider_ref)
        if state and state != seen:
            print(f"State: {state}")
            seen = state
        if state in ("Delivered", "Failed"):
            break
        time.sleep(2)
    return 1 if seen == "Failed" else 0


def serve(host: str, port: int) -> None:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(), host=host, port=port)


def main(argv: list[str] | None = None) -> None:
    # The Windows console may not be UTF-8; Cyrillic must still print.
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="refill-sms")
    commands = parser.add_subparsers(dest="command", required=True)

    batch = commands.add_parser("dry-run", help="run a JSON list of requests without sending")
    batch.add_argument("file")
    batch.add_argument("--now", help="simulated time, ISO 8601 (default: now)")

    show = commands.add_parser("preview", help="all templates with segments and cost")
    show.add_argument("--restaurant", default="Demo Osh")
    show.add_argument("--dish", default="Osh")
    show.add_argument("--discount", type=int, default=15)
    show.add_argument("--first-name", default="Aziz")

    commands.add_parser("templates", help="texts to submit for provider moderation")

    test = commands.add_parser("send-test", help="send ONE real SMS to a number you type")
    test.add_argument("--language", choices=list(TEMPLATES), default="uz_latn")
    test.add_argument("--text", help="your own text instead of the sample offer")

    server = commands.add_parser("serve", help="HTTP service")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8701)

    args = parser.parse_args(argv)
    if args.command == "dry-run":
        dry_run(args.file, args.now)
    elif args.command == "preview":
        preview(args.restaurant, args.dish, args.discount, args.first_name)
    elif args.command == "templates":
        templates()
    elif args.command == "send-test":
        raise SystemExit(send_test(args.language, args.text))
    else:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        serve(args.host, args.port)


if __name__ == "__main__":
    main()
