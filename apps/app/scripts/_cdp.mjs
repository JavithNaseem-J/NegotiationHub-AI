import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';

export async function connectCdp({ debugPort = '9223', site, artifacts, captureReplyPosts = false }) {
  const debug = await (await fetch(`http://127.0.0.1:${debugPort}/json/version`)).json();
  const socket = new WebSocket(debug.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true });
    socket.addEventListener('error', reject, { once: true });
  });

  let sequence = 0;
  const pending = new Map();
  const subscriptions = new Map();
  const contexts = [];

  function call(method, params = {}, sessionId) {
    const id = ++sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`Chrome timed out on ${method}`));
      }, 45_000);
      pending.set(id, { method, resolve, reject, timer });
      socket.send(JSON.stringify({ id, method, params, sessionId }));
    });
  }

  socket.addEventListener('message', ({ data }) => {
    const { id, result, error, sessionId, method, params } = JSON.parse(data);
    if (id) {
      const job = pending.get(id);
      if (!job) return;
      pending.delete(id);
      clearTimeout(job.timer);
      if (error) job.reject(new Error(`${job.method}: ${error.message}`));
      else job.resolve(result);
    } else {
      subscriptions.get(sessionId)?.(method, params);
    }
  });

  async function page() {
    const { browserContextId } = await call('Target.createBrowserContext', { disposeOnDetach: true });
    contexts.push(browserContextId);
    const { targetId } = await call('Target.createTarget', { url: 'about:blank', browserContextId });
    const { sessionId } = await call('Target.attachToTarget', { targetId, flatten: true });
    const command = (method, params) => call(method, params, sessionId);
    const requests = new Map();
    const posts = [];
    const errors = [];
    const frames = [];
    let offline = false;

    subscriptions.set(sessionId, (method, params) => {
      if (method === 'Page.screencastFrame') {
        frames.push({ time: params.metadata.timestamp, data: params.data });
        void command('Page.screencastFrameAck', { sessionId: params.sessionId });
      }
      if (method === 'Runtime.exceptionThrown' || (method === 'Runtime.consoleAPICalled' && params.type === 'error')) {
        errors.push(method);
      }
      if (method === 'Network.requestWillBeSent') {
        const url = new URL(params.request.url);
        if (/(?:buy|vnd)_[A-Za-z0-9_-]{43}/.test(url.href)) errors.push('Credential in URL');
        if (!url.pathname.startsWith('/api/')) return;
        const headers = Object.keys(params.request.headers).map(name => name.toLowerCase());
        requests.set(params.requestId, {
          path: url.pathname.replace(/\/[0-9a-f-]{36}(?=\/|$)/g, '/:id'),
          method: params.request.method,
          owner: headers.includes('authorization'),
          vendor: headers.includes('x-vendor-seat-token'),
        });
        if (captureReplyPosts && url.pathname.endsWith('/reply') && params.request.method === 'POST') {
          const header = Object.entries(params.request.headers).find(([name]) => name.toLowerCase() === 'idempotency-key');
          posts.push({ key: header?.[1], body: params.request.postData });
        }
      }
      if (method === 'Network.responseReceived' && requests.has(params.requestId)) {
        requests.get(params.requestId).status = params.response.status;
      }
      if (method === 'Network.loadingFailed' && !params.canceled && !offline) errors.push(params.errorText);
    });

    for (const domain of ['Page', 'Runtime', 'Network']) await command(`${domain}.enable`);

    async function read(expression) {
      const reply = await command('Runtime.evaluate', { expression, returnByValue: true });
      assert.ok(!reply.exceptionDetails, 'Browser inspection failed');
      return reply.result.value;
    }

    async function wait(expression) {
      for (let iteration = 0; iteration < 260; iteration++) {
        if (await read(`Boolean(${expression})`)) return;
        await new Promise(resolve => setTimeout(resolve, 80));
      }
      throw new Error(`Browser condition did not arrive: ${expression}`);
    }

    async function reveal(selector) {
      const { root } = await command('DOM.getDocument');
      const { nodeId } = await command('DOM.querySelector', { nodeId: root.nodeId, selector });
      assert.ok(nodeId, selector);
      await command('DOM.scrollIntoViewIfNeeded', { nodeId });
      return nodeId;
    }

    async function click(selector) {
      const nodeId = await reveal(selector);
      const { model } = await command('DOM.getBoxModel', { nodeId });
      const [x1, y1, , , x2, y2] = model.content;
      const options = { x: (x1 + x2) / 2, y: (y1 + y2) / 2, button: 'left', clickCount: 1 };
      await command('Input.dispatchMouseEvent', { ...options, type: 'mousePressed' });
      await command('Input.dispatchMouseEvent', { ...options, type: 'mouseReleased' });
    }

    async function key(keyName, code, modifiers = 0, physical = keyName) {
      const options = { key: keyName, code: physical, windowsVirtualKeyCode: code, nativeVirtualKeyCode: code, modifiers };
      const text = keyName === 'Enter' ? '\r' : undefined;
      await command('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', ...options, text });
      await command('Input.dispatchKeyEvent', { type: 'keyUp', ...options });
    }

    async function fill(selector, text) {
      await command('DOM.focus', { nodeId: await reveal(selector) });
      await key('a', 65, 2, 'KeyA');
      await command('Input.insertText', { text });
    }

    return {
      command,
      read,
      wait,
      click,
      key,
      fill,
      posts,
      frames,
      requests,
      errors,
      reveal,
      context: browserContextId,
      navigate: url => command('Page.navigate', { url: `${site}${url}` }),
      async screenshot(name) {
        const { data } = await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
        await writeFile(new URL(`${name}.png`, artifacts), Buffer.from(data, 'base64'));
      },
      async viewport(width, height, theme = 'dark', motion = 'no-preference') {
        await command('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 });
        await command('Emulation.setEmulatedMedia', {
          features: [
            { name: 'prefers-color-scheme', value: theme },
            { name: 'prefers-reduced-motion', value: motion },
          ],
        });
        await wait(`innerWidth === ${width} && document.documentElement.dataset.theme === "${theme}"`);
        assert.equal(await read('document.documentElement.scrollWidth > document.documentElement.clientWidth'), false);
      },
      async network(disconnected) {
        offline = disconnected;
        await command('Network.emulateNetworkConditions', {
          offline: disconnected,
          latency: 0,
          downloadThroughput: -1,
          uploadThroughput: -1,
        });
      },
    };
  }

  async function close() {
    for (const browserContextId of contexts) await call('Target.disposeBrowserContext', { browserContextId });
    socket.close();
  }

  return { page, close };
}
