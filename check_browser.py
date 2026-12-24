"""Exercise the shipped BloodX page with Chrome offline, through the real DOM and WASI runtime."""
import json
from record import browser, EXPORT, HERE, TAP

with browser(before_load=TAP) as (call, js, _):
    call("Network.enable")
    call("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=0, uploadThroughput=0)
    call("Page.navigate", url="about:blank")
    call("Page.navigate", url=(HERE / "BloodX.html").as_uri())
    js("""new Promise((resolve, reject) => {
      const until = performance.now() + 4000;
      function ready() {
        if (document.querySelectorAll('.pad').length === 48) return resolve(true);
        if (performance.now() >= until) return reject(new Error('Offline startup failed'));
        requestAnimationFrame(ready);
      }
      ready();
    })""")
    result = js("""(async () => {
      const one = selector => document.querySelector(selector);
      const all = selector => [...document.querySelectorAll(selector)];
      const order = () => all('.track').map(row => row.dataset.voice).join(' ');
      const isOn = node => node.getAttribute('aria-pressed') === 'true';
      const assert = (ok, label) => { if (!ok) throw Error(label); };
      const row = one('[data-voice=kick]');
      const pad = row.querySelector('.pad:nth-child(2)');
      const mute = row.querySelector('.mute');
      const scope = one('.scope');
      let renders = 0;
      document.addEventListener('bloodx:render', () => renders++);
      assert(!isOn(pad) && !isOn(mute), 'initial pattern');
      pad.click();
      mute.click();
      pad.focus();
      row.querySelector('.down').click();
      assert(order() === 'snare kick hat', 'row moved');
      assert(row === all('.track')[1] && pad === all('.track')[1].querySelector('.pad:nth-child(2)'), 'lost DOM identity');
      assert(isOn(pad) && isOn(mute) && document.activeElement === pad, 'lost state or focus');
      pad.click();
      assert(!isOn(pad) && isOn(mute), 'stale handler');
      one('.add').click();
      assert(one('.add').disabled && order() === 'snare kick hat clap', 'fourth track');
      one('.add').click();
      assert(renders === 5 && all('.pad').length === 64, 'render count or disabled add');
      const original = one('.bpm').textContent;
      one('.faster').click();
      assert(+one('.bpm').textContent === +original + 5, 'faster');
      one('.slower').click();
      assert(one('.bpm').textContent === original && scope === one('.scope'), 'tempo or canvas');
      assert(!performance.getEntriesByType('resource').some(entry => /^https?:/.test(entry.name)), 'network access');
      return { order: order(), pads: all('.pad').length, renders, offline: true, focus: true, identity: true };
    })()""")
    print(json.dumps(result))
    for selector in ['[data-voice=hat] .mute', '[data-voice=snare] .mute']:
        js(f"document.querySelector('{selector}').click()")
    assert js("[...document.querySelectorAll('.track[data-muted=false]')].map(row => row.dataset.voice)") == ["clap"]
    def transport_name():
        root = call("DOM.getDocument")["root"]["nodeId"]
        button = call("DOM.querySelector", nodeId=root, selector=".play")["nodeId"]
        node = call("Accessibility.getPartialAXTree", nodeId=button, fetchRelatives=False)["nodes"][0]
        return node["name"]["value"].lower()

    assert transport_name() == "play"
    x, y = js("(() => {const r = document.querySelector('.play').getBoundingClientRect(); return [r.x+r.width/2, r.y+r.height/2]})()")
    for kind in ["mousePressed", "mouseReleased"]:
        call("Input.dispatchMouseEvent", type=kind, button="left", clickCount=1, x=x, y=y)
    assert transport_name() == "stop"
    js("new Promise(resolve => setTimeout(resolve, 2500))")
    peak = js(EXPORT + ".then(({peak}) => peak)")
    assert 0.01 < peak < 1.0, f"solo clap output level {peak}"
    print(f"PASS: isolated clap reaches speaker bus, peak {peak:.3f}")
    js("document.querySelector('.play').click()")
    assert transport_name() == "play"
    print("PASS: accessible transport name follows Play, Stop, Play")
    call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
    call("Emulation.setTouchEmulationEnabled", enabled=True)
    x, y = js("""(async () => {
      const pad = document.querySelector('[data-voice=kick] .pad:nth-child(2)');
      pad.scrollIntoView({block:'center', behavior:'instant'});
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      const r = pad.getBoundingClientRect();
      if (document.documentElement.scrollWidth > 390) throw Error('mobile overflow');
      return [r.x + r.width / 2, r.y + r.height / 2];
    })()""")
    call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[dict(x=x, y=y)])
    call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    assert js("""new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() =>
        done(document.querySelector('[data-voice=kick] .pad:nth-child(2)').getAttribute('aria-pressed') === 'true'))))"""), "touch did not toggle the moved track"
    print("PASS: touch edit on reordered row at 390x844")
    geometry = js("""(() => {
      const add = document.querySelector('.add').getBoundingClientRect();
      const pad = document.querySelector('.track:last-child .pad:last-child').getBoundingClientRect();
      return {height:document.documentElement.scrollHeight, gap:add.height ? add.top-pad.bottom : null, width:document.documentElement.scrollWidth};
    })()""")
    print("Mobile fourth row:", geometry)
    assert geometry["gap"] is None or geometry["gap"] >= 0, "disabled add overlaps last pad"
    error = js("""(() => {
      const stringify = JSON.stringify;
      const kick = document.querySelector('[data-voice=kick] .pad:nth-child(2)');
      let error;
      window.addEventListener('error', event => { error = event.message; event.preventDefault(); }, {once:true});
      JSON.stringify = value => stringify({...value, state:{...value.state, '/kick':'invalid'}});
      try { kick.click(); } finally { JSON.stringify = stringify; }
      if (kick.getAttribute('aria-pressed') !== 'true') throw Error('failed render committed');
      kick.click();
      if (kick.getAttribute('aria-pressed') !== 'false') throw Error('next valid click was lost');
      return error;
    })()""")
    assert error and "saved state" in error and "/kick" in error, error
    print("PASS: rejected bad state, recovered on next input:", error)
