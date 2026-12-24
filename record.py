"""Record the BloodX promo: real clicks on BloodX.html in headless Chrome, with its real sound.

Run it from the folder that should receive bloodx-demo.mp4 and bloodx-demo.gif:

    python3 path/to/record.py [output-folder]

BloodX.html is read from this script's folder. Set CHROME or FFMPEG to choose the binaries;
ffmpeg is otherwise found on PATH or in ./media-bin. `browser()` is reusable on its own.
"""
import base64
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHROME = os.getenv("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") or \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FFMPEG = os.getenv("FFMPEG") or shutil.which("ffmpeg") or str(Path("media-bin/ffmpeg").resolve())
FPS = 30
SECONDS = 22.5
PLAY = 0.45  # the first press of Play; at 120 BPM each 16-step bar then lasts two seconds
BAR = 2.0
HOLD = 0.09  # how long a press keeps the button down


def bar(n, early=0.15):
    """Just before bar `n` starts, so a change is heard from its first step."""
    return PLAY + n * BAR - early


def pad(voice, step):
    return f'.track[data-voice="{voice}"] .pad:nth-child({step})'


def track(voice, button):
    return f'.track[data-voice="{voice}"] .{button}'


# Seconds into the film, then a button to press or an overlay call.
STORY = [
    (PLAY, ".play"),
    (1.20, pad("hat", 4)),
    (1.55, pad("hat", 8)),
    (1.90, pad("hat", 12)),
    (2.25, pad("hat", 16)),
    (2.90, pad("kick", 15)),
    (bar(3, 0.2), ".add"),
    (bar(3, 0.05), f"film.hover({json.dumps(pad('clap', 14))}, 600)"),
    (bar(3, -0.1), "film.code()"),
    # Clap reads 13, 14, 16 beside the card and plays once in place,
    # then climbs with that edit while the wire follows it.
    (7.60, pad("clap", 14)),
    (8.75, track("clap", "up")),
    (9.30, track("clap", "up")),
    (9.85, track("clap", "up")),
    (10.75, "film.hide()"),
    (bar(7), track("kick", "mute")),
    (bar(8), track("kick", "mute")),
    (17.40, "film.hover('.play', 900)"),
    (bar(9, 0), "film.outro()"),
    (bar(10, -0.1), ".play"),
]

# Installed before BloodX.html runs: copies everything an AudioContext sends to its speakers.
TAP = r"""(() => {
  const connect = AudioNode.prototype.connect;
  const taps = new WeakMap();
  function tap(context) {
    if (!taps.has(context)) {
      const node = context.createScriptProcessor(16384, 2, 2);
      const capture = { context, node, chunks: [], stamp: null };
      // Chrome hands the script the input it took in two buffers before the output's playbackTime.
      const lag = 2 * node.bufferSize / context.sampleRate;
      node.onaudioprocess = event => {
        const input = event.inputBuffer;
        capture.chunks.push([event.playbackTime - lag, input.getChannelData(0).slice(), input.getChannelData(1).slice()]);
        const stamp = context.getOutputTimestamp();
        if (stamp.performanceTime) capture.stamp = stamp;
      };
      connect.call(node, context.destination);
      taps.set(context, node);
      window.recorderTap = capture;
    }
    return taps.get(context);
  }
  AudioNode.prototype.connect = function (target, output = 0, ...rest) {
    if (target instanceof AudioDestinationNode) connect.call(this, tap(this.context), output);
    return connect.call(this, target, output, ...rest);
  };
})()"""

# 16-bit stereo PCM from the tap, and the wall-clock time its first sample reached the speakers.
EXPORT = r"""(async () => {
  const { context, chunks, stamp } = window.recorderTap ?? {};
  if (!chunks?.length || !stamp) throw Error('No sound reached the AudioContext destination');
  const rate = context.sampleRate, first = chunks[0][0], [last, tail] = chunks.at(-1);
  let peak = 0;
  for (const [, left, right] of chunks) for (let i = 0; i < left.length; i++) peak = Math.max(peak, Math.abs(left[i]), Math.abs(right[i]));
  const gain = Math.min(1, 0.89 / peak) * 32767; // peaks at -1 dBFS
  const pcm = new Int16Array((Math.round((last - first) * rate) + tail.length) * 2);
  for (const [time, left, right] of chunks) {
    const at = Math.round((time - first) * rate) * 2;
    for (let i = 0; i < left.length; i++) {
      pcm[at + 2 * i] = left[i] * gain;
      pcm[at + 2 * i + 1] = right[i] * gain;
    }
  }
  const url = await new Promise(done => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result);
    reader.readAsDataURL(new Blob([pcm.buffer]));
  });
  const wall = performance.timeOrigin + stamp.performanceTime + (first - stamp.contextTime) * 1000;
  return { rate, wall, peak, data: url.slice(url.indexOf(',') + 1) };
})()"""

# Recorder-only layer in the instrument's off-white, ink and playhead red: a pointer that shows each
# real press, the code card and the closing card. Every position comes from the live layout.
FILM = r"""((first, lines) => {
  const root = document.createElement('div');
  root.id = 'film';
  root.innerHTML = `<style>
    #film { --paper: #f1eee7; --ink: #17181b; --red: #e8291f; --red-on-ink: #ff4b3e;
      --sans: system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
      --mono: ui-monospace, "SF Mono", Menlo, monospace;
      position: fixed; inset: 0; z-index: 2147483000; pointer-events: none;
      font-family: var(--sans); -webkit-font-smoothing: antialiased; }
    #film .cursor { position: absolute; left: -4px; top: -3px; z-index: 5;
      transition: translate 0s cubic-bezier(.55, 0, .2, 1); filter: drop-shadow(0 2px 3px rgba(0, 0, 0, .35)); }
    #film .cursor path { fill: var(--ink); stroke: #fff; stroke-width: 1.6; stroke-linejoin: round;
      transform-origin: 4px 3px; transition: scale 70ms, fill 70ms; }
    #film .cursor.down path { scale: .8; fill: var(--red); }
    #film .ring { position: absolute; z-index: 4; width: 60px; height: 60px; margin: -30px 0 0 -30px;
      border: 3px solid var(--red); border-radius: 50%; animation: ring 520ms cubic-bezier(.2, .7, .3, 1) forwards; }
    @keyframes ring { from { scale: .2; opacity: 1; } to { scale: 1.2; opacity: 0; } }
    #film .panel { position: absolute; top: 0; bottom: 0; left: 0; z-index: 2; box-sizing: border-box; margin: 0;
      display: flex; flex-direction: column; justify-content: center; padding: 0 40px 0 56px;
      color: var(--ink); background: var(--paper);
      box-shadow: inset -4px 0 0 var(--red), 10px 0 28px rgba(0, 0, 0, .2);
      translate: calc(-100% - 40px) 0; transition: translate 380ms cubic-bezier(.75, 0, .2, 1); }
    #film .panel.on { translate: 0 0; }
    #film .eyebrow { margin: 0; font: 700 14px/1 var(--sans); letter-spacing: .14em; text-transform: uppercase; color: var(--red); }
    #film h2 { margin: 18px 0 0; font: 700 56px/1.02 var(--sans); letter-spacing: -.03em; }
    #film h2 span { display: block; color: var(--red); }
    #film .lead { margin: 18px 0 0; font: 500 21px/1.35 var(--sans); color: rgba(23, 24, 27, .74); }
    #film .listing { margin: 34px -36px 0 -56px; padding: 22px 36px 26px 56px; color: var(--paper); background: var(--ink); }
    #film .listing p { margin: 0 0 14px; font: 500 15px/1 var(--mono); color: rgba(241, 238, 231, .62); }
    #film pre { margin: 0; font: 400 21px/1.75em var(--mono); }
    #film pre div { position: relative; white-space: pre; color: rgba(241, 238, 231, .84); }
    #film pre b { position: absolute; left: -56px; width: 40px; text-align: right; font-size: 14px; font-weight: 400;
      color: rgba(241, 238, 231, .5); }
    #film pre .mount { padding-bottom: .75em; color: var(--paper); }
    #film .fold { padding: 2px 10px; border: 1px solid rgba(241, 238, 231, .32); border-radius: 4px;
      font: 500 15px/1 var(--sans); color: rgba(241, 238, 231, .72); }
    #film pre i { position: relative; font-style: normal; }
    #film .hit { margin: 0 -.2ch; padding: 0 .2ch; border-radius: 3px; color: #fff;
      background: linear-gradient(var(--red), var(--red)) 0 0 / 0 100% no-repeat; transition: background-size 260ms 700ms; }
    #film .code.on .hit { background-size: 100% 100%; }
    #film .note { background: linear-gradient(var(--red-on-ink), var(--red-on-ink)) 0 100% / 0 2px no-repeat;
      transition: background-size 300ms 950ms; }
    #film .note::after { content: attr(data-note); position: absolute; left: 0; top: 100%; margin-top: 5px;
      font: 700 13px/1 var(--sans); letter-spacing: .12em; text-transform: uppercase; color: var(--red-on-ink);
      opacity: 0; transition: opacity 240ms 1050ms; }
    #film .code.on .note { background-size: 100% 2px; }
    #film .code.on .note::after { opacity: 1; }
    #film .wire { position: absolute; inset: 0; z-index: 3; width: 100%; height: 100%; overflow: visible;
      opacity: 0; transition: opacity 200ms; }
    #film .wire.on { opacity: 1; }
    #film .wire path { fill: none; stroke: var(--red); stroke-width: 2.5; stroke-dasharray: 1; stroke-dashoffset: 1; }
    #film .wire.on path { stroke-dashoffset: 0; transition: stroke-dashoffset 420ms 1250ms cubic-bezier(.6, 0, .3, 1); }
    #film .wire circle { fill: var(--paper); stroke: var(--red); stroke-width: 2.5; opacity: 0; }
    #film .wire.on circle { opacity: 1; transition: opacity 160ms 1640ms; }
    #film .word { margin: 0; font: 800 132px/.9 var(--sans); letter-spacing: -.05em; white-space: nowrap; }
    #film .word span { color: var(--red); }
    #film .rule { width: 72px; height: 6px; margin: 30px 0 26px; background: var(--red); transform-origin: left; scale: 0 1; }
    #film .outro.on .rule { scale: 1 1; transition: scale 420ms 280ms cubic-bezier(.6, 0, .2, 1); }
    #film .tag { margin: 0; font: 600 30px/1.15 var(--sans); letter-spacing: -.01em; white-space: nowrap; }
    #film .made { margin: 12px 0 0; font: 500 20px/1.3 var(--sans); color: rgba(23, 24, 27, .7); white-space: nowrap; }
  </style>
  <svg class="cursor" width="32" height="32"><path d="M4 3v22l6-5.6 4.4 9.6 4.4-2-4.4-9.4h8.4z"/></svg>
  <section class="panel code">
    <p class="eyebrow">BloodX · keyed components</p>
    <h2>Move a track.<span>Keep its beat.</span></h2>
    <p class="lead">BloodX keeps each component’s state under its key.</p>
    <div class="listing"><p>sequencer/machine.blood</p><pre></pre></div>
  </section>
  <svg class="wire"><path pathLength="1"/><circle r="5"/></svg>
  <section class="panel outro">
    <h3 class="word">Blood<span>X</span></h3>
    <div class="rule"></div>
    <p class="tag">A tiny UI framework for Blood.</p>
    <p class="made">Keyed components. Real DOM.</p>
  </section>`;
  document.body.append(root);
  const $ = selector => root.querySelector(selector);
  const box = selector => document.querySelector(selector).getBoundingClientRect();
  // Panels stop in the gutter before a group of four steps, so the machine beside them stays whole.
  const before = step => box(`.track .pad:nth-child(${step})`).left - 24;
  // Shrinks one line of text until it fits its box.
  const fit = (element, size) => {
    element.style.fontSize = `${size}px`;
    element.style.fontSize = `${size * Math.min(1, element.clientWidth / element.scrollWidth)}px`;
  };
  const escape = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const mark = line => line
    .replace('v.mount', '<i class="hit">v.mount</i>')
    .replace('voice.id()', '<i class="note" data-note="key">voice.id()</i>')
    .replace(/sequencer\.Track \{[^}]*\}/, code => `<i class="note" data-note="component">${code}</i>`);

  // The real lines, with any run longer than the mount line folded so nothing is cropped.
  const width = lines.find(line => line.includes('v.mount(')).length;
  const rows = [];
  lines.forEach((line, i) => {
    if (line.length <= width) return rows.push({ number: first + i, line });
    if (!rows.at(-1)?.fold) rows.push({ fold: [], indent: line.match(/^ */)[0] });
    rows.at(-1).fold.push(line.match(/let (\w+)/)?.[1]);
  });
  const pre = $('pre');
  pre.innerHTML = rows.map(({ number, line, fold, indent }) => fold
    ? `<div>${indent}<span class="fold">${fold.join(' & ')} handlers · ${fold.length} lines</span></div>`
    : line.includes('v.mount(')
      ? `<div class="mount"><b>${number}</b>${mark(escape(line))}</div>`
      : `<div><b>${number}</b>${escape(line)}</div>`).join('');
  const mount = $('.mount');

  // Runs from the end of the mount line to the clap track, wherever that track is now.
  function wire(edge) {
    if (!$('.code.on')) return;
    const range = document.createRange();
    range.selectNodeContents(mount);
    const end = range.getBoundingClientRect().right, hit = $('.hit').getBoundingClientRect();
    const pad = box('.track[data-voice="clap"] .pad:nth-child(13)');
    const x = pad.left - 10, y = pad.top + pad.height / 2;
    $('.wire path').setAttribute('d', `M${end + 14} ${hit.top + hit.height / 2}H${edge - 22}V${y}H${x}`);
    $('.wire circle').setAttribute('cx', x);
    $('.wire circle').setAttribute('cy', y);
    requestAnimationFrame(() => wire(edge));
  }

  addEventListener('mousedown', event => {
    $('.cursor').classList.add('down');
    const ring = document.createElement('i');
    ring.className = 'ring';
    ring.style.left = `${event.clientX}px`;
    ring.style.top = `${event.clientY}px`;
    ring.onanimationend = () => ring.remove();
    root.append(ring);
  }, true);
  addEventListener('mouseup', () => $('.cursor').classList.remove('down'), true);

  window.film = {
    renders: 0,
    at: [0, 0],
    // Where a person would press: the middle of the button's label, or of the button.
    target(selector) {
      const button = document.querySelector(selector);
      if (!button || button.disabled) throw Error(`Cannot press ${selector}`);
      const range = document.createRange();
      range.selectNodeContents(button);
      const text = range.getBoundingClientRect();
      const { x: left, y: top, width, height } = text.width ? text : button.getBoundingClientRect();
      const x = Math.round(left + width / 2), y = Math.round(top + height / 2);
      if (!button.contains(document.elementFromPoint(x, y))) throw Error(`${selector} is hidden`);
      return [x, y, this.renders, Math.hypot(x - this.at[0], y - this.at[1])];
    },
    aim(x, y, ms) {
      this.at = [x, y];
      $('.cursor').style.transitionDuration = `${ms}ms`;
      $('.cursor').style.translate = `${x}px ${y}px`;
    },
    hover(selector, ms) {
      const [x, y] = this.target(selector);
      this.aim(x, y, ms);
    },
    code() {
      const edge = before(13);
      $('.code').style.width = `${edge}px`;
      fit(pre, 21);
      root.offsetWidth;
      $('.code').classList.add('on');
      $('.wire').classList.add('on');
      wire(edge);
    },
    hide() {
      for (const shown of root.querySelectorAll('.on')) shown.classList.remove('on');
    },
    outro() {
      $('.outro').style.width = `${before(9)}px`;
      fit($('.word'), 132);
      fit($('.tag'), 30);
      fit($('.made'), 20);
      root.offsetWidth;
      $('.outro').classList.add('on');
    },
  };
  document.addEventListener('bloodx:render', () => film.renders++);
  film.hover('.play', 0);
})"""


@contextmanager
def browser(page=HERE / "BloodX.html", before_load=None):
    """Yields `call`, `js` and `frames` for BloodX.html loaded in a 1200×700 headless Chrome tab.

    `before_load` is a script to run in the page before its own scripts.
    """
    url = Path(page).resolve(strict=True).as_uri()
    # Chrome's debugging pipe reads fd 3 and writes fd 4. No server or port.
    with tempfile.TemporaryDirectory(prefix=".bloodx-chrome-", dir=".") as profile, subprocess.Popen([
        "sh", "-c", 'exec 3<&0 4>&1; exec "$@" </dev/null >/dev/null', "chrome",
        CHROME, "--headless", "--remote-debugging-pipe", "--disable-background-networking",
        "--no-first-run", "--disable-extensions", "--disable-renderer-backgrounding",
        "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
        "--mute-audio", "--user-data-dir=" + profile, "about:blank",
    ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as chrome:
        buf = bytearray()
        session = None
        seq = 0
        frames = []

        def send(method, **params):
            nonlocal seq
            seq += 1
            msg = dict(id=seq, method=method, params=params)
            if session:
                msg["sessionId"] = session
            chrome.stdin.write(json.dumps(msg).encode() + b"\0")
            chrome.stdin.flush()
            return seq

        def call(method, **params):
            target = send(method, **params)
            while True:
                while 0 not in buf:
                    more = chrome.stdout.read1(262144)
                    if not more:
                        raise RuntimeError("Chrome closed the debugging pipe")
                    buf.extend(more)
                end = buf.index(0)
                msg = json.loads(buf[:end])
                del buf[:end + 1]
                if msg.get("id") == target:
                    if "error" in msg:
                        raise RuntimeError(msg["error"])
                    return msg["result"]
                if msg.get("method") == "Page.screencastFrame":
                    frame = msg["params"]
                    send("Page.screencastFrameAck", sessionId=frame["sessionId"])
                    frames.append((frame["metadata"]["timestamp"], base64.b64decode(frame["data"])))
                if msg.get("method") == "Runtime.exceptionThrown":
                    raise RuntimeError(msg["params"]["exceptionDetails"])

        def js(expression):
            result = call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
            if "exceptionDetails" in result:
                raise RuntimeError(result["exceptionDetails"])
            return result["result"].get("value")

        try:
            tab = call("Target.createTarget", url="about:blank")["targetId"]
            session = call("Target.attachToTarget", targetId=tab, flatten=True)["sessionId"]
            call("Runtime.enable")
            call("Emulation.setDeviceMetricsOverride", width=1200, height=700, deviceScaleFactor=1, mobile=False)
            call("Page.enable")
            if before_load:
                call("Page.addScriptToEvaluateOnNewDocument", source=before_load)
            call("Page.navigate", url=url)
            for _ in range(100):
                if js("document.readyState === 'complete' && !!document.querySelector('.machine .play')"):
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("BloodX did not load")
            yield call, js, frames
        finally:
            chrome.terminate()
            chrome.wait(timeout=10)


def mount_excerpt():
    """The real `for` loop in machine.blood that mounts one Track per voice, dedented."""
    lines = (HERE / "sequencer" / "machine.blood").read_text(encoding="utf-8").splitlines()
    mount = next(i for i, line in enumerate(lines) if "v.mount(" in line)
    first = max(i for i in range(mount) if lines[i].lstrip().startswith("for "))
    indent = len(lines[first]) - len(lines[first].lstrip())
    return first + 1, [line[indent:] for line in lines[first:mount + 2]]


def film(story, seconds, page):
    """Plays `story` with real input events and returns the frames, film start and sound."""
    with browser(page, before_load=TAP) as (call, js, frames):
        js(FILM + "(%d, %s)" % mount_excerpt())
        js("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")

        def pause(at):
            js(f"new Promise(done => setTimeout(done, {max(0, (start + at - time.time()) * 1000):.0f}))")

        def mouse(kind, x, y):
            call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

        def tap(at, selector):
            x, y, renders, distance = js(f"film.target({json.dumps(selector)})")
            glide = min(.6, .2 + distance / 1800)
            pause(at - HOLD - .08 - glide)
            glide = max(.12, min(glide, start + at - HOLD - .04 - time.time()))
            js(f"film.aim({x}, {y}, {glide * 1000:.0f})")
            pause(at - HOLD)
            call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            mouse("mousePressed", x, y)
            pause(at)
            mouse("mouseReleased", x, y)
            if js("film.renders") <= renders:
                raise RuntimeError(f"Blood did not handle the press on {selector}")

        call("Page.startScreencast", format="jpeg", quality=92, maxWidth=1200, maxHeight=700, everyNthFrame=1)
        start = time.time()
        for at, action in story:
            if action.startswith("film."):
                pause(at)
                js(action)
            else:
                tap(at, action)
        pause(seconds)
        call("Page.stopScreencast")
        sound = js(EXPORT)
    return frames, start, sound


def record(out=Path("."), story=STORY, seconds=SECONDS, page=HERE / "BloodX.html"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    frames, start, sound = film(story, seconds, page)
    if len(frames) < 2:
        raise RuntimeError("No animation captured")

    # Line the sound up with the film: silence before the first sample, trimmed to the film's length.
    rate = sound["rate"]
    pcm = base64.b64decode(sound["data"])
    shift = round((sound["wall"] / 1000 - start) * rate) * 4
    total = round(seconds * rate) * 4
    pcm = (bytes(max(0, shift)) + pcm[max(0, -shift):])[:total].ljust(total, b"\0")
    audio = out / "bloodx-audio.s16"
    audio.write_bytes(pcm)
    print(f"{len(frames)} browser frames over {frames[-1][0] - frames[0][0]:.2f}s; "
          f"sound starts {shift / 4 / rate:+.3f}s, raw peak {20 * math.log10(sound['peak']):+.1f} dBFS")

    video = out / "bloodx-demo.mp4"
    with subprocess.Popen([
        FFMPEG, "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
        "-f", "s16le", "-ar", str(rate), "-ac", "2", "-i", str(audio),
        "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(video),
    ], stdin=subprocess.PIPE) as encoder:
        pos = 0
        for i in range(round(seconds * FPS)):
            while pos + 1 < len(frames) and frames[pos + 1][0] <= start + i / FPS:
                pos += 1
            encoder.stdin.write(frames[pos][1])
    audio.unlink()
    if encoder.returncode:
        raise RuntimeError("Video encoding failed")
    subprocess.run([
        FFMPEG, "-v", "error", "-y", "-i", str(video), "-filter_complex",
        "fps=12,scale=800:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle",
        "-loop", "0", str(out / "bloodx-demo.gif"),
    ], check=True)


if __name__ == "__main__":
    record(sys.argv[1] if len(sys.argv) > 1 else ".")
