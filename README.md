# BloodX

BloodX is a small browser UI framework for Blood 0.0.21. Each component has typed messages and local state.
Try it in the BX-16 drum machine: edit a beat, then move a track while it plays. Its pattern and mute state follow its key.

## Try it

Open `BloodX.html` in a modern browser. It runs offline, with no server or installation.

- **Play** starts the loop. **Stop** silences it. Playback starts at step one each time.
- **−** and **+** change the tempo by 5 BPM, between 60 and 200.
- Press a pad to toggle that step. Press a track's name to mute or unmute it.
- **↑** and **↓** move a track. Its pattern and mute move with it.
- **Add Clap** fills the fourth and final slot.

## Start with four tracks

The starting tracks are one line in `sequencer/machine.blood`:

```diff
     fn init(p: Self) -> sequencer.MachineState {
-        sequencer.MachineState { playing: false, bpm: 120, voices: [.Kick, .Snare, .Hat] }
+        sequencer.MachineState { playing: false, bpm: 120, voices: [.Kick, .Snare, .Hat, .Clap] }
     }
```

Rebuild to see all four tracks on startup. Restore the three-track default before running the supplied tests or recording: both exercise adding Clap.

## Write a component

A component is a props type that implements `bloodx.Component<S, M>`. `S` is its state and `M` its messages; both derive `std.Json`.

```blood
namespace hello

@derive(Copy)
pub struct Counter {}

@derive(Copy, Eq, Show, std.Json)
pub enum CounterMsg {
    Add,
}

impl bloodx.Component<u64, hello.CounterMsg> for hello.Counter {
    fn init(p: Self) -> u64 { 0 }

    fn update(p: Self, mut count: u64, msg: hello.CounterMsg) {
        match msg { .Add => count = count + 1 }
    }

    fn view(p: Self, count: u64, mut v: bloodx.View<hello.CounterMsg>) {
        v.el("button", "add") { v =>
            v.on("click", hello.CounterMsg.Add)
            v.text("Clicks: ${count}")
        }
    }
}

pub fn main() -> u8 needs { std.sys.Stdio } {
    bloodx.serve(hello.Counter {})
}
```

Inside `view`:

| Call | What it does |
| --- | --- |
| `v.el(tag, class) { v => … }` | Opens an element (`class` may be `""`) and fills it. |
| `v.text(s)` | Adds a text node. |
| `v.attr(name, value)`, `v.flag(name, on)` | Sets an attribute, or a boolean one such as `disabled`, on the open element. |
| `v.key(k)` | Keys the open element among its siblings. |
| `v.on(event, msg)` | Sends `msg` to this component when `event` fires on the open element. |
| `v.handler(msg)`, `v.on_handler(event, h)` | Passes a message down as a prop, and binds it in the child. |
| `v.mount(key, props)` | Mounts a child component. |

Tests run without a browser. `bloodx.render(root, request)?` returns a `Frame`, and `bloodx.fire(root, frame, node, "click")?` returns the next one. Read a frame with `f.all(class)`, `f.under(node, class)`, `f.attr(node, name)` and `f.text(node)`:

```blood
test "a click adds one" {
    let f = bloodx.render(hello.Counter {}, bloodx.Request {})?
    let f = bloodx.fire(hello.Counter {}, f, f.all("add")[0], "click")?
    assert f.text(f.all("add")[0]) == "Clicks: 1"
}
```

`bloodx/example_tests.blood` has a keyed list whose items remove themselves through a handler from their parent.

## Keys

- A mounted child's state and events follow its path, such as `/kick`, not its position.
- Keys must be unique among the children of one component. A repeated key fails the render.
- Any text can be a key. `/` and `%` are escaped in the path, so a key `a/b` never meets the child `b` of `a`.
- The key also keys the child's first element in the DOM. An empty key leaves it matched by position.
- State is matched by path, not by component type. If you put a different component under an old key, its saved state either fails to decode, which fails the render, or carries over if the JSON happens to fit. Use a new key instead.

## Reuse it in another app

1. Make a package beside `bloodx/`, for example `hello/package.blood`:

   ```blood
   Package {
       name: "hello"
       entry: "hello.main"
       caps: [.Stdio]
       deps: [Dep { name: "bloodx", source: .Path { path: "../bloodx" } }]
   }
   ```

2. Add `"hello"` to `members` in `workspace.blood`, and put the component and `main` above in `hello/hello.blood`.
3. Bundle it from this folder, with the WASI variables from the next section:

   ```sh
   python3 -c 'import build; build.bundle("hello", "Hello.html", "Hello")'
   ```

   To include local files, pass `styles=["style.css"]` or `scripts=["app.js"]` to `bundle`. Your scripts run after the runtime. `document` gets a `bloodx:render` event after every patch, which is how `audio.js` reads the machine.

## Build and test

You need Blood 0.0.21 on `PATH` and Python 3. Run `blood pkg fetch` once with network access to cache `verify`, the test-only dependency pinned in `package.lock`. After that, you can work offline:

```sh
export BLOOD_OFFLINE=1
blood test
blood check
blood lint
```

`sequencer/machine_tests.blood` uses `verify` to explore every track order before and after adding Clap, with Kick's second pad and mute each on or off. It requires `Proved` and replays every modeled transition against real BloodX frames, checking row keys, order, second pads and mutes. This covers that finite model, not every pattern or the browser DOM.

The tempo function uses `requires` and `ensures` to check the 60–200 BPM range at runtime. A native test uses a scoped task and a channel mailbox to deliver a pad click captured before a move. The browser stays single-threaded.

The browser build uses Clang and the linker from [WASI SDK 35](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-35). Replace the sample paths with the installed paths.

```sh
BLOOD_CC=/path/to/wasi-sdk-35.0/bin/clang BLOOD_WASM_LD=/path/to/wasi-sdk-35.0/bin/wasm-ld python3 build.py
```

This writes `sequencer/engine.wasm` and `BloodX.html`. Set the two variables only for the bundle: if they are exported, `blood test` tries to build its native tests with the WASI Clang and refuses them.

Run `python3 check_browser.py` to exercise the bundled page offline in Chrome. It checks that moving a track preserves the actual DOM nodes, focus and edits. It also checks the Play and Stop names, Clap audio, touch input and recovery after a failed render. Rebuild the page first if you changed the source.

To see one frame without a browser, build natively and pipe a request in:

```sh
cd sequencer && blood build -o ../bx && printf '{"state":{},"event":null}' | ../bx
```

## Record a demo

```sh
python3 record.py [output-folder]
```

This clicks through `BloodX.html` in headless Chrome, captures its sound, and writes `bloodx-demo.mp4` and `bloodx-demo.gif`. It finds Chrome through `CHROME`, `google-chrome` or `chromium` on `PATH`, or the macOS app, and ffmpeg through `FFMPEG`, `PATH` or `./media-bin/ffmpeg`.

## What runs where

- **Blood, as WebAssembly:** all app state, `update`, `view`, routing each event to its component, and the frame of nodes.
- **`bloodx/runtime.js`:** runs the program once per event over WASI standard input and output, patches `#app` to match the frame, delegates events, and holds the state between events. It knows nothing about the app.
- **`sequencer/audio.js`:** after each render, reads the machine from the DOM and plays it with Web Audio. It also lights the playhead and draws the scope.

## Limitations

- Events carry fixed, typed messages chosen when the view was rendered. There is no event payload: no input or form values, keys or pointer positions.
- Every event runs the program again and rebuilds the whole tree. That suits small interfaces.
- A request with saved state or an event message that doesn't decode, or a key mounted twice, fails with a `bloodx: …` message on standard error and a nonzero exit. In the browser the runtime throws that message, so it shows in the console and the page keeps its last frame.
- An event for a component that is no longer mounted is dropped.
- Keys set with `v.key`, and keys of a child's other top-level elements, aren't checked. Two siblings with the same tag and key can leave a stray element in the DOM.
- A request is at most 16 MiB.
