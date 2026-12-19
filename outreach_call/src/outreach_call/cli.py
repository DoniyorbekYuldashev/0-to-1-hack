"""refill-call: dry-run text calls, the HTTP service, the browser voice demo, a provider benchmark and a
reply-latency report."""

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
        print("\ninsight (what Refill's manager report gets):")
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
    print(f"Refill call channel on {url}  (demo: {url}/demo, API docs: {url}/docs)")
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


def cmd_latency(args: argparse.Namespace) -> int:
    """Print p50/p95 reply latency from the demo log, or measure typed calls end to end (--run N)."""
    from .latency import print_summary, read_log, run_typed_calls, summarize

    settings = Settings.from_env()
    if args.run:
        timings = run_typed_calls(settings, calls=args.run, sample=args.sample, language=args.language,
                                  tts_mode=args.tts, use_llm=not args.no_llm)
        for t in timings:
            print(f"  call {t['call']} turn {t['turn']:2d} {t.get('state', ''):16s} turn {t.get('turn_ms')} ms  "
                  f"nlu {t.get('nlu_ms')} ms ({t.get('nlu_source')})  tts first {t.get('tts_first_ms')} ms "
                  f"[{t.get('tts_provider')} cached {t.get('tts_cached')}]")
        print_summary(summarize(timings), f"\nTyped calls: {args.run} x {args.sample} (tts={args.tts}, "
                                          f"llm={'off' if args.no_llm else settings.llm_mode})")
        return 0
    path = Path(args.log) if args.log else Path(settings.db_path).parent / "latency.jsonl"
    rows = read_log(path)
    if not rows:
        print(f"no latency log at {path} yet: run the voice demo (refill-call demo) or `refill-call latency --run 3`")
        return 1
    print_summary(summarize(rows[-args.last:] if args.last else rows), f"{path} ({len(rows)} rows)")
    return 0


def cmd_simsuite(args: argparse.Namespace) -> int:
    """Simulated guests with hidden truth cards through the interview script; exit 1 if a quality gate fails."""
    from .simsuite import print_report, run_suite

    summary, results = run_suite(limit=args.limit or None, claude=args.claude, model=args.model)
    who = f"Claude guests ({args.model})" if args.claude else "offline guests"
    print_report(summary, results, f"Interview simulation: {summary['calls']} calls, {who}")
    if summary["failed_gates"]:
        print(f"FAILED gates: {', '.join(summary['failed_gates'])}")
        return 1
    print("all gates passed")
    return 0


def cmd_werbench(args: argparse.Namespace) -> int:
    """Guest speech -> phone line + noise -> STT: word error rate and whether the reason survives."""
    from .voice.stt import make_stt
    from .voice.tts import make_tts
    from .werbench import clips_from_dir, clips_from_tts, guest_lines, print_bench, run_bench

    settings = Settings.from_env()
    stt = make_stt(settings)
    if not stt.providers:
        print("no STT provider configured: set UZ_STT_URL (own Whisper) or ELEVENLABS_API_KEY / AZURE_SPEECH_KEY "
              "in .env")
        return 1
    langs = ("uz", "ru") if args.lang == "both" else (args.lang,)
    if args.wav_dir:
        clips = [c for c in clips_from_dir(Path(args.wav_dir)) if c.lang in langs]
    else:
        tts = make_tts(settings, cache_dir=str(Path(settings.db_path).parent / "tts_cache"))
        if not tts.providers:
            print("no TTS provider for synthetic clips: give --wav-dir with your own recordings, or configure TTS")
            return 1
        clips = clips_from_tts(tts, guest_lines(langs, per_reason=args.per_reason))
    if args.limit:
        clips = clips[: args.limit]
    if not clips:
        print("no clips (wav files need a matching .txt transcript; names start with uz_ or ru_)")
        return 1
    print(f"STT: {stt.names}")
    print_bench(run_bench(stt, clips, snr_db=None if args.snr < 0 else args.snr, phone=not args.no_phone))
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="refill-call", description="Refill AI call outreach channel")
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

    p = sub.add_parser("latency", help="reply latency p50/p95 from the demo log, or measure typed calls")
    p.add_argument("--run", type=int, default=0, metavar="N", help="play N typed calls and time every reply")
    p.add_argument("--sample", default="interview", help="interview | uz | ru | cyrl | nooffer (with --run)")
    p.add_argument("--language", help="uz_latn | uz_cyrl | ru (with --run; default: the sample's)")
    p.add_argument("--tts", default="configured", choices=("configured", "silent"),
                   help="configured = CALL_TTS_PROVIDERS with the disk cache; silent = no voice provider")
    p.add_argument("--no-llm", action="store_true", help="keywords only in the call (no Claude requests)")
    p.add_argument("--log", help="latency log path (default: data/latency.jsonl)")
    p.add_argument("--last", type=int, default=0, help="only the last N log rows")
    p.set_defaults(func=cmd_latency)

    p = sub.add_parser("simsuite", help="simulated guests with hidden truth cards: accuracy and safety gates")
    p.add_argument("--limit", type=int, default=0, help="only the first N cases (default: all)")
    p.add_argument("--claude", action="store_true",
                   help="a Claude model plays each guest (needs `ant auth login` or ANTHROPIC_API_KEY; costs a little)")
    p.add_argument("--model", default="claude-haiku-5-5", help="guest model with --claude")
    p.set_defaults(func=cmd_simsuite)

    p = sub.add_parser("werbench", help="guest speech through a phone line + noise into STT: WER, reason kept")
    p.add_argument("--wav-dir", help="your recordings: name.wav + name.txt, names starting uz_ or ru_")
    p.add_argument("--lang", default="both", choices=("uz", "ru", "both"))
    p.add_argument("--snr", type=float, default=15.0, help="noise level in dB below speech (negative: no noise)")
    p.add_argument("--no-phone", action="store_true", help="skip the 8 kHz phone-line simulation")
    p.add_argument("--per-reason", type=int, default=1, help="synthetic clips per reason and language")
    p.add_argument("--limit", type=int, default=0)
    p.set_defaults(func=cmd_werbench)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
