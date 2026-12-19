"""qayt-call: dry-run text calls, the HTTP service, the browser voice demo and a provider benchmark."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from .channel import CallChannel
from .config import PROJECT_DIR, Settings
from .store import Store
from .timeutil import iso, now_tashkent, parse_time


def _load(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data[0] if isinstance(data, list) else data


def _print_transcript(lines: list[dict]) -> None:
    for line in lines:
        if line["role"] == "agent":
            print(f"  AI    : {line['text']}")
        else:
            meta = f"[{line['intent']}" + (f"/{line['objection']}" if line.get("objection") else "") + (
                f"/{line['question']}" if line.get("question") else "") + (
                f", tag={line['tag']}" if line.get("tag") else "") + f" via {line['nlu']}]"
            print(f"  GUEST : {line['text'] or '(silence)'}   {meta}")


def cmd_dry_run(args: argparse.Namespace) -> int:
    req = _load(args.request)
    req["dry_run"] = True
    if args.new_id:
        req["request_id"] = f"{req.get('request_id', 'call')}-{uuid.uuid4().hex[:6]}"
    simulate = dict(req.get("simulate") or {})
    if args.persona:
        simulate["persona"] = args.persona
    if args.reason or args.answer:  # interview options imply the interview guest
        simulate["persona"] = "interview"
        if args.reason:
            simulate["reason"] = args.reason
        if args.answer:
            simulate["answer"] = args.answer
    if simulate:
        req["simulate"] = simulate
    now = parse_time(args.now) if args.now else (parse_time(req.get("send_at")) or now_tashkent())
    settings = Settings.from_env()
    store = Store(settings.db_path if args.persist else ":memory:")
    channel = CallChannel(settings, store=store, clock=lambda: now)
    print(f"clock      : {iso(now)} (Asia/Tashkent)")
    print(f"check      : {json.dumps(channel.check(req), ensure_ascii=False)}")
    print(f"estimate   : {channel.estimate_cost(req)} UZS (one answered call of {settings.expected_call_seconds} s)")

    if args.interactive:
        result, script = channel.open_call(req, ignore_hours=args.ignore_hours)
        if script is None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 1
        print(f"nlu        : {getattr(channel.nlu, 'name', '?')}   (type the guest's replies; empty line = silence)\n")
        started = time.perf_counter()
        turn = script.start()
        print(f"  AI    : {turn.text}")
        while not turn.done:
            try:
                said = input("  GUEST > ")
            except EOFError:
                break
            turn = script.hear(said)
            u = turn.understanding
            print(f"          [{u.intent}{'/' + u.objection if u.objection else ''}"
                  f"{'/' + u.question if u.question else ''} via {u.source}, {u.ms} ms]")
            print(f"  AI    : {turn.text}")
        result = channel.close_call(req["request_id"], script, time.perf_counter() - started)
    else:
        result = channel.send(req)
        lines = channel.transcript(req["request_id"]) or []
        if lines:
            print("\ndialog (simulated guest):")
            _print_transcript(lines)
    if result.get("purpose") == "interview":
        print("\ninsight (what Qayt's manager report gets):")
        print(json.dumps(result.get("insight"), ensure_ascii=False, indent=2))
    print("\nresult:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    req = _load(args.request)
    now = parse_time(args.now) if args.now else now_tashkent()
    channel = CallChannel(Settings.from_env(), store=Store(":memory:"), clock=lambda: now)
    print(json.dumps(channel.check(req, now), ensure_ascii=False))
    return 0


def _serve(args: argparse.Namespace, open_demo: bool) -> int:
    import uvicorn

    from .api import create_app

    app = create_app(demo_ignore_hours=args.ignore_hours)
    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"
    print(f"Qayt call channel on {url}  (demo: {url}/demo, API docs: {url}/docs)")
    if open_demo:
        threading.Timer(1.5, lambda: webbrowser.open(f"{url}/demo")).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    """Time each configured TTS provider on script lines, then each STT provider on that audio."""
    from .dialog.script import CallContext, CallScript
    from .voice.audio import mp3_to_pcm16, read_wav, resample
    from .voice.stt import make_stt
    from .voice.tts import make_tts

    settings = Settings.from_env()
    sample = _load(str(PROJECT_DIR / "samples" / f"request_{args.sample}.json"))
    ctx = CallContext("bench", sample["language"], settings.restaurant_name(sample["restaurant_id"]),
                      sample.get("offer"), parse_time(sample["send_at"]))
    script = CallScript(ctx)
    lines = [script.start().speech, script.hear("ha").speech, script.hear("qimmat").speech]
    tts_chain, stt_chain = make_tts(settings), make_stt(settings)
    print(f"TTS providers: {tts_chain.names or 'none'}   STT providers: {stt_chain.names or 'none'}\n")
    clips = []
    for provider in tts_chain.providers:
        for text in lines:
            t = time.perf_counter()
            try:
                audio = provider.synthesize(text, ctx.lang)
            except Exception as error:
                print(f"TTS {provider.name:10s} FAILED {type(error).__name__}: {error}")
                break
            ms = int((time.perf_counter() - t) * 1000)
            pcm = mp3_to_pcm16(audio.data) if audio.mime == "audio/mpeg" else resample(*read_wav(audio.data), 16000)
            secs = len(pcm) / 32000
            print(f"TTS {provider.name:10s} {ms:5d} ms for {len(text):3d} chars -> {secs:4.1f} s audio")
            clips.append((text, pcm))
    for provider in stt_chain.providers:
        for text, pcm in clips[:3]:
            t = time.perf_counter()
            try:
                heard = provider.transcribe(pcm, ctx.lang)
            except Exception as error:
                print(f"STT {provider.name:10s} FAILED {type(error).__name__}: {error}")
                break
            print(f"STT {provider.name:10s} {int((time.perf_counter() - t) * 1000):5d} ms  {heard[:70]!r}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="qayt-call", description="Qayt AI call outreach channel")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("dry-run", help="simulate one call from a request JSON as a text dialog")
    p.add_argument("request", help="request JSON file (e.g. samples/request_uz.json)")
    p.add_argument("--persona", help="interested | objection_then_yes | question_then_yes | not_interested | "
                                      "two_objections | callback | opt_out | silent | no_answer | "
                                      "interview (for purpose=interview requests)")
    p.add_argument("--reason", help="interview guest's reason: food_quality | wrong_or_missing_items | "
                                     "late_delivery | courier_behaviour | price | moved_or_away | "
                                     "switched_competitor | ordering_problem | health_diet | other")
    p.add_argument("--answer", help="interview guest: answers | no_answer | declined | opt_out")
    p.add_argument("--now", help="ISO time for the clock (default: the request's send_at)")
    p.add_argument("--interactive", "-i", action="store_true", help="you type the guest's replies")
    p.add_argument("--ignore-hours", action="store_true", help="interactive only: allow outside 09:00-18:00")
    p.add_argument("--persist", action="store_true", help="use the service database instead of a throwaway one")
    p.add_argument("--new-id", action="store_true", help="append a random suffix to request_id")
    p.set_defaults(func=cmd_dry_run)

    p = sub.add_parser("check", help="run check() on a request JSON")
    p.add_argument("request")
    p.add_argument("--now")
    p.set_defaults(func=cmd_check)

    for name, open_demo in (("serve", False), ("demo", True)):
        p = sub.add_parser(name, help="HTTP service on :8702" + (" and open the voice demo" if open_demo else ""))
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8702)
        p.add_argument("--ignore-hours", action="store_true",
                       help="voice demo only: allow rehearsals outside 09:00-18:00 (marked in the result)")
        p.set_defaults(func=lambda a, o=open_demo: _serve(a, o))

    p = sub.add_parser("bench", help="time configured TTS and STT providers on script lines")
    p.add_argument("--sample", default="uz", help="uz | ru | cyrl | nooffer")
    p.set_defaults(func=cmd_bench)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
