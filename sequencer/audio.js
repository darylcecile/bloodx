// BX-16 sound, playhead and pulse scope. Blood owns every piece of user state: after each render
// this script reads the rendered machine (transport, tempo, and each track's voice, mute and
// pads), schedules drum hits ahead of time on the Web Audio clock, and lights the playhead and
// draws the scope for the step that is being heard. No audio starts until Play is pressed.
(() => {
  const STEPS = 16;
  const AHEAD = 0.1; // seconds of audio scheduled ahead of the clock
  const TICK = 25; // milliseconds between scheduling passes
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const $ = selector => document.querySelector(selector);
  const $$ = selector => document.querySelectorAll(selector);

  let machine = { playing: false, bpm: 0, tracks: [] };
  let ctx, noise, master;
  let run = null; // the current playback: its output bus, next step and that step's start time
  let heard = []; // scheduled steps, oldest first, kept until a later step is heard
  let shown = -1; // the step the playhead lights show
  let frame = 0;
  let pressed = null; // the focused element when the latest click began

  function read() {
    return {
      playing: $('.play').dataset.playing === 'true',
      bpm: Number($('.bpm').textContent),
      tracks: [...$$('.track')].map(track => ({
        voice: track.dataset.voice,
        muted: track.dataset.muted === 'true',
        pads: [...track.querySelectorAll('.pad')].map(pad => pad.getAttribute('aria-pressed') === 'true'),
      })),
    };
  }

  // ─── Synthesis ────────────────────────────────────────────────────────

  const DRIVE = Float32Array.from({ length: 1025 }, (_, i) => 0.9 * Math.tanh(3 * (i / 512 - 1)) / Math.tanh(3));
  // Output stage: a tanh ceiling with slope LEVEL at low level, so loud stacks round off
  // just below full scale instead of clipping.
  const CEILING = Float32Array.from({ length: 1025 }, (_, i) => Math.tanh(4 * (i / 512 - 1)));
  const LEVEL = 0.62;

  function boot() {
    ctx = new AudioContext({ latencyHint: 'interactive' });
    noise = new AudioBuffer({ length: ctx.sampleRate, sampleRate: ctx.sampleRate });
    const samples = noise.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    master = new DynamicsCompressorNode(ctx, { threshold: -10, knee: 6, ratio: 4, attack: 0.003, release: 0.15 });
    master
      .connect(new GainNode(ctx, { gain: LEVEL / 4 }))
      .connect(new WaveShaperNode(ctx, { curve: CEILING, oversample: '2x' }))
      .connect(ctx.destination);
  }

  // A gain that strikes `peak` in 2 ms, then decays exponentially over `decay` seconds.
  function strike(time, peak, decay) {
    const gain = new GainNode(ctx, { gain: 0 });
    gain.gain.setValueAtTime(0, time);
    gain.gain.linearRampToValueAtTime(peak, time + 0.002);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.002 + decay);
    return gain;
  }

  // An oscillator that sweeps from `from` to `to` Hz over `sweep` seconds and sounds for `length`.
  function tone(time, length, type, from, to = from, sweep = length) {
    const node = new OscillatorNode(ctx, { type, frequency: from });
    node.frequency.setValueAtTime(from, time);
    node.frequency.exponentialRampToValueAtTime(to, time + sweep);
    node.start(time);
    node.stop(time + length);
    return node;
  }

  function hiss(time, length) {
    const node = new AudioBufferSourceNode(ctx, { buffer: noise });
    node.start(time, Math.random() * (noise.duration - length), length);
    return node;
  }

  const filter = (type, frequency, Q = 0.7) => new BiquadFilterNode(ctx, { type, frequency, Q });

  const VOICES = {
    // A sine diving from 170 Hz to 50 Hz, driven into a soft clipper, over a beater click.
    kick(time, out) {
      tone(time, 0.6, 'sine', 170, 50, 0.12)
        .connect(strike(time, 1, 0.5))
        .connect(new WaveShaperNode(ctx, { curve: DRIVE, oversample: '2x' }))
        .connect(out);
      hiss(time, 0.012).connect(filter('highpass', 2500)).connect(strike(time, 0.3, 0.01)).connect(out);
    },
    // A triangle thump under a burst of bright noise.
    snare(time, out) {
      tone(time, 0.2, 'triangle', 240, 165, 0.06).connect(strike(time, 0.5, 0.12)).connect(out);
      hiss(time, 0.3).connect(filter('highpass', 1300)).connect(strike(time, 0.55, 0.2)).connect(out);
    },
    // Six square waves at the 808's inharmonic ratios, filtered down to their metallic top.
    hat(time, out) {
      const band = filter('bandpass', 10000, 0.9);
      band.connect(filter('highpass', 7000)).connect(strike(time, 0.14, 0.05)).connect(out);
      for (const ratio of [2, 3, 4.16, 5.43, 6.79, 8.21]) tone(time, 0.08, 'square', 40 * ratio).connect(band);
    },
    // Three quick hands, then a short room tail of band-passed noise.
    clap(time, out) {
      const hands = new GainNode(ctx, { gain: 0 });
      for (const at of [0, 0.012, 0.024]) {
        hands.gain.setValueAtTime(0.9, time + at);
        hands.gain.exponentialRampToValueAtTime(0.1, time + at + 0.011);
      }
      hands.gain.setValueAtTime(0.75, time + 0.036);
      hands.gain.exponentialRampToValueAtTime(0.0001, time + 0.26);
      hiss(time, 0.3).connect(filter('bandpass', 1150, 1.1)).connect(hands).connect(out);
    },
  };

  // ─── Transport ────────────────────────────────────────────────────────

  function play() {
    if (!ctx) boot();
    ctx.resume();
    const bus = new GainNode(ctx);
    bus.connect(master);
    run = { bus, step: 0, time: ctx.currentTime + 0.05, timer: setInterval(schedule, TICK) };
    schedule();
    frame = requestAnimationFrame(animate);
  }

  function stop() {
    const { bus, timer } = run;
    clearInterval(timer);
    bus.gain.setTargetAtTime(0, ctx.currentTime, 0.01); // silences hits already scheduled
    setTimeout(() => bus.disconnect(), 250);
    cancelAnimationFrame(frame);
    run = null;
    heard = [];
    shown = -1;
  }

  // Each sixteenth takes its length from the tempo when it is scheduled, so tempo changes land
  // on the next step without moving the playhead. Steps that are already late stay silent.
  function schedule() {
    while (run.time < ctx.currentTime + AHEAD) {
      const { step, time } = run;
      const length = 15 / machine.bpm;
      if (time >= ctx.currentTime) {
        for (const track of machine.tracks) if (!track.muted && track.pads[step]) VOICES[track.voice](time, run.bus);
      }
      heard.push({ step, time, length });
      run.step = (step + 1) % STEPS;
      run.time = time + length;
    }
  }

  // ─── Playhead and scope ───────────────────────────────────────────────

  // The context time now leaving the speakers: the clock runs ahead of the ear by the output
  // latency, and currentTime only advances once per rendered chunk.
  function heardTime() {
    const stamp = ctx.getOutputTimestamp?.();
    if (stamp?.performanceTime) return stamp.contextTime + (performance.now() - stamp.performanceTime) / 1000;
    return ctx.currentTime - (ctx.outputLatency || 0);
  }

  function animate() {
    frame = requestAnimationFrame(animate);
    const now = heardTime();
    const latest = heard.findLastIndex(beat => beat.time <= now);
    heard.splice(0, latest);
    const beat = latest >= 0 ? heard[0] : null;
    const step = beat ? beat.step : -1;
    if (step !== shown) light(step);
    else if (still.matches) return;
    if (!beat) return draw(0);
    draw(beat.step + (still.matches ? 1 : Math.min(1, (now - beat.time) / beat.length)));
  }

  function light(step) {
    shown = step;
    const cells = step < 0 ? [] : [...$$(`.steps > :nth-child(${step + 1}), .pad:nth-child(${step + 1})`)];
    for (const lit of $$('.now')) if (!cells.includes(lit)) lit.classList.remove('now');
    for (const cell of cells) if (!cell.classList.contains('now')) cell.classList.add('now');
  }

  // Each voice's pulse signature over one step, `t` running from 0 to 1.
  const SIGNATURES = {
    kick: t => t < 0.05 ? -0.12 * Math.sin(t / 0.05 * Math.PI)
      : t < 0.12 ? Math.sin((t - 0.05) / 0.07 * Math.PI / 2)
      : t < 0.2 ? 1 - 1.5 * (t - 0.12) / 0.08
      : t < 0.28 ? -0.5 + 0.5 * (t - 0.2) / 0.08
      : t < 0.6 ? 0.16 * Math.sin((t - 0.28) / 0.32 * Math.PI) : 0,
    snare: t => t < 0.55 ? Math.sin(t * 173) * Math.cos(t * 97) * 0.55 * (1 - t / 0.55) : 0,
    hat: t => t > 0.05 && t < 0.25 ? Math.sin(t * 260) * 0.14 * (1 - (t - 0.05) / 0.2) : 0,
    clap: t => [0, 0.1, 0.2].reduce((sum, at, hand) => {
      const d = t - at;
      return d > 0 && d < 0.08 ? sum + Math.sin(d / 0.08 * Math.PI) * (hand === 2 ? 0.62 : 0.4) * (hand % 2 ? -1 : 1) : sum;
    }, 0),
  };

  // A heart monitor: every live voice writes its signature into the trace at its steps. While
  // playing, the bright trace sweeps up to `position` (in steps) over last bar's fading trace;
  // `null` shows the whole pattern on standby.
  function draw(position) {
    const canvas = $('.scope');
    const ratio = devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const width = Math.round(w * ratio);
    const height = Math.round(h * ratio);
    if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, { width, height });
    const g = canvas.getContext('2d');
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, w, h);

    const u = h / 168;
    const left = 22 * u;
    const top = 44 * u;
    const bottom = h - 22 * u;
    const stepWidth = (w - 2 * left) / STEPS;
    const middle = (top + bottom) / 2;
    const amplitude = (bottom - top) * 0.46;

    // Dot graticule: a column of dots per step, brighter on each beat, with a fine centre line.
    for (let i = 0; i <= STEPS; i++) {
      g.fillStyle = i % 4 ? 'rgba(244,239,230,.13)' : 'rgba(244,239,230,.3)';
      for (let r = 0; r <= 8; r++) {
        g.beginPath();
        g.arc(left + i * stepWidth, top + (bottom - top) * r / 8, (i % 4 ? 0.9 : 1.2) * u, 0, Math.PI * 2);
        g.fill();
      }
    }
    g.fillStyle = 'rgba(244,239,230,.08)';
    g.fillRect(left, middle - 0.5 * u, w - 2 * left, u);

    const live = machine.tracks.filter(track => !track.muted);
    g.font = `500 ${10 * u}px "SF Mono", ui-monospace, Menlo, monospace`;
    g.textBaseline = 'alphabetic';
    g.textAlign = 'left';
    g.fillStyle = position === null ? 'rgba(244,239,230,.42)' : '#ff5148';
    g.fillText(position === null ? 'STANDBY' : 'PULSE', left, 26 * u);
    g.textAlign = 'right';
    g.fillStyle = 'rgba(244,239,230,.42)';
    g.fillText(`${live.length} VOICE${live.length === 1 ? '' : 'S'}`, w - left, 26 * u);

    const hits = Array.from({ length: STEPS }, (_, step) =>
      live.filter(track => track.pads[step]).map(track => SIGNATURES[track.voice]));
    const y = x => {
      const at = (x - left) / stepWidth;
      const step = Math.min(STEPS - 1, Math.floor(at));
      const v = hits[step].reduce((sum, signature) => sum + signature(at - step), 0);
      return middle - Math.max(-1.1, Math.min(1.1, v)) * amplitude;
    };
    const trace = (from, to, alpha, blur) => {
      g.save();
      g.strokeStyle = `rgba(255,74,62,${alpha})`;
      g.shadowColor = 'rgba(255,48,36,.85)';
      g.shadowBlur = blur;
      g.lineWidth = 2 * u;
      g.lineJoin = 'round';
      g.beginPath();
      g.moveTo(from, y(from));
      for (let x = from + 0.5; x <= to; x += 0.5) g.lineTo(x, y(x));
      g.stroke();
      g.restore();
    };

    if (position === null) return trace(left, w - left, 0.55, 4 * u);
    const head = left + position * stepWidth;
    trace(Math.min(head + stepWidth * 0.9, w - left), w - left, 0.2, 0);
    trace(left, head, 1, 10 * u);
    g.fillStyle = '#fff4ee';
    g.shadowColor = '#ff3a2e';
    g.shadowBlur = 14 * u;
    g.beginPath();
    g.arc(head, y(head), 2.6 * u, 0, Math.PI * 2);
    g.fill();
    g.shadowBlur = 0;
  }

  // ─── Render hook ──────────────────────────────────────────────────────

  // A key that disables itself (Add when the bays fill, a move key reaching the end, a tempo
  // limit) drops focus to the page, so hand it to the key that now does the next useful thing.
  function rescueFocus() {
    const lost = pressed;
    pressed = null;
    if (!lost?.disabled || document.activeElement?.matches(':enabled')) return;
    const next = lost.matches('.add')
      ? $('.tracks > :last-child .mute')
      : lost.parentNode.querySelector(':scope > :is(.up, .down, .slower, .faster):enabled');
    next?.focus();
  }

  function sync() {
    machine = read();
    if (machine.playing && !run) play();
    if (!machine.playing && run) stop();
    light(shown); // new or re-rendered pads pick up the playhead
    if (!run) draw(null);
    rescueFocus();
  }

  document.addEventListener('click', () => { pressed = document.activeElement; }, true);
  document.addEventListener('bloodx:render', sync);
  addEventListener('resize', () => run || draw(null));
  if ($('.machine')) sync();
})();
