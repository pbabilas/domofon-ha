// Knefel w Home Assistant: dzwonek i rozmowa na każdym otwartym ekranie HA oraz karta w menu.
// Ten sam plik ładuje się wszędzie, więc na ekranie działa tylko jedno połączenie.
(() => {
  if (window.knefelHA) return;
  window.knefelHA = true;

  const WATCH_MS = 180000;
  const SURE_MS = 400; // szybkie podwójne stuknięcie to nie potwierdzenie
  const FRESH_MS = 3000; // od stuknięcia do wysłania prośby o otwarcie
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';');
  // Bez prototypu: nazwa od serwera nie trafi w wbudowane pola obiektu.
  const ICONS = {
    __proto__: null,
    bell: '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.500 2h-15zM10 21h4"/>',
    phone: '<path d="M6 3.500l3 .5 1.200 4L8 10a12 12 0 0 0 6 6l2-2.200 4 1.200.5 3c-.3 1.700-1.500 2.500-3 2.500C10.500 20 4 13.500 3.500 6.500c0-1.500.8-2.700 2.500-3z"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>',
    micoff: '<path d="M9 6a3 3 0 0 1 6 0v5M9 10v1a3 3 0 0 0 4.500 2.600M5.500 11.500a6.500 6.500 0 0 0 11 4.700M12 18v3M4 4l16 16"/>',
    furtka: '<path d="M5 21V4h11v17M3 21h18M13 12.500v1M16 21l4-1V7l-4-2"/>',
    brama: '<path d="M3 21V7M21 21V7M3 10h18M3 18h18M7 10v8M11 10v8M15 10v8M18 10v8"/>',
    cam: '<rect x="3" y="7" width="12" height="10" rx="2"/><path d="M15 11l6-3v8l-6-3"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    clock: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7.500V12l3 2"/>',
    quiet: '<path d="M6 16V11a6 6 0 0 1 9-5.200M18 11v5l1.500 2H5.500M10 21h4M4 4l16 16"/>',
    ok: '<path d="M5 12.500l4.500 4.500L19 7.500"/>',
    spin: '<path d="M12 3a9 9 0 1 0 9 9"/>',
    off: '<path d="M5 9a10 10 0 0 1 14 0M8 12.500a5.500 5.500 0 0 1 8 0M4 4l16 16"/><circle cx="12" cy="17" r="1"/>',
  };
  const icon = (n) => '<svg viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[n] || ICONS.furtka) + '</svg>';
  const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('');

  const S = {
    conn: null, client: uid(), online: false, assigned: null, me: null,
    rings: new Map(), alarms: new Map(), call: null, muted: false, pc: null, mic: null, audio: null,
    cam: null, watching: false, open: false, ringer: '', armed: '', waiting: new Map(), toast: '', busy: false, hidden: new Set(),
    done: new Map(), full: true, accepted: '', armedAt: 0, offAt: 0, haDown: false,
  };
  const BACKGROUND = 'radial-gradient(900px 500px at 10% -10%, #22262e 0%, rgba(34, 38, 46, 0) 60%), #121317';
  const views = new Set();
  // Serwer sprawdza, czy ekran na ścianie naprawdę pokazał dzwonek.
  let reported = '';
  function reportShown() {
    const ring = current();
    if (!ring || document.hidden || !views.size) return;
    if (reported === ring.call_id) return;
    reported = ring.call_id;
    // Na ekranie na ścianie melodię gra aplikacja HA. Wtedy karta milczy, żeby nie dzwoniły dwa dźwięki.
    const play = () => { S.ringer = ring.call_id; draw(); };
    S.conn.sendMessagePromise({ type: 'knefel/shown' }).then((r) => { if (!r?.app_rings) play(); }, play);
  }

  const draw = () => { tone(); syncOverlay(); syncCamera(); views.forEach((v) => v.draw()); reportShown(); };

  let toastTimer;
  function toast(text) {
    S.toast = text[0].toUpperCase() + text.slice(1);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { S.toast = ''; draw(); }, 6000);
    draw();
  }

  async function send(message, data) {
    try {
      return (await S.conn.sendMessagePromise({ type: 'knefel/send', client: S.client, message, data })).ref;
    } catch (e) {
      toast(e.message || 'Brak połączenia z domofonem');
      return '';
    }
  }

  // --- wiadomości z domofonu ---

  // Wynik zostaje przez chwilę na kaflu, przy którym ktoś stuknął.
  function finish(output, ok, text) {
    const entry = { ok, text };
    S.done.set(output, entry);
    setTimeout(() => { if (S.done.get(output) === entry) { S.done.delete(output); draw(); } }, ok ? 5000 : 9000);
  }
  const opened = (name) => (/a$/.test(name) ? 'otwarta' : 'otwarte');

  const ON = {
    __proto__: null,
    status(d) {
      if (S.online && !d.online) S.offAt = Date.now();
      if (d.online) S.offAt = 0;
      S.online = d.online;
      S.assigned = d.assigned;
      if (!d.online) { S.rings.clear(); S.waiting.clear(); }
    },
    welcome(d) {
      S.me = d;
      S.alarms = new Map(d.alarms.map((a) => [a.kind, a]));
    },
    ring(d) {
      if (d.state === 'ringing') { S.rings.set(d.call_id, { ...d, at: Date.now() - (d.elapsed_ms || 0) }); return; }
      S.rings.delete(d.call_id);
      S.hidden.delete(d.call_id);
      if (d.state === 'answered' && S.accepted === d.call_id) S.call = { id: d.call_id, label: d.label, since: 0 };
      else if (d.reason) toast(d.reason);
    },
    alarm(d) {
      if (d.active) { S.alarms.set(d.kind, d); toast(d.text); } else S.alarms.delete(d.kind);
    },
    'webrtc.offer'(d) {
      // Mikrofon włącza tylko rozmowa, którą ktoś odebrał na tym ekranie.
      if (S.accepted !== d.call_id) return;
      if (!S.call || S.call.id !== d.call_id) S.call = { id: d.call_id, label: '', since: 0 };
      answer(d).catch((e) => {
        console.error('knefel', e);
        send('call.state', { call_id: d.call_id, state: 'failed', reason: 'offer' });
        toast('Nie udało się włączyć dźwięku');
      });
    },
    'webrtc.ice'(d) {
      S.pc?.addIceCandidate({ candidate: d.candidate, sdpMid: d.sdp_mid, sdpMLineIndex: d.sdp_mline_index }).catch(() => {});
    },
    'call.state'(d) {
      if (S.call?.id === d.call_id && d.state === 'connected') S.call.since = Date.now();
    },
    'call.end'(d) {
      S.rings.delete(d.call_id);
      if (S.call?.id !== d.call_id) return;
      endCall();
      toast({ __proto__: null, hangup: 'Rozmowa zakończona', timeout: 'Minął limit czasu', replaced: 'Rozmowa przejęta przez inny ekran' }[d.reason]
        || 'Rozmowa przerwana. Dźwięk działa tylko w domowej sieci.');
    },
    async 'door.ticket'(d) {
      const p = S.waiting.get(d.ref);
      if (!p) return;
      S.waiting.delete(d.ref);
      if (performance.now() - p.at > FRESH_MS) return toast('Połączenie było za wolne, nic nie otwarto. Spróbuj jeszcze raz.');
      const ref = await send('door.open', { output: p.output, ticket: d.ticket, confirmed: p.confirmed });
      if (ref) wait(ref, p);
    },
    'door.result'(d) {
      if (!S.waiting.delete(d.ref)) return;
      const name = S.me.outputs.find((o) => o.id === d.output)?.name || '';
      if (d.result === 'opened') finish(d.output, true, d.simulated ? 'udawane otwarcie' : opened(name));
      else finish(d.output, false, (d.result === 'busy' || d.result === 'unknown' ? '' : 'nie otwarto: ') + d.reason);
    },
    error(d) {
      if (S.cam?.ref && S.cam.ref === d.ref) return cameraFailed(S.cam);
      S.waiting.delete(d.ref);
      if (d.code === 'call_gone') S.rings.clear();
      toast(d.message || 'Błąd');
    },
  };

  ON['camera.answer'] = (d) => {
    const cam = S.cam;
    if (cam && (!cam.ref || cam.ref === d.ref)) cam.pc.setRemoteDescription({ type: 'answer', sdp: d.sdp }).catch(() => cameraFailed(cam));
  };

  function receive(event) {
    ON[event.type]?.(event.data);
    draw();
  }

  // --- dźwięk ---

  async function answer(offer) {
    closeAudio();
    const pc = (S.pc = new RTCPeerConnection({ iceServers: [] }));
    S.audio = S.audio || Object.assign(document.createElement('audio'), { autoplay: true });
    pc.ontrack = (e) => {
      S.audio.srcObject = e.streams[0] || new MediaStream([e.track]);
      S.audio.play().catch(() => {});
    };
    pc.onconnectionstatechange = () => {
      if (pc === S.pc && pc.connectionState === 'failed') send('call.state', { call_id: offer.call_id, state: 'failed', reason: 'connect' });
    };
    await pc.setRemoteDescription({ type: 'offer', sdp: offer.sdp });
    let stream = null;
    if (!navigator.mediaDevices) toast('Mikrofon działa tylko, gdy HA jest otwarty przez https. Słyszysz gościa, ale on Ciebie nie.');
    else {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      } catch {
        if (pc === S.pc) toast('Aplikacja HA nie ma dostępu do mikrofonu. Słyszysz gościa, ale on Ciebie nie.');
      }
    }
    // Zgoda na mikrofon może przyjść po końcu tej rozmowy.
    if (pc !== S.pc) return stream?.getTracks().forEach((t) => t.stop());
    S.mic = stream;
    stream?.getAudioTracks().forEach((t) => { t.enabled = !S.muted; pc.addTrack(t, stream); });
    await pc.setLocalDescription(await pc.createAnswer());
    await gathered(pc);
    if (pc === S.pc) send('webrtc.answer', { call_id: offer.call_id, sdp: pc.localDescription.sdp });
  }

  const gathered = (pc) => new Promise((done) => {
    if (pc.iceGatheringState === 'complete') return done();
    const timer = setTimeout(done, 1500);
    pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === 'complete') { clearTimeout(timer); done(); } };
  });

  function closeAudio() {
    S.pc?.close();
    S.mic?.getTracks().forEach((t) => t.stop());
    S.pc = S.mic = null;
    if (S.audio) S.audio.srcObject = null;
  }

  function endCall() { closeAudio(); S.call = null; S.muted = false; }

  // --- obraz ---

  // Obraz jest potrzebny, gdy ktoś dzwoni, trwa rozmowa albo ktoś go włączył, i tylko na widocznym ekranie.
  function syncCamera() {
    const ring = current();
    const wanted = S.online && S.me?.camera && views.size && !document.hidden && (S.call || ring || S.watching);
    if (wanted && !S.cam) startCamera();
    else if (!wanted && S.cam) stopCamera();
  }

  async function startCamera() {
    const pc = new RTCPeerConnection({ iceServers: [] });
    const cam = (S.cam = { pc, ref: '', stream: null, live: false, failed: false, timer: 0 });
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.ontrack = (e) => { cam.stream = e.streams[0] || new MediaStream([e.track]); draw(); };
    pc.onconnectionstatechange = () => { if (pc.connectionState === 'failed') { cameraFailed(cam); draw(); } };
    cam.timer = setTimeout(() => { if (!cam.live) { cameraFailed(cam); draw(); } }, 12000);
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    if (cam !== S.cam) return;
    try {
      const { ref } = await S.conn.sendMessagePromise({ type: 'knefel/send', client: S.client, message: 'camera.offer', data: { sdp: pc.localDescription.sdp } });
      cam.ref = ref;
    } catch {
      cameraFailed(cam);
      draw();
    }
  }

  function closeCamera(cam) {
    clearTimeout(cam.timer);
    cam.pc.onconnectionstatechange = null;
    cam.pc.close();
    cam.stream = null;
    cam.live = false;
  }

  function stopCamera() { closeCamera(S.cam); S.cam = null; }

  // Kamera może wrócić w trakcie rozmowy, więc próba powtarza się sama.
  function cameraFailed(cam) {
    if (cam !== S.cam || cam.failed) return;
    closeCamera(cam);
    cam.failed = true;
    cam.timer = setTimeout(() => { if (cam === S.cam) { S.cam = null; draw(); } }, 10000);
  }

  document.addEventListener('visibilitychange', () => { if (S.conn) draw(); });

  // Dzwonek z generatora. Bez dotknięcia ekranu gra tylko tam, gdzie aplikacja HA ma włączone „Autoplay videos”.
  let ctx, ringing;
  function wakeSound() {
    if (!ctx) { ctx = new AudioContext(); ctx.onstatechange = () => { if (S.conn) draw(); }; }
    if (ctx.state !== 'running') ctx.resume().catch(() => {});
  }
  addEventListener('pointerdown', wakeSound, { passive: true });
  function tone() {
    const ring = current();
    if (ring && ctx?.state !== 'running') wakeSound(); // zgoda na dźwięk może przyjść chwilę po wczytaniu strony
    const on = ring && S.ringer === ring.call_id && !S.call && !S.hidden.has(ring.call_id) && ctx?.state === 'running';
    if (!on) { clearInterval(ringing); ringing = 0; return; }
    if (ringing) return;
    const play = () => [[0, 880], [0.35, 660]].forEach(([at, hz]) => {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime + at;
      o.type = 'triangle';
      o.frequency.value = hz;
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(ring.quiet ? 0.06 : 0.45, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.9);
      o.connect(g).connect(ctx.destination);
      o.start(t);
      o.stop(t + 1);
    });
    play();
    ringing = setInterval(play, 2000);
  }

  // --- przyciski ---

  const current = () => [...S.rings.values()][0];

  function wait(ref, p) {
    S.waiting.set(ref, p);
    setTimeout(() => { if (S.waiting.delete(ref)) { finish(p.output, false, 'brak odpowiedzi, sprawdź na miejscu'); draw(); } }, 12000);
    draw();
  }

  let watchTimer;
  const DO = {
    close() { history.replaceState(null, '', location.pathname + location.search); followHash(); },
    watch(on = !S.watching) {
      S.watching = on === true;
      clearTimeout(watchTimer);
      // Zapomniany podgląd nie działa bez końca.
      if (S.watching) watchTimer = setTimeout(() => { S.watching = false; S.open ? DO.close() : draw(); }, WATCH_MS);
      draw();
    },
    async accept(id) {
      if (S.busy) return;
      S.busy = true;
      S.accepted = id;
      draw();
      await send('call.accept', { call_id: id });
      S.busy = false;
      draw();
    },
    // Melodia cichnie, ale dzwonek trwa, więc można dalej patrzeć i odebrać.
    silence(id) { S.hidden.add(id); S.conn.sendMessagePromise({ type: 'knefel/silence' }).catch(() => {}); draw(); },
    full() { S.full = !S.full; draw(); },
    reject(id) { S.rings.delete(id); draw(); send('call.reject', { call_id: id }); },
    async hangup() {
      const id = S.call.id;
      S.accepted = '';
      S.mic?.getAudioTracks().forEach((t) => { t.enabled = false; });
      // Najpierw wiadomość, potem zamknięcie dźwięku. Odwrotnie domofon widzi zerwane połączenie.
      await send('call.hangup', { call_id: id });
      if (S.call?.id === id) endCall();
      draw();
    },
    mute() { S.muted = !S.muted; S.mic?.getAudioTracks().forEach((t) => { t.enabled = !S.muted; }); draw(); },
    async open(output) {
      const talking = !!S.call?.since;
      if (S.done.get(output)?.ok) return;
      S.done.delete(output);
      if (!talking && S.armed !== output) {
        S.armed = output;
        S.armedAt = performance.now();
        draw();
        setTimeout(() => { if (S.armed === output) { S.armed = ''; draw(); } }, 4000);
        return;
      }
      if (!talking && performance.now() - S.armedAt < SURE_MS) return;
      S.armed = '';
      const p = { output, confirmed: !talking, at: performance.now() };
      const ref = await send('door.ticket', { output });
      if (ref) wait(ref, p);
    },
  };

  // --- wygląd ---

  const CSS = `
    /* Zmienne --np-* z motywu mają pierwszeństwo przed tymi kolorami. */
    :host{--ink:var(--np-tekst,#f3efe9);--mute:var(--np-tekst-wyciszony,rgba(243,239,233,.62));--tile:var(--np-tlo-kafla,rgba(255,255,255,.05));--line:var(--np-ramka-kafla,rgba(255,255,255,.08));--ico:var(--np-tlo-ikony,rgba(255,255,255,.07));
      --on:var(--np-wlaczony,linear-gradient(150deg,rgba(255,196,120,.95),rgba(255,160,80,.85)));--on-ink:var(--np-tekst-wlaczony,#2a1a0c);--ok:var(--np-zielony,#7fd3a0);--ok-ink:#0b2a19;--bad:255,107,94;--bad-ink:#ffb3ab;
      color-scheme:dark;font:400 16px/1.3 var(--np-czcionka,Inter,"SF Pro Display",Roboto,system-ui,sans-serif);color:var(--ink)}
    *{box-sizing:border-box;min-width:0}h2,h3,p{margin:0}[hidden]{display:none!important}
    svg{width:1em;height:1em;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;flex:none}
    button{font:inherit;color:inherit;border:0;cursor:pointer;text-align:left;-webkit-tap-highlight-color:transparent}:focus-visible{outline:2px solid var(--ink);outline-offset:3px}
    .box{container-type:size;height:100%}
    .p{min-height:100%;height:100%;padding:calc(16px + var(--top,0px)) 18px calc(20px + env(safe-area-inset-bottom));display:flex;flex-direction:column;gap:12px}
    .top{display:grid;gap:10px}#head{display:flex;align-items:center;gap:12px;min-height:56px}h2{flex:1;font-size:30px;font-weight:300;letter-spacing:-.5px}
    .sq{display:grid;place-items:center;width:56px;height:56px;border-radius:16px;background:var(--ico);font-size:26px;flex:none}
    .ic{display:grid;place-items:center;width:44px;height:44px;border-radius:12px;background:var(--ico);font-size:23px;flex:none}
    #alarms{display:grid;gap:8px}:is(#alarms,#foot,#call,#scene):empty{display:none}
    .alarm{padding:12px 14px;border-radius:14px;border:1px solid rgba(var(--bad),.55);background:rgba(var(--bad),.12);color:var(--bad-ink);font-weight:500}
    #cam{position:relative;flex:1 1 0;min-height:180px;max-height:128cqw;border-radius:18px;overflow:hidden;background:#0b0c0f;border:1px solid var(--line)}
    /* Pełny kadr na start: ramka ma wtedy proporcje obrazu, bez czarnych pasów. */
    #cam.full{max-height:calc((100cqw - 36px)*var(--ratio,.75))}#cam video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}#cam.full video{object-fit:contain}
    #cam p{position:absolute;inset:0;display:grid;place-items:center;padding:24px;text-align:center;color:var(--mute);font-size:17px}#cam p:empty{display:none}
    .show{position:absolute;inset:0;width:100%;display:grid;place-content:center;justify-items:center;gap:14px;background:none;font-size:18px;font-weight:500}.show .ic{width:64px;height:64px;font-size:32px;border-radius:18px}
    .chip{position:absolute;right:10px;top:10px;background:rgba(12,13,16,.72);border-radius:12px;padding:0 14px;min-height:44px;font-size:15px;font-weight:500}.chip.full{left:10px;right:auto;top:auto;bottom:10px}
    #scene{margin-top:auto}.s{display:flex;align-items:center;gap:13px;padding:13px;min-height:72px;border-radius:16px;background:var(--tile);border:1px solid var(--line)}
    .s>div{flex:1}h3{font-size:18px;font-weight:500;line-height:1.2;overflow-wrap:anywhere}.s p{color:var(--mute);font-size:15px;margin-top:2px}
    .s.ring{background:var(--on);border-color:transparent;color:var(--on-ink)}.ring p{color:rgba(42,26,12,.78)}.ring .ic{background:rgba(255,255,255,.45)}.ring .ic svg{animation:shake .35s linear infinite}
    @keyframes shake{25%{transform:rotate(-9deg)}75%{transform:rotate(9deg)}}
    .s.bad{border-color:rgba(var(--bad),.55);background:rgba(var(--bad),.12)}.bad h3{color:var(--bad-ink)}
    .time{font-size:32px;font-weight:300;letter-spacing:-.6px;font-variant-numeric:tabular-nums}
    .side{display:contents}#foot{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:10px}
    .d{position:relative;overflow:hidden;display:flex;align-items:center;gap:12px;min-height:84px;padding:12px 13px;border-radius:16px;background:var(--tile);border:1px solid var(--line)}
    .d b{display:block;font-size:17px;font-weight:500;line-height:1.2;overflow-wrap:anywhere}.d small{display:block;font-size:14px;color:var(--mute);margin-top:2px;line-height:1.25}.d[disabled]{cursor:default}
    .d.sure{background:#f3efe9;border-color:transparent;color:#1b1c20}.sure small{color:rgba(27,28,32,.72)}.sure .ic{background:rgba(27,28,32,.1)}
    .d.sure::after{content:"";position:absolute;left:0;bottom:0;height:5px;width:100%;background:#1b1c20;transform-origin:0 0;animation:drain 4s linear forwards}@keyframes drain{to{transform:scaleX(0)}}
    .busy .ic svg{animation:turn .9s linear infinite}@keyframes turn{to{transform:rotate(1turn)}}
    .d.done{background:var(--ok);border-color:transparent;color:var(--ok-ink)}.done small{color:rgba(11,42,25,.8)}.done .ic{background:rgba(255,255,255,.4)}
    .d.fail{background:rgba(var(--bad),.12);border-color:rgba(var(--bad),.55);color:var(--bad-ink)}.fail small{color:inherit}
    #call{display:grid;gap:10px;grid-template-columns:1.1fr 1.45fr}#call.two{grid-template-columns:1.25fr 1.2fr}
    .b{display:flex;align-items:center;gap:12px;min-height:88px;padding:12px 14px;border-radius:18px;background:var(--tile);border:1px solid var(--line);font-size:18px;font-weight:500;line-height:1.15}
    .b small{display:block;font-size:13.5px;font-weight:400;margin-top:3px;opacity:.85}.b[disabled]{opacity:.6;cursor:default}
    .b.no{background:rgba(var(--bad),.12);border-color:rgba(var(--bad),.55);color:var(--bad-ink)}.no .ic{background:rgba(var(--bad),.25)}
    .b.yes{background:var(--ok);border-color:transparent;color:var(--ok-ink);font-size:23px}.yes .ic{background:rgba(255,255,255,.4)}
    .b[aria-pressed=true]{background:var(--on);border-color:transparent;color:var(--on-ink)}.b[aria-pressed=true] .ic{background:rgba(255,255,255,.45)}
    .b.wide{display:none}
    .none{max-width:460px;margin:auto;display:grid;justify-items:center;gap:14px;text-align:center}.none .ic{width:72px;height:72px;font-size:36px;border-radius:20px}.none h3{font-size:23px}.none p{color:var(--mute);font-size:17px}
    .p.alone #scene{flex:1;display:grid;margin:0}
    @container ((min-width:860px) or ((min-width:600px) and (max-height:560px))){
      .p{display:grid;gap:14px 20px;padding-inline:22px;grid-template-columns:minmax(0,1.72fr) minmax(0,1fr);grid-template-rows:auto minmax(0,1fr) auto;grid-template-areas:"t t" "v b" "s b"}
      .top{grid-area:t}#cam,#cam.full{grid-area:v;max-height:none;min-height:0}#scene{grid-area:s;margin:0}.p.alone #scene{grid-area:2/1/-1/-1}
      h2{font-size:34px}h3{font-size:21px}.s p{font-size:16px}.chip.full{display:none}
      .side{grid-area:b;display:flex;flex-direction:column;gap:12px}#foot{grid-auto-flow:row;grid-auto-columns:auto}.d{min-height:86px}.d b{font-size:19px}.d small{font-size:15px}
      #call,#call.two{margin-top:auto;grid-template-columns:1fr 1fr}.b.wide{display:flex}.b.big{grid-column:1/-1;order:9;min-height:148px;font-size:32px;padding-left:24px;gap:20px}.big .ic{width:76px;height:76px;font-size:40px;border-radius:20px}#call.two .b{grid-column:1/-1}
    }
    @container ((min-width:600px) and (max-height:560px)){
      .p{gap:8px 14px;padding-block:calc(8px + var(--top,0px)) calc(10px + env(safe-area-inset-bottom))}#head{min-height:44px}h2{font-size:24px}.sq{width:44px;height:44px;border-radius:12px}h3{font-size:18px}.s p{font-size:14px}
      .s{min-height:58px;padding:8px 12px}.side{gap:8px}#foot,#call{gap:8px}.d{min-height:54px;padding:6px 12px}.d b{font-size:16px}.d small{font-size:13px}.b{min-height:54px;padding:6px 12px;font-size:16px}
      .b.big{min-height:72px;font-size:24px;padding-left:14px;gap:14px}.big .ic{width:48px;height:48px;font-size:26px;border-radius:13px}
    }
    @container (max-width:380px){.b,.d{gap:9px;padding-inline:10px}.b .ic{width:38px;height:38px}}
    @media(prefers-reduced-motion:reduce){.ring .ic svg,.busy .ic svg{animation:none}}
    .toast{position:fixed;left:50%;top:calc(16px + env(safe-area-inset-top));transform:translateX(-50%);background:#2e2f33;border:1px solid rgba(255,255,255,.14);color:var(--ink);padding:13px 18px;border-radius:14px;z-index:3;width:max-content;max-width:calc(100vw - 24px);box-shadow:0 8px 30px #000a;font-weight:500}
  `;

  const sign = (name) => '<span class="ic">' + icon(name) + '</span>';
  const button = (cls, attrs, name, title, sub) => '<button class="b' + cls + '" ' + attrs + '>' + sign(name) + '<span>' + title + (sub ? '<small>' + sub + '</small>' : '') + '</span></button>';
  const status = (cls, name, title, sub, time) => '<div class="s' + cls + '">' + sign(name) + '<div><h3>' + title + '</h3><p>' + sub + '</p></div>' + (time ? '<span class="time"></span>' : '') + '</div>';
  const nothing = (title, sub) => '<div class="none">' + sign('off') + '<h3>' + title + '</h3><p>' + sub + '</p></div>';

  const hour = (ms) => new Date(ms).toLocaleTimeString('pl', { hour: '2-digit', minute: '2-digit' });
  function when(ms) {
    const day = new Date(ms), yesterday = new Date();
    yesterday.setDate(yesterday.getDate() - 1);
    const name = day.toDateString() === new Date().toDateString() ? 'dziś' : day.toDateString() === yesterday.toDateString() ? 'wczoraj'
      : day.toLocaleDateString('pl', { day: 'numeric', month: 'long' });
    return name + ' ' + hour(ms);
  }
  const OUTCOME = { __proto__: null, missed: () => 'nikt nie odebrał', rejected: () => 'dzwonek odrzucony', unavailable: () => 'żaden telefon nie był połączony', answered: (by) => 'odebrano' + (by ? ': ' + esc(by) : '') };

  // Kafel furtki i bramy: pytanie, czekanie i wynik są na nim samym.
  function door(o) {
    const done = S.done.get(o.id), busy = [...S.waiting.values()].some((p) => p.output === o.id), sure = S.armed === o.id;
    const [cls, name, title, sub] = busy ? [' busy', 'spin', esc(o.name), 'otwieram…'] : done ? [done.ok ? ' done' : ' fail', done.ok ? 'ok' : 'x', esc(o.name), esc(done.text)]
      : sure ? [' sure', o.icon, 'Otworzyć?', 'stuknij znów'] : ['', o.icon, esc(o.name), 'otwórz'];
    return '<button class="d' + cls + '" data-do="open" data-id="' + esc(o.id) + '"' + (busy ? ' disabled' : '') + '>' + sign(name) + '<span><b>' + title + '</b><small>' + sub + '</small></span></button>';
  }

  const clock = () => {
    const from = S.call ? S.call.since : current()?.at;
    if (!from) return '';
    const s = Math.max(0, Math.floor((Date.now() - from) / 1000));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  };

  function sceneOf(ring) {
    if (S.call) {
      if (!S.call.since) return status('', 'phone', 'Łączę rozmowę', 'za chwilę usłyszysz gościa');
      return status('', 'phone', 'Rozmowa', !S.mic ? 'bez mikrofonu, gość Cię nie słyszy' : S.muted ? 'gość Cię teraz nie słyszy' : 'gość Cię słyszy', true);
    }
    if (ring) {
      const other = ring.label && ring.label !== S.me?.floor_name;
      return status(' ring', 'bell', 'Ktoś dzwoni do furtki', S.hidden.has(ring.call_id) ? 'melodia wyciszona, można dalej odebrać' : other ? 'do: ' + esc(ring.label)
        : S.me?.outputs.length ? 'odbierz albo tylko otwórz furtkę' : 'odbierz, żeby porozmawiać', true);
    }
    if (!S.me.panel_online) return status(' bad', 'off', 'Panel przy furtce nie odpowiada', 'Dzwonek teraz nie zadziała.');
    const last = S.me.last;
    return last ? status('', 'clock', 'Ostatnio: ' + when(last.at), (OUTCOME[last.outcome] || OUTCOME.missed)(last.by)) : status('', 'bell', 'Czekam na dzwonek', 'zadzwoni też przy zamkniętej aplikacji');
  }

  function callOf(ring) {
    if (S.call) {
      return button('', 'data-do="mute" aria-pressed="' + S.muted + '"', S.muted ? 'micoff' : 'mic', S.muted ? 'Wyciszony' : 'Wycisz') + button(' no big', 'data-do="hangup"', 'x', 'Rozłącz');
    }
    if (!ring) return '';
    const id = 'data-id="' + esc(ring.call_id) + '"', quiet = S.hidden.has(ring.call_id);
    return button(' wide', 'data-do="silence" ' + id + ' aria-pressed="' + quiet + '"' + (quiet ? ' disabled' : ''), 'quiet', quiet ? 'Wyciszony' : 'Ucisz')
      + button(' no', 'data-do="reject" ' + id, 'x', 'Odrzuć', 'tylko tutaj') + button(' yes big', 'data-do="accept" ' + id + (S.busy ? ' disabled' : ''), 'phone', 'Odbierz');
  }

  // Ekran składa się z części. Podmienia się tylko ta, która się zmieniła, żeby obraz nie migał, a przyciski nie znikały pod palcem.
  function parts(panel) {
    const ring = current(), idle = !S.call && !ring;
    const alone = S.call || ring ? '' : S.haDown ? nothing('Brak połączenia z Home Assistant', 'Łączę się dalej sam.')
      : S.assigned === false ? nothing('Nie masz przypisanego piętra', 'Dodaj swoją osobę w ustawieniach domofonu, w zakładce Dzwonienie.')
        : S.online && S.me ? '' : S.offAt ? nothing('Knefel nie działa od ' + hour(S.offAt), 'Dzwonek nie zadzwoni na telefonach. Furtkę otworzysz kluczem, a bramę pilotem. Łączę się dalej sam.')
          : nothing('Łączę się z domofonem', 'Jeśli to trwa dłużej, serwer domofonu nie działa.');
    const camera = !alone && S.online && S.me?.camera;
    return {
      alone: !!alone, camera,
      html: {
        head: (panel ? '<button class="sq" data-do="menu" aria-label="Menu Home Assistant">' + icon('menu') + '</button>' : '') + '<h2>Knefel</h2>'
          + (!panel && S.open && idle ? '<button class="sq" data-do="close" aria-label="Zamknij domofon">' + icon('x') + '</button>' : ''),
        alarms: alone ? '' : [...S.alarms.values()].map((a) => '<div class="alarm" role="alert">' + esc(a.text) + (a.since ? ', od ' + when(a.since).replace('dziś ', '') : '') + '</div>').join(''),
        camui: !camera ? '' : idle && !S.watching ? '<button class="show" data-do="watch">' + sign('cam') + 'Pokaż kamerę</button>'
          : (S.cam?.live ? '<button class="chip full" data-do="full">' + (S.full ? 'Powiększ' : 'Cały kadr') + '</button>' : '') + (idle ? '<button class="chip" data-do="watch">Wyłącz obraz</button>' : ''),
        scene: alone || sceneOf(ring),
        foot: alone ? '' : (S.me?.outputs || []).map(door).join(''),
        call: callOf(ring),
        toast: S.toast ? '<div class="toast" role="status">' + esc(S.toast) + '</div>' : '',
      },
    };
  }

  const FRAME = '<div class="box"><div class="p"><div class="top"><header id="head"></header><div id="alarms"></div></div><div id="cam" hidden><video autoplay muted playsinline aria-label="Obraz z kamery przy furtce"></video><p></p><div id="camui"></div></div><div id="scene"></div><div class="side"><div id="foot"></div><div id="call"></div></div></div></div><div id="toast"></div>';

  // Układ szeroki jest narysowany dla 1067 x 640. Na większym ekranie rośnie w całości, żeby przyciski dało się trafić z kilku kroków.
  const DESIGN = [1067, 640], SCALE_MAX = 1.6;

  class View extends HTMLElement {
    connectedCallback() {
      if (!this.shadowRoot) {
        this.attachShadow({ mode: 'open' }).innerHTML = '<style>' + CSS + '</style>' + FRAME;
        this.last = {};
        this.page = this.shadowRoot.querySelector('.p');
        this.video = this.shadowRoot.querySelector('video');
        this.video.muted = true;
        this.video.addEventListener('playing', () => { if (S.cam?.stream) { S.cam.live = true; clearTimeout(S.cam.timer); draw(); } });
        this.video.addEventListener('resize', () => { if (this.video.videoWidth) this.video.parentElement.style.setProperty('--ratio', this.video.videoHeight / this.video.videoWidth); });
        this.shadowRoot.addEventListener('click', (e) => {
          const b = e.target.closest('button[data-do]');
          if (b && !b.disabled) b.dataset.do === 'menu' ? this.dispatchEvent(new Event('hass-toggle-menu', { bubbles: true, composed: true })) : DO[b.dataset.do](b.dataset.id);
        });
      }
      views.add(this);
      this.sizer ||= new ResizeObserver(() => this.fit());
      this.sizer.observe(this);
      this.draw();
    }
    fit() {
      const scale = Math.min(this.clientWidth / DESIGN[0], this.clientHeight / DESIGN[1], SCALE_MAX);
      this.shadowRoot.querySelector('.box').style.zoom = scale > 1 ? scale.toFixed(3) : '';
    }
    disconnectedCallback() { this.sizer.disconnect(); views.delete(this); this.video.srcObject = null; syncCamera(); }
    draw() {
      const next = parts(this instanceof Panel), focused = this.shadowRoot.activeElement?.dataset.do;
      for (const [id, html] of Object.entries(next.html)) {
        if (html === this.last[id]) continue;
        this.last[id] = html;
        this.shadowRoot.getElementById(id).innerHTML = html;
      }
      if (focused && !this.shadowRoot.activeElement) this.shadowRoot.querySelector('[data-do="' + focused + '"]')?.focus();
      this.page.classList.toggle('alone', next.alone);
      this.shadowRoot.getElementById('call').classList.toggle('two', !!S.call);
      const cam = S.cam, video = this.video, box = video.parentElement;
      box.hidden = !next.camera;
      box.classList.toggle('full', S.full);
      if (video.srcObject !== (cam?.stream || null)) {
        video.srcObject = cam?.stream || null;
        if (video.srcObject) video.play().catch(() => {});
      }
      const text = !cam || cam.live ? '' : cam.failed ? 'Kamera nie odpowiada. Próbuję dalej.' : 'Włączam kamerę…';
      if (video.nextElementSibling.textContent !== text) video.nextElementSibling.textContent = text;
      this.tick();
    }
    // Zegar zmienia sam tekst, żeby nie podmieniać przycisków w trakcie stuknięcia.
    tick() {
      const time = this.shadowRoot.querySelector('.time');
      if (time) time.textContent = clock();
    }
  }
  setInterval(() => { if (S.call || current()) views.forEach((v) => v.tick()); }, 500);

  class Panel extends View {
    connectedCallback() {
      super.connectedCallback();
      Object.assign(this.style, { display: 'block', height: '100dvh', overflow: 'auto', background: BACKGROUND });
      syncOverlay();
    }
    disconnectedCallback() { super.disconnectedCallback(); syncOverlay(); }
  }

  // Na innych stronach HA dzwonek i rozmowa zasłaniają cały ekran.
  class Overlay extends View {
    connectedCallback() {
      super.connectedCallback();
      this.style.setProperty('--top', 'env(safe-area-inset-top)'); // kartę w menu odsuwa od paska stanu sam HA
      Object.assign(this.style, { position: 'fixed', inset: '0', zIndex: '2147483000', overflow: 'auto', background: BACKGROUND });
      this.setAttribute('role', 'dialog');
      this.setAttribute('aria-modal', 'true');
      this.setAttribute('aria-label', 'Knefel');
    }
  }
  customElements.define('knefel-panel', Panel);
  customElements.define('knefel-overlay', Overlay);

  let overlay;
  function syncOverlay() {
    const panel = [...views].some((v) => v instanceof Panel);
    const needed = !panel && (S.call || current() || S.open);
    if (needed && !overlay) document.body.append((overlay = document.createElement('knefel-overlay')));
    if (!needed && overlay) { const old = overlay; overlay = null; old.remove(); }
  }

  // Kafel na pulpicie otwiera domofon adresem #knefel, od razu z obrazem. Cofnięcie albo krzyżyk wraca do pulpitu.
  function followHash() {
    const open = location.hash === '#knefel';
    if (open === S.open) return;
    S.open = open;
    DO.watch(open);
  }
  ['location-changed', 'popstate', 'hashchange'].forEach((name) => addEventListener(name, followHash));
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && S.open && !S.call && !current()) DO.close(); });

  // Zamknięta karta nie zostawia włączonego mikrofonu.
  addEventListener('pagehide', () => { closeAudio(); if (S.cam) stopCamera(); });

  (async () => {
    while (!window.hassConnection) await new Promise((r) => setTimeout(r, 200));
    S.conn = (await window.hassConnection).conn;
    followHash();
    // Biblioteka HA sama ponawia subskrypcję po zerwaniu. Numer ekranu zostaje ten sam.
    for (;;) {
      try {
        await S.conn.subscribeMessage(receive, { type: 'knefel/connect', client: S.client });
        break;
      } catch (e) {
        await new Promise((r) => setTimeout(r, e.code === 'unknown_command' ? 60000 : 10000));
      }
    }
    S.conn.addEventListener('disconnected', () => { S.online = false; S.haDown = true; draw(); });
    S.conn.addEventListener('ready', () => { S.haDown = false; draw(); });
  })();
})();
