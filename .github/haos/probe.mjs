// Only the guest forwarded by boot.sh. Never log response bodies, session URLs
// or raw exceptions (including fetch errors, which may contain a request URL).
import { randomBytes } from 'node:crypto';
import { setTimeout as sleep } from 'node:timers/promises';

const origin = 'http://127.0.0.1:18080';
const client_id = origin + '/';
const owner = 'haosprobe';
const apps = {
  pleje: { repo: 'bryggers/pleje-homeassistant', slug: '58ade7f9_pleje', page: 'faellig' },
  styr: { repo: 'sty-re/styr-homeassistant', slug: 'caed59fb_styr', page: 'heute' },
};

class Failure extends Error {}

async function until(seconds, description, check) {
  console.log(description);
  const end = Date.now() + seconds * 1000;
  let attempts = 0;
  do {
    if (++attempts % 12 === 0) console.log('Still waiting for ' + description);
    process.kill(Number(process.argv[2]), 0); // Detect an early QEMU exit.
    const result = await check();
    if (result) return result;
    await sleep(5000);
  } while (Date.now() < end);
  throw new Failure('Timed out waiting for ' + description);
}

async function onboard() {
  // During first boot the landing page can answer before Core is installed.
  await until(300, 'HTTP on the guest', async () => {
    try {
      const res = await fetch(client_id, {
        signal: AbortSignal.timeout(5000), redirect: 'manual',
      });
      console.log('Guest HTTP ' + res.status);
      await res.body?.cancel();
      return true;
    } catch {
      return false;
    }
  });

  let previous;
  await until(900, 'Home Assistant Core onboarding', async () => {
    let status = 'not reachable';
    try {
      const res = await fetch(origin + '/api/onboarding', {
        signal: AbortSignal.timeout(8000), redirect: 'manual',
      });
      status = 'HTTP ' + res.status;
      const steps = await res.json();
      if (res.ok && Array.isArray(steps) && steps.some(s => s.step === 'user' && !s.done)) {
        return true;
      }
      status += ' without a pending user step';
    } catch {
      // The landing page can return HTML and the handover to Core can briefly interrupt HTTP.
    }
    if (status !== previous) console.log('Onboarding ' + status);
    previous = status;
    return false;
  });

  async function post(path, body, token) {
    console.log('POST ' + path);
    const headers = {};
    if (token) headers.Authorization = 'Bearer ' + token;
    if (!(body instanceof URLSearchParams)) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    const res = await fetch(origin + path, {
      method: 'POST', headers, body, redirect: 'error', signal: AbortSignal.timeout(90000),
    });
    if (!res.ok) throw new Failure('Onboarding HTTP ' + res.status);
    return res.json();
  }

  const user = await post('/api/onboarding/users', {
    client_id, name: owner, username: owner, language: 'en',
    password: randomBytes(32).toString('base64url'),
  });
  const token = await post('/auth/token', new URLSearchParams({
    grant_type: 'authorization_code', client_id, code: user.auth_code,
  }));
  await post('/api/onboarding/core_config', {}, token.access_token);
  await post('/api/onboarding/analytics', {}, token.access_token);
  await post('/api/onboarding/integration', { client_id, redirect_uri: client_id }, token.access_token);
  return token.access_token;
}

// Use the same WebSocket commands as the app store. One request at a time.
async function connect(access_token) {
  const ws = new WebSocket('ws://127.0.0.1:18080/api/websocket');
  function receive(message, seconds = 30) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Failure('WebSocket timeout')), seconds * 1000);
      ws.onerror = ws.onclose = () => {
        clearTimeout(timer);
        reject(new Failure('Home Assistant disconnected'));
      };
      ws.onmessage = event => {
        clearTimeout(timer);
        try {
          resolve(JSON.parse(event.data));
        } catch {
          reject(new Failure('Invalid WebSocket response'));
        }
      };
      if (message) ws.send(JSON.stringify(message));
    });
  }

  if ((await receive()).type !== 'auth_required' ||
      (await receive({ type: 'auth', access_token })).type !== 'auth_ok') {
    throw new Failure('Home Assistant authentication failed');
  }
  let id = 0;
  return async command => {
    const reply = await receive({ id: ++id, ...command }, 360);
    if (reply.id !== id || !reply.success) {
      throw new Failure('Command failed: ' + (command.endpoint ?? command.type));
    }
    return reply.result;
  };
}

async function openPage({ slug, page }, url, session) {
  if (!/^\/api\/hassio_ingress\/[\w-]+\/$/.test(url) || !session) {
    throw new Failure('Missing Ingress URL or session');
  }
  const root = origin + url;
  let lastStatus;
  await until(150, 'Ingress page for ' + slug, async () => {
    let target = root;
    for (let hop = 0; hop < 5; hop++) {
      const res = await fetch(target, {
        headers: { Cookie: 'ingress_session=' + session, Accept: 'text/html' },
        redirect: 'manual', signal: AbortSignal.timeout(15000),
      });
      if (res.status !== lastStatus) console.log('Ingress HTTP ' + res.status);
      lastStatus = res.status;
      if (res.status >= 500) return false; // PostgreSQL may still be starting.
      if (res.status >= 300 && res.status < 400) {
        target = new URL(res.headers.get('location'), target).href;
        if (!target.startsWith(root)) throw new Failure('Redirect outside Ingress');
        continue;
      }
      const html = await res.text();
      if (res.status !== 200 || !res.headers.get('content-type')?.includes('text/html') ||
          target !== root + page || !html.includes(owner) || !html.toLowerCase().includes(slug.split('_')[1])) {
        throw new Failure('Expected the signed-in app home page');
      }
      return true;
    }
    throw new Failure('Too many Ingress redirects');
  });
}

function version(value) {
  return /^[\d.]+$/.test(value) ? value : 'unknown';
}

async function main() {
  const names = process.env.APPS === 'both' ? Object.keys(apps) : [process.env.APPS];
  const call = await connect(await onboard());
  const api = (endpoint, method = 'get', data = {}) =>
    call({ type: 'supervisor/api', endpoint, method, data, timeout: 330 });
  const info = await until(180, 'Supervisor running', async () => {
    const system = await api('/info');
    return system.state === 'running' && system;
  });
  console.log('OS', version(info.hassos), 'Core', version(info.homeassistant),
              'Supervisor', version(info.supervisor));

  for (const name of names) {
    const app = apps[name];
    const { repo, slug } = app;
    console.log('Adding ' + repo);
    await api('/store/repositories', 'post', { repository: 'https://github.com/' + repo });
    console.log('Installing ' + slug);
    await api('/addons/' + slug + '/install', 'post');
    console.log('Starting ' + slug);
    await api('/addons/' + slug + '/start', 'post');
    const running = await until(90, slug + ' started', async () => {
      const result = await call({ type: 'supervisor/ingress/info', slug });
      return result.state === 'started' && result;
    });
    const { session } = await call({ type: 'supervisor/ingress/session', slug });
    await openPage(app, running.ingress_url, session);
    console.log(name, version(running.version), 'opened via Ingress as the test owner');
  }
}

try {
  await main();
  process.exit(0);
} catch (error) {
  console.error(error instanceof Failure ? error.message : 'Probe failed: ' + error.name);
  process.exit(1);
}
