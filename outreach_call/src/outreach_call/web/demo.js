// Browser voice demo of the Refill AI call: the browser plays the guest's phone.
// Half duplex: the mic is ignored while the AI speaks (no barge-in), which keeps the stage demo robust.
// Latency: the server sends an end-of-speech wait per question (short after yes/no questions, longer after "why?").
// At the guest's first 250 ms pause the audio so far is sent as a "peek", so STT runs during the rest of the wait;
// if the guest stays quiet the turn ends with "final_peek" (no second upload, no second STT). A short clear answer
// ("ha", "yo'q", "да", "нет") may end the turn at once (server "fast_ok").
(() => {
  const $ = (id) => document.getElementById(id);
  const ui = {
    badges: $("badges"), who: $("who"), status: $("status"), timer: $("timer"), level: $("level"),
    hint: $("hint"), call: $("call"), hang: $("hang"), done: $("done"), typed: $("typed"), text: $("text"),
    send: $("send"), sample: $("sample"), language: $("language"), mode: $("mode"),
    ignoreHours: $("ignoreHours"), reuseGuest: $("reuseGuest"), offer: $("offer"),
    transcript: $("transcript"), result: $("result"), outcome: $("outcome"), resultBox: $("resultBox"),
    avatar: $("avatar"), insight: $("insight"),
  };

  const SILENCE_TIMEOUT_MS = 6000; // no speech after the AI stopped -> "silence" turn (re-ask once, then end)
  const DEFAULT_EOS_MS = 750; // quiet that ends the guest's utterance, unless the server sent one for this question
  const FIRST_PAUSE_MS = 250; // quiet after which the audio so far is sent for speculative STT
  const PEEK_MAX_MS = 8000; // longer utterances are only sent whole
  const MAX_UTTERANCE_MS = 12000;
  const PREROLL_MS = 300;

  let config = null;
  let ws = null;
  let ctx = null; // AudioContext (playback + capture)
  let mic = null; // MediaStream
  let worklet = null;
  let playQueue = Promise.resolve();
  let playUntil = 0;
  let pendingAudio = 0;
  let queuedClips = 0; // clips received but not finished playing
  let agentDone = false; // the AI said its last line
  let callLive = false;
  let listening = false;
  let callStarted = 0;
  let timerId = null;
  let silenceTimer = null;
  let recognizer = null;
  let thinkingEl = null;
  let lastAgentEl = null;
  let lastGuestEl = null;
  let utteranceEndAt = 0; // client clock: when the guest stopped speaking
  let eosMs = DEFAULT_EOS_MS; // end-of-speech wait for the current question
  let heardList = []; // mouth-to-ear per reply, this call
  let serverLatency = null;
  let latencyShown = false;

  // ------------------------------------------------------------------ setup

  async function init() {
    config = await (await fetch("/demo/config")).json();
    for (const [key, sample] of Object.entries(config.samples)) {
      const opt = document.createElement("option");
      const offer = sample.offer;
      opt.value = key;
      opt.textContent = sample.purpose === "interview"
        ? `Interview: why did you leave? (${config.restaurant_names[key] || "restaurant"})`
        : offer ? `${offer.dish} −${offer.discount_pct}% (${sample.language})` : `No discount (${sample.language})`;
      ui.sample.appendChild(opt);
    }
    ui.ignoreHours.checked = !!config.ignore_hours;
    badges();
    showOffer();
    ui.sample.addEventListener("change", showOffer);
    if (!("webkitSpeechRecognition" in window || "SpeechRecognition" in window)) {
      ui.mode.querySelector('option[value="browser"]').disabled = true;
    }
  }

  function badges() {
    const items = [
      ["STT", config.stt.length ? config.stt.join(" → ") : "none (type or use browser STT)", !config.stt.length],
      ["NLU", config.nlu, false],
      ["TTS", config.tts.length ? config.tts.join(" → ") : "none (text only)", !config.tts.length],
      ["mode", "dry run · no phone dialed", false],
    ];
    ui.badges.innerHTML = items
      .map(([k, v, warn]) => `<span class="badge${warn ? " warn" : ""}">${k}: <b>${escapeHtml(v)}</b></span>`)
      .join("");
  }

  function showOffer() {
    const sample = config.samples[ui.sample.value];
    ui.who.textContent = config.restaurant_names[ui.sample.value] || "Restaurant";
    const o = sample.offer;
    if (sample.purpose === "interview") {
      ui.offer.innerHTML = `<span><b>Interview call</b> · why did the guest stop ordering?</span>` +
        `<span>No offer, no discount</span><span>Campaign <b>${escapeHtml(sample.campaign_id || "–")}</b></span>` +
        `<span>Guest <b>${escapeHtml(sample.guest_ref)}</b> · consent to calls <b>yes</b></span>`;
      return;
    }
    ui.offer.innerHTML = o
      ? `<span>Dish <b>${escapeHtml(o.dish)}</b></span><span>Discount <b>${o.discount_pct}%</b></span>` +
        `<span>Promo code <b>${escapeHtml(o.promo_code)}</b></span>` +
        `<span>Window <b>${(o.valid_from || "").slice(11, 16)}–${(o.valid_to || "").slice(11, 16)}</b></span>` +
        `<span>Guest <b>${escapeHtml(sample.guest_ref)}</b> · consent to calls <b>yes</b></span>`
      : `<span><b>“We miss you” call</b> without a discount</span>`;
  }

  // ------------------------------------------------------------------ call lifecycle

  ui.call.addEventListener("click", startCall);
  ui.hang.addEventListener("click", () => endCall("hangup"));
  ui.done.addEventListener("click", () => vad.finish(true));
  ui.typed.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = ui.text.value.trim();
    if (!text || !callLive) return;
    ui.text.value = "";
    stopListening();
    // Typed while AI audio is still playing or queued: there is no "end of speech" to time from, so skip it.
    const aiTalking = queuedClips > 0 || (ctx && playUntil > ctx.currentTime);
    utteranceEndAt = aiTalking ? 0 : performance.now();
    sendJson({ type: "text", text, source: "typed" });
    showThinking();
  });

  async function startCall() {
    ui.transcript.innerHTML = "";
    ui.result.textContent = "—";
    ui.outcome.textContent = "";
    ui.outcome.className = "";
    ui.insight.hidden = true;
    ui.insight.innerHTML = "";
    agentDone = false;
    pendingAudio = 0;
    queuedClips = 0;
    heardList = [];
    serverLatency = null;
    latencyShown = false;
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    await ctx.resume();
    if (ui.mode.value === "server") {
      try {
        await setupMic();
      } catch (err) {
        system(`Microphone unavailable (${err.message}). Switched to keyboard.`);
        ui.mode.value = "typed";
      }
    }
    setCallUi(true);
    setStatus("Ringing…", "The AI assistant is calling the guest.");
    await ring();
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/demo/ws`);
    ws.onopen = () => {
      callStarted = performance.now();
      timerId = setInterval(tick, 500);
      sendJson({
        type: "start", sample: ui.sample.value, language: ui.language.value || null,
        ignore_hours: ui.ignoreHours.checked, reuse_guest: ui.reuseGuest.checked,
      });
      setStatus("Connected", "Listen to the AI assistant…");
    };
    ws.onmessage = (ev) => onMessage(JSON.parse(ev.data));
    ws.onclose = () => { if (callLive) finishUi("Call ended"); };
  }

  function endCall(reason) {
    if (ws && ws.readyState === WebSocket.OPEN) sendJson({ type: "hangup", reason });
    stopListening();
    finishUi("Call ended");
  }

  function setCallUi(live) {
    callLive = live;
    ui.call.disabled = live;
    ui.hang.disabled = !live;
    ui.text.disabled = !live;
    ui.send.disabled = !live;
    ui.sample.disabled = ui.language.disabled = ui.mode.disabled = live;
  }

  function finishUi(text) {
    setCallUi(false);
    ui.done.disabled = true;
    clearInterval(timerId);
    stopListening();
    setStatus(text, "Press “Call me” to call again.");
    hideThinking();
  }

  function tick() {
    const s = Math.floor((performance.now() - callStarted) / 1000);
    ui.timer.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  function setStatus(status, hint) {
    ui.status.textContent = status;
    if (hint !== undefined) ui.hint.textContent = hint;
  }

  // ------------------------------------------------------------------ server messages

  function onMessage(m) {
    switch (m.type) {
      case "check": {
        const c = m.check;
        if (m.result.status === "blocked") {
          system(`Blocked by the rules: <b>${m.result.reason}</b>` +
            (m.result.reason === "quiet_hours" ? " — calls are allowed 09:00–18:00 Tashkent. Tick “Rehearsal” to practise." : ""));
        } else {
          system(`Rules check passed: consent ✓, 09:00–18:00 ✓${m.ignore_hours && !c.allowed ? " (rehearsal override)" : ""}, ` +
            `frequency cap ✓, opt-out ✓`, true);
        }
        break;
      }
      case "agent":
        hideThinking();
        lastAgentEl = bubble("agent", m.text, [`<span class="chip state">${m.state}</span>`]);
        agentDone = m.done;
        eosMs = m.eos_ms || DEFAULT_EOS_MS;
        if (m.done && isInterview()) showInsightPending();
        setStatus("AI is speaking", "");
        ui.avatar.classList.add("speaking");
        stopListening();
        pendingAudio = 0;
        break;
      case "audio":
        pendingAudio++;
        enqueueAudio(m.b64, m.last);
        break;
      case "tts_error":
        system(`Voice unavailable, text only (${escapeHtml(m.message)})`);
        afterAgentSpoke();
        break;
      case "guest":
        if (lastGuestEl && lastGuestEl.dataset.pending) {
          lastGuestEl.querySelector(".text").textContent = m.text || "(silence)";
          delete lastGuestEl.dataset.pending;
        } else {
          lastGuestEl = bubble("guest", m.text || "(silence)", []);
        }
        lastGuestEl.dataset.turn = m.turn;
        lastGuestEl.querySelector(".meta").innerHTML =
          m.stt_provider ? `<span class="chip">${escapeHtml(m.stt_provider)}${m.stt_ms ? ` · ${m.stt_ms} ms` : ""}</span>` : "";
        showThinking();
        break;
      case "stt_error":
        hideThinking();
        system(`Speech recognition failed (${escapeHtml(m.message)}). Type the reply or switch to browser STT.`);
        if (lastGuestEl && lastGuestEl.dataset.pending) lastGuestEl.remove();
        startListening();
        break;
      case "timing":
        addTiming(m);
        break;
      case "fast_ok":
        vad.fast(m.id);
        break;
      case "latency":
        serverLatency = m;
        break;
      case "result":
        showResult(m.result);
        if (m.result.status === "blocked") finishUi("Not called");
        break;
    }
  }

  function addTiming(t) {
    if (lastGuestEl && t.intent) {
      const meta = lastGuestEl.querySelector(".meta");
      const what = [t.intent, t.objection, t.question].filter(Boolean).join(" / ");
      meta.innerHTML += `<span class="chip intent">${escapeHtml(what)}</span>` +
        `<span class="chip">${escapeHtml(t.nlu_source || "")} · ${t.nlu_ms} ms</span>` +
        (t.speculative ? `<span class="chip fast">STT during the pause${t.fast_path ? " · fast path" : ""}` +
          ` · waited ${t.stt_wait_ms} ms</span>` : "") +
        (t.phone_audio ? `<span class="chip">8 kHz phone audio</span>` : "");
    }
    if (lastAgentEl) {
      const meta = lastAgentEl.querySelector(".meta");
      const turn = t.turn_ms;
      const cls = turn == null ? "" : turn < 1200 ? "fast" : turn > 2500 ? "slow" : "";
      meta.innerHTML += `<span class="chip">TTS ${escapeHtml(t.tts_provider || "–")} · first ${t.tts_first_ms ?? "–"} ms` +
        `${t.tts_cached && t.tts_cached !== "0/1" ? ` · cached ${t.tts_cached}` : ""}</span>` +
        (t.stt_provider && t.stt_provider !== "silence" ? `<span class="chip ${cls}">server turn ${turn ?? "–"} ms</span>` : "");
      lastAgentEl.dataset.serverTurn = turn;
    }
  }

  function pct(values, q) {
    if (!values.length) return null;
    const s = [...values].sort((a, b) => a - b);
    return s[Math.max(0, Math.min(s.length - 1, Math.ceil((q / 100) * s.length) - 1))];
  }

  function showLatencySummary() {
    if (!heardList.length || latencyShown) return;
    latencyShown = true;
    const mode = ui.mode.value === "typed" ? "typed reply" : "end of your speech";
    const srv = serverLatency && serverLatency.server_turn_ms && serverLatency.server_turn_ms.p50 != null
      ? ` · server part p50 ${serverLatency.server_turn_ms.p50} ms` : "";
    system(`Reply latency (${mode} → AI voice): <b>p50 ${pct(heardList, 50)} ms</b> · p95 ${pct(heardList, 95)} ms ` +
      `over ${heardList.length} replies${srv}`, pct(heardList, 50) <= 1000);
  }

  function isInterview() {
    return (config.samples[ui.sample.value] || {}).purpose === "interview";
  }

  const REASON_LABELS = {
    food_quality: "Food quality", wrong_or_missing_items: "Wrong or missing items", late_delivery: "Late delivery",
    courier_behaviour: "Courier behaviour", price: "Price", moved_or_away: "Moved or away",
    switched_competitor: "Switched to a competitor", ordering_problem: "Ordering problem",
    health_diet: "Health or diet", other: "Other",
  };

  function showInsightPending() {
    ui.insight.hidden = false;
    ui.insight.innerHTML = `<div class="insight-head">Insight for the manager</div>` +
      `<div class="insight-wait">Analysing the guest's answers…</div>`;
  }

  function showInsight(result) {
    if (result.purpose !== "interview" || result.status === "blocked") { ui.insight.hidden = true; return; }
    ui.insight.hidden = false;
    const i = result.insight;
    if (!i) {
      ui.insight.innerHTML = `<div class="insight-head">Insight for the manager</div>` +
        `<div class="insight-wait">No reason heard (outcome: ${escapeHtml(result.outcome || "none")}), so no insight.</div>`;
      return;
    }
    const d = i.details || {};
    const facts = [["Dish", d.dish], ["Branch", d.branch], ["When", d.approx_date], ["Note", d.note]]
      .filter(([, v]) => v)
      .map(([k, v]) => `<span>${k} <b>${escapeHtml(v)}</b></span>`).join("");
    const callback = i.wants_callback === true ? "yes" : i.wants_callback === false ? "no" : "not asked";
    const source = i.source === "claude" ? `Claude (${escapeHtml(i.model || "")})` : "keywords (offline)";
    ui.insight.innerHTML =
      `<div class="insight-head">Insight for the manager <span class="reason ${escapeHtml(i.reason)}">` +
      `${escapeHtml(REASON_LABELS[i.reason] || i.reason)}</span></div>` +
      `<div class="insight-summary">${escapeHtml(i.summary)}</div>` +
      (i.quote ? `<blockquote>“${escapeHtml(i.quote)}”</blockquote>` : "") +
      `<div class="insight-facts">${facts}` +
      `<span>Manager may call back <b class="cb-${callback.replace(" ", "-")}">${callback}</b></span>` +
      `<span>Sentiment <b>${escapeHtml(i.sentiment)}</b></span>` +
      `<span>Source <b>${source}</b> · confidence ${Math.round((i.confidence || 0) * 100)}%</span></div>`;
    ui.insight.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function showResult(result) {
    showInsight(result);
    ui.result.textContent = JSON.stringify(result, null, 2);
    const outcome = result.outcome || result.reason || result.status;
    ui.outcome.textContent = outcome;
    ui.outcome.className = `outcome ${result.outcome || ""}`;
    ui.resultBox.open = true;
    if (result.status !== "blocked") system(`Call ${result.status}: outcome <b>${result.outcome ?? "none"}</b>, ` +
      `cost ${result.cost_uzs} UZS (simulated)${result.outcome === "opt_out" ? " · opt-out saved, this guest will not be called again" : ""}`,
      result.outcome === "interested" || result.outcome === "interviewed");
  }

  // ------------------------------------------------------------------ playback

  function enqueueAudio(b64, last) {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const decoding = ctx.decodeAudioData(bytes.buffer);
    queuedClips += 1;
    // Bind the measurement to this turn now: the queue may run later, after the previous clip finished playing.
    const measureEl = utteranceEndAt && lastAgentEl && !lastAgentEl.dataset.heard ? lastAgentEl : null;
    const endAt = utteranceEndAt;
    const guestTurn = Number((lastGuestEl && lastGuestEl.dataset.turn) || 0);
    if (measureEl) { measureEl.dataset.heard = "pending"; utteranceEndAt = 0; }
    playQueue = playQueue.then(async () => {
      let buffer;
      try { buffer = await decoding; } catch { queuedClips -= 1; if (last) afterAgentSpoke(); return; }
      const src = ctx.createBufferSource();
      src.onended = () => { queuedClips = Math.max(0, queuedClips - 1); };
      src.buffer = buffer;
      src.connect(ctx.destination);
      const at = Math.max(ctx.currentTime + 0.02, playUntil);
      if (measureEl) {
        // mouth-to-ear as the guest feels it: end of their speech -> first AI audio
        const heardMs = Math.max(0, Math.round(performance.now() - endAt + (at - ctx.currentTime) * 1000));
        measureEl.dataset.heard = heardMs;
        heardList.push(heardMs);
        sendJson({ type: "heard", turn: guestTurn, ms: heardMs });
        const cls = heardMs < 1000 ? "fast" : heardMs > 2000 ? "slow" : "";
        measureEl.querySelector(".meta").innerHTML += `<span class="chip ${cls}">heard after ${heardMs} ms</span>`;
      }
      src.start(at);
      playUntil = at + buffer.duration;
      if (last) {
        await new Promise((r) => setTimeout(r, (playUntil - ctx.currentTime) * 1000 + 150));
        afterAgentSpoke();
      }
    });
  }

  function afterAgentSpoke() {
    ui.avatar.classList.remove("speaking");
    if (agentDone) {
      showLatencySummary();
      setTimeout(() => finishUi("Call ended"), 300);
      return;
    }
    startListening();
  }

  // ------------------------------------------------------------------ listening

  function startListening() {
    if (!callLive || agentDone) return;
    listening = true;
    clearTimeout(silenceTimer);
    const mode = ui.mode.value;
    if (mode === "typed") {
      setStatus("Your turn", "Type the guest's reply below.");
      ui.text.focus();
      return;
    }
    setStatus("Listening…", "Speak as the guest. Pause when you are done.");
    ui.done.disabled = mode !== "server";
    if (mode === "server") vad.reset();
    if (mode === "browser") startRecognizer();
    silenceTimer = setTimeout(() => {
      if (listening && !vad.speaking) {
        stopListening();
        sendJson({ type: "silence" });
        lastGuestEl = bubble("guest", "(silence)", []);
        lastGuestEl.dataset.pending = "1";
        showThinking();
      }
    }, SILENCE_TIMEOUT_MS);
  }

  function stopListening() {
    listening = false;
    clearTimeout(silenceTimer);
    ui.done.disabled = true;
    if (recognizer) { try { recognizer.abort(); } catch {} recognizer = null; }
    ui.level.style.width = "0";
  }

  async function setupMic() {
    if (mic) return;
    mic = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    await ctx.audioWorklet.addModule("/demo/static/worklet.js");
    const source = ctx.createMediaStreamSource(mic);
    worklet = new AudioWorkletNode(ctx, "capture");
    worklet.port.onmessage = (e) => vad.push(e.data);
    source.connect(worklet);
  }

  // Energy VAD with an adaptive noise floor.
  const vad = {
    frames: [], preroll: [], speaking: false, started: 0, quietSince: 0, noise: 0.004, loud: 0,
    peekId: 0, peekClean: false, // peekClean: a peek was sent and the guest has said nothing since
    reset() {
      this.frames = []; this.preroll = []; this.speaking = false; this.loud = 0; this.quietSince = 0;
      this.peekClean = false;
    },
    push(frame) {
      let sum = 0;
      for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
      const rms = Math.sqrt(sum / frame.length);
      ui.level.style.width = listening ? `${Math.min(100, rms * 900)}%` : "0";
      if (!listening || ui.mode.value !== "server") return;
      const now = performance.now();
      const threshold = Math.max(0.012, this.noise * 3.2);
      if (!this.speaking) {
        this.noise = 0.97 * this.noise + 0.03 * Math.min(rms, 0.05);
        this.preroll.push(frame);
        if (this.preroll.length > PREROLL_MS / 20) this.preroll.shift();
        this.loud = rms > threshold ? this.loud + 1 : 0;
        if (this.loud >= 3) {
          this.speaking = true;
          this.started = now;
          this.quietSince = 0;
          this.frames = this.preroll.slice();
          clearTimeout(silenceTimer);
          setStatus("Hearing you…");
        }
        return;
      }
      this.frames.push(frame);
      if (rms > threshold * 0.8) { this.quietSince = 0; this.peekClean = false; } // speech (again): old peek is stale
      else if (!this.quietSince) this.quietSince = now;
      if (this.quietSince && !this.peekClean && now - this.quietSince >= FIRST_PAUSE_MS
          && now - this.started <= PEEK_MAX_MS) {
        this.peekId += 1;
        this.peekClean = true;
        sendJson({ type: "peek", id: this.peekId, b64: toBase64(toPcm16(this.frames, ctx.sampleRate, 16000)) });
      }
      if ((this.quietSince && now - this.quietSince > eosMs) || now - this.started > MAX_UTTERANCE_MS) {
        this.finish(false);
      }
    },
    fast(id) { // the server heard a short clear answer in peek `id`: end the turn now if nothing new was said
      if (listening && this.speaking && this.peekClean && id === this.peekId) this.finish(false, true);
    },
    finish(manual, fast = false) {
      if (!listening) return;
      if (!this.speaking && !manual) return;
      const frames = this.frames;
      const usePeek = this.peekClean && !manual;
      const quietAt = this.quietSince || performance.now();
      this.reset();
      stopListening();
      if (!frames.length) { startListening(); return; }
      utteranceEndAt = manual ? performance.now() : quietAt;
      if (usePeek) sendJson({ type: "final_peek", id: this.peekId, fast });
      else ws.send(toPcm16(frames, ctx.sampleRate, 16000));
      lastGuestEl = bubble("guest", "…", []);
      lastGuestEl.dataset.pending = "1";
      setStatus("Thinking…", "Recognising speech and choosing the next line.");
    },
  };

  function toPcm16(frames, srcRate, dstRate) {
    const total = frames.reduce((n, f) => n + f.length, 0);
    const input = new Float32Array(total);
    let o = 0;
    for (const f of frames) { input.set(f, o); o += f.length; }
    const ratio = srcRate / dstRate;
    const out = new Int16Array(Math.floor(total / ratio));
    for (let i = 0; i < out.length; i++) {
      // average the source samples that fall into this output sample (simple low-pass + decimation)
      const start = Math.floor(i * ratio), end = Math.min(total, Math.floor((i + 1) * ratio));
      let s = 0;
      for (let j = start; j < end; j++) s += input[j];
      const v = Math.max(-1, Math.min(1, s / Math.max(1, end - start)));
      out[i] = v < 0 ? v * 32768 : v * 32767;
    }
    return out.buffer;
  }

  function toBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  function startRecognizer() {
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    const lang = (ui.language.value || config.samples[ui.sample.value].language) === "ru" ? "ru-RU" : "uz-UZ";
    recognizer = new Rec();
    recognizer.lang = lang;
    recognizer.interimResults = false;
    recognizer.maxAlternatives = 1;
    recognizer.onresult = (e) => {
      const text = e.results[0][0].transcript;
      stopListening();
      utteranceEndAt = performance.now();
      sendJson({ type: "text", text, source: `browser STT (${lang})` });
      showThinking();
    };
    recognizer.onerror = (e) => { if (e.error !== "aborted" && e.error !== "no-speech") system(`Browser STT: ${e.error}`); };
    recognizer.onend = () => { if (listening && ui.mode.value === "browser") { try { recognizer.start(); } catch {} } };
    recognizer.start();
  }

  // ------------------------------------------------------------------ helpers

  function sendJson(obj) { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj)); }

  function bubble(kind, text, chips) {
    const el = document.createElement("div");
    el.className = `msg ${kind}`;
    el.innerHTML = `<div class="text"></div><div class="meta">${chips.join("")}</div>`;
    el.querySelector(".text").textContent = text;
    ui.transcript.appendChild(el);
    el.scrollIntoView({ block: "end", behavior: "smooth" });
    return el;
  }

  function system(html, ok = false) {
    const el = document.createElement("div");
    el.className = `msg system${ok ? " ok" : ""}`;
    el.innerHTML = html;
    ui.transcript.appendChild(el);
    el.scrollIntoView({ block: "end", behavior: "smooth" });
  }

  function showThinking() {
    hideThinking();
    thinkingEl = document.createElement("div");
    thinkingEl.className = "thinking";
    thinkingEl.textContent = "AI is thinking…";
    ui.transcript.appendChild(thinkingEl);
  }

  function hideThinking() { if (thinkingEl) { thinkingEl.remove(); thinkingEl = null; } }

  async function ring() {
    for (let i = 0; i < 2; i++) {
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.frequency.value = 425;
      gain.gain.value = 0.08;
      osc.connect(gain).connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.45);
      await new Promise((r) => setTimeout(r, 750));
    }
  }

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  init();
})();
