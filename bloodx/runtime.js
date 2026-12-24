// The BloodX browser runtime. It knows nothing about any app: it runs the Blood program once per
// event over WASI standard input/output, then patches #app to match the returned nodes. After
// the first render and every patch it dispatches `bloodx:render` on `document`, synchronously.
(() => {
  const base64 = 'BLOOD_WASM_BASE64';
  const module = new WebAssembly.Module(Uint8Array.from(atob(base64), c => c.charCodeAt(0)));
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();

  // Decodes written chunks together, so a character split across two writes survives.
  function text(chunks) {
    const bytes = new Uint8Array(chunks.reduce((length, chunk) => length + chunk.length, 0));
    let at = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, at);
      at += chunk.length;
    }
    return decoder.decode(bytes);
  }

  // Sends one request to a fresh instance and returns the parsed frame.
  function run(request) {
    const input = encoder.encode(JSON.stringify(request));
    let offset = 0;
    const output = [];
    const error = [];
    const exited = Symbol();

    // WASI Preview 1 passes a list of (pointer, length) pairs and a byte-count pointer.
    function transfer(iov, count, result, visit) {
      const memory = new DataView(instance.exports.memory.buffer);
      let total = 0;
      for (let i = 0; i < count; i++, iov += 8) {
        const start = memory.getUint32(iov, true);
        const length = memory.getUint32(iov + 4, true);
        total += visit(new Uint8Array(memory.buffer, start, length));
      }
      memory.setUint32(result, total, true);
      return 0;
    }

    const instance = new WebAssembly.Instance(module, {
      wasi_snapshot_preview1: {
        fd_read(fd, iov, count, result) {
          if (fd !== 0) return 8;
          return transfer(iov, count, result, buffer => {
            const chunk = input.subarray(offset, offset + buffer.length);
            buffer.set(chunk);
            offset += chunk.length;
            return chunk.length;
          });
        },
        fd_write(fd, iov, count, result) {
          if (fd !== 1 && fd !== 2) return 8;
          return transfer(iov, count, result, buffer => {
            (fd === 1 ? output : error).push(buffer.slice());
            return buffer.length;
          });
        },
        proc_exit(status) {
          if (status !== 0) throw new Error(text(error).trim() || `Blood exited with status ${status}`);
          throw exited;
        },
      },
    });
    try {
      instance.exports._start();
    } catch (cause) {
      if (cause !== exited) throw cause;
    }
    if (!output.length) throw new Error(text(error).trim() || 'Blood returned no response');
    return JSON.parse(text(output));
  }

  const app = document.getElementById('app');
  const identity = new WeakMap(); // DOM node -> its identity among its siblings
  const rendered = new WeakMap(); // element -> the attributes the last patch gave it
  const handlers = new WeakMap(); // element -> { event type: handler }
  const listening = new Set();
  let state = {};

  function render(event) {
    const frame = run({ state, event });
    state = frame.state;
    const focused = document.activeElement;
    const children = frame.nodes.map(() => []);
    const top = [];
    frame.nodes.forEach((node, index) => (node.parent < 0 ? top : children[node.parent]).push(index));
    patch(app, top, frame.nodes, children);
    if (focused && focused !== document.activeElement && focused.isConnected) focused.focus({ preventScroll: true });
    document.dispatchEvent(new CustomEvent('bloodx:render'));
  }

  // Makes `parent`'s children match `indices`. A keyed node keeps its DOM node wherever it
  // moves; an unkeyed one keeps it while its position and tag stay the same. Nodes added by
  // other scripts are left where they are.
  function patch(parent, indices, nodes, children) {
    const old = new Map();
    for (const child of parent.childNodes) if (identity.has(child)) old.set(identity.get(child), child);
    let cursor = parent.firstChild;
    indices.forEach((index, position) => {
      while (cursor && !identity.has(cursor)) cursor = cursor.nextSibling;
      const node = nodes[index];
      const id = node.key ? `${node.tag}#${node.key}` : `${node.tag}@${position}`;
      let dom = old.get(id);
      old.delete(id);
      if (!dom) {
        dom = node.tag ? document.createElement(node.tag) : document.createTextNode('');
        identity.set(dom, id);
      }
      if (dom === cursor) cursor = cursor.nextSibling;
      else parent.insertBefore(dom, cursor);
      if (!node.tag) {
        if (dom.data !== node.text) dom.data = node.text;
        return;
      }
      update(dom, node);
      patch(dom, children[index], nodes, children);
    });
    for (const dom of old.values()) dom.remove();
  }

  // Applies attribute changes since the last patch, so attributes set by other scripts survive.
  function update(element, node) {
    const before = rendered.get(element) ?? {};
    const after = Object.fromEntries(node.attrs.map(attr => [attr.name, attr.value]));
    for (const name of Object.keys(before)) if (!(name in after)) element.removeAttribute(name);
    for (const [name, value] of Object.entries(after)) if (before[name] !== value) element.setAttribute(name, value);
    rendered.set(element, after);
    handlers.set(element, Object.fromEntries(node.on.map(bind => [bind.event, bind.handler])));
    node.on.forEach(bind => listen(bind.event));
  }

  // One listener per event type on #app finds the nearest bound element and renders its handler.
  // It listens while capturing, so events that do not bubble, such as focus, are delegated too.
  function listen(type) {
    if (listening.has(type)) return;
    listening.add(type);
    app.addEventListener(type, event => {
      for (let element = event.target; element && element !== app; element = element.parentNode) {
        const handler = handlers.get(element)?.[type];
        if (handler) return render(handler);
      }
    }, true);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => render(null));
  else render(null);
})();
