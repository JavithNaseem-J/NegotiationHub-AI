import assert from 'node:assert/strict';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { connectCdp } from './_cdp.mjs';

const api = 'http://127.0.0.1:8000/api/v1';
const site = 'http://127.0.0.1:5173';
const artifacts = new URL('../../../review/f4/', import.meta.url);
await mkdir(artifacts, { recursive: true });
const cdp = await connectCdp({ site, artifacts, captureReplyPosts: true });
const { page } = cdp;

const generate = (prefix) => `${prefix}_${randomBytes(32).toString('base64url')}`;
const pause = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const buyerHeader = token => ({ Authorization: `Bearer ${token}` });
const vendorHeader = token => ({ 'X-Vendor-Seat-Token': token });
const status = (view, text) => view.wait(`document.querySelector('.vendor-session strong')?.textContent === ${JSON.stringify(text)}`);

async function fixture() {
  const buyerToken = generate('buy');
  const vendorToken = generate('vnd');
  const headers = { ...buyerHeader(buyerToken), 'Content-Type': 'application/json', 'Idempotency-Key': randomUUID() };
  const create = await fetch(`${api}/rfqs/demo`, {
    method: 'POST', headers, body: JSON.stringify({ scenarioKey: 'ergonomic-chairs', includeLiveHuman: true }),
  });
  assert.equal(create.status, 201);
  const { id, liveSeatThreadId: seat } = await create.json();
  const invitation = await fetch(`${api}/rfqs/${id}/vendor-seats/${seat}/invitation`, {
    method: 'POST', headers, body: JSON.stringify({ expectedVersion: 0, tokenDigest: createHash('sha256').update(vendorToken).digest('hex') }),
  });
  assert.equal(invitation.status, 200);
  const invitationData = await invitation.json();
  assert.deepEqual(Object.keys(invitationData).sort(), ['expiresAt', 'seatId', 'version']);
  return { id, seat, buyerToken, vendorToken };
}
async function readSeat({ seat, vendorToken }) {
  const response = await fetch(`${api}/vendor-seats/${seat}`, { headers: vendorHeader(vendorToken) });
  assert.equal(response.status, 200);
  return response.json();
}
async function openBuyer(browser, { id, buyerToken }) {
  await browser.navigate(`/?rfq=${id}`);
  await browser.wait("document.querySelector('#buyer-token')");
  await browser.fill('#buyer-token', buyerToken);
  await browser.click('.access-card button');
  await browser.wait("document.querySelector('.mission-wiring')");
}
async function enterVendor(browser, token) {
  await browser.wait("document.querySelector('#vendor-token[type=password]')");
  await browser.fill('#vendor-token', token);
  await browser.click('.vendor-entry-card button');
}
async function enterTerms(browser, price, days, message) {
  await browser.fill('#vendor-price', price);
  await browser.fill('#vendor-days', days);
  await browser.command('DOM.focus', { nodeId: await browser.reveal('#vendor-payment') });
  await browser.key('End', 35);
  await browser.key('ArrowUp', 38);
  await browser.key('ArrowUp', 38);
  await browser.key('Enter', 13);
  assert.equal(await browser.read("document.querySelector('#vendor-payment').value"), 'NET_30');
  await browser.fill('#vendor-message', message);
}

function saveMovie(frames) {
  const ffmpeg = process.env.F4_FFMPEG;
  assert.ok(ffmpeg, 'Set F4_FFMPEG to an ffmpeg build with MJPEG decoding and VP9 encoding');
  const usable = frames.filter(frame => Number.isFinite(frame.time));
  assert.ok(usable.length >= 5);
  const duration = Math.max(1, usable.at(-1).time - usable[0].time) + 1.5;
  let frame = 0;
  const images = Array.from({ length: Math.ceil(duration * 24) }, (_, index) => {
    while (usable[frame + 1]?.time <= usable[0].time + index / 24) frame++;
    return Buffer.from(usable[frame].data, 'base64');
  });
  const result = spawnSync(ffmpeg, ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', '24', '-vcodec', 'mjpeg',
    '-i', 'pipe:0', '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuv420p', fileURLToPath(new URL('buyer-vendor.webm', artifacts))],
  { input: Buffer.concat(images) });
  assert.equal(result.status, 0, result.stderr?.toString());
  return Number(duration.toFixed(2));
}

try {
  const buyer = await page();
  const vendor = await page();
  assert.notEqual(buyer.context, vendor.context);
  const main = await fixture();
  await openBuyer(buyer, main);
  await vendor.navigate(`/vendor-seat/${main.seat}?ignored=1#ignored`);
  await enterVendor(vendor, generate('vnd'));
  await vendor.wait("document.querySelector('[role=alert]')?.textContent.includes('expired, revoked')");
  assert.equal(await vendor.read("document.querySelector('.vendor-summary') === null"), true);
  await enterVendor(vendor, main.vendorToken);
  await status(vendor, 'Waiting for buyer counteroffer');
  await buyer.click('.mission-workbar button:last-child');
  await status(vendor, 'Your turn');
  const first = await readSeat(main);
  const keys = Object.keys(first).sort();
  assert.deepEqual(keys, ['buyerOffer', 'itemName', 'quantity', 'round', 'seatId', 'status', 'transcript', 'turnDeadlineAt', 'turnRef', 'vendorName']);
  assert.deepEqual(Object.keys(first.buyerOffer).sort(), ['deliveryDays', 'paymentTerms', 'unitPrice']);
  assert.deepEqual(Object.keys(first.transcript[0]).sort(), ['action', 'actor', 'message', 'offer', 'outcome', 'round']);
  const firstDeadline = first.turnDeadlineAt;
  await vendor.viewport(1440, 900);
  await vendor.screenshot('desktop-vendor-seat');
  await vendor.viewport(390, 844);
  await vendor.screenshot('mobile-vendor-seat');
  await vendor.viewport(768, 1024, 'light', 'reduce');
  assert.equal(await vendor.read("matchMedia('(prefers-reduced-motion: reduce)').matches && document.getAnimations().length === 0"), true);
  await vendor.screenshot('light-vendor-seat');
  await vendor.viewport(1440, 900);
  await vendor.command('Page.bringToFront');
  await vendor.command('Page.startScreencast', { format: 'jpeg', quality: 75, maxWidth: 1280, maxHeight: 800, everyNthFrame: 1 });
  await pause(800);
  await enterTerms(vendor, '176', '10', 'We can deliver this shipment in ten days.');
  await pause(1000);
  await vendor.click('.vendor-offer button[type=submit]');
  await vendor.wait("document.querySelector('.vendor-summary h2 + p')?.textContent.includes('Round 2')");
  await buyer.wait("[...document.querySelectorAll('.mission-lane')].some(lane => lane.textContent.includes('Live Partner Seat') && lane.textContent.includes('$176.00'))");
  const second = await readSeat(main);
  assert.notEqual(second.turnRef, first.turnRef);
  assert.ok(Date.parse(second.turnDeadlineAt) > Date.parse(firstDeadline));
  assert.ok(second.transcript.some(entry => entry.actor === 'VENDOR' && entry.offer?.unitPrice === 176));
  await pause(1600);
  const request = vendor.posts[0];
  assert.ok(request?.key && request.body);
  const retryHeaders = { ...vendorHeader(main.vendorToken), 'Idempotency-Key': request.key, 'Content-Type': 'application/json' };
  const reply = body => fetch(`${api}/vendor-seats/${main.seat}/reply`, { method: 'POST', headers: retryHeaders, body });
  const replay = await reply(request.body);
  assert.equal(replay.status, 200);
  assert.equal((await replay.json()).turnRef, second.turnRef);
  assert.equal((await reply(JSON.stringify({ ...JSON.parse(request.body), unitPrice: 175 }))).status, 422);
  retryHeaders['Idempotency-Key'] = randomUUID();
  assert.equal((await reply(request.body)).status, 409);
  await enterTerms(vendor, '160', '8', 'We can meet the published price.');
  await vendor.network(true);
  await vendor.wait("document.querySelector('.vendor-session p')?.textContent.includes('Connection lost')");
  assert.equal(await vendor.read("document.querySelector('.vendor-offer fieldset').disabled"), true);
  await vendor.network(false);
  await vendor.wait("!document.querySelector('.vendor-offer fieldset').disabled");
  assert.equal(await vendor.read("document.querySelector('#vendor-message').value"), 'We can meet the published price.');
  await pause(1000);
  await vendor.click('.vendor-offer button[type=submit]');
  await status(vendor, 'Terms agreed');
  await vendor.command('Page.stopScreencast');
  const terminal = await readSeat(main);
  assert.equal(terminal.transcript.filter(entry => entry.actor === 'VENDOR').length, 2);
  await buyer.wait("[...document.querySelectorAll('.mission-lane')].some(lane => lane.textContent.includes('Live Partner Seat') && lane.textContent.includes('Converged'))");
  await buyer.reveal('.mission-lanes');
  await buyer.screenshot('buyer-mission-control');
  await vendor.command('Page.reload');
  await vendor.wait("document.querySelector('#vendor-token')");
  assert.equal(await vendor.read("document.querySelector('.vendor-transcript') === null"), true);
  await enterVendor(vendor, main.vendorToken);
  await status(vendor, 'Terms agreed');

  const walk = await fixture();
  const cross = await fetch(`${api}/vendor-seats/${walk.seat}`, { headers: vendorHeader(main.vendorToken) });
  assert.equal(cross.status, 403);
  await openBuyer(buyer, walk);
  await buyer.click('.mission-workbar button:last-child');
  await vendor.navigate(`/vendor-seat/${walk.seat}`);
  await enterVendor(vendor, walk.vendorToken);
  await status(vendor, 'Your turn');
  await vendor.click('.vendor-offer button[type=button]');
  await vendor.wait("document.querySelector('dialog[open]')");
  assert.equal(await vendor.read('document.activeElement.textContent'), 'Keep editing');
  await vendor.key('Tab', 9);
  assert.equal(await vendor.read('document.activeElement.textContent'), 'Confirm walk away');
  await vendor.key('Enter', 13);
  await status(vendor, 'You walked away');

  const timeout = await fixture();
  await openBuyer(buyer, timeout);
  // Use the buyer's normal rotation control and validate revocation in the open vendor view.
  await vendor.navigate(`/vendor-seat/${timeout.seat}`);
  await enterVendor(vendor, timeout.vendorToken);
  await status(vendor, 'Waiting for buyer counteroffer');
  await buyer.click('.issue-invitation');
  await buyer.wait("document.querySelector('#vendor-credential[type=password]')");
  await vendor.wait("document.querySelector('[role=alert]')?.textContent.includes('expired, revoked')");
  const rotateBack = await fetch(`${api}/rfqs/${timeout.id}/vendor-seats/${timeout.seat}/invitation`, {
    method: 'POST', headers: { ...buyerHeader(timeout.buyerToken), 'Content-Type': 'application/json' },
    body: JSON.stringify({ expectedVersion: 2, tokenDigest: createHash('sha256').update(timeout.vendorToken).digest('hex') }),
  });
  assert.equal(rotateBack.status, 200);
  await enterVendor(vendor, timeout.vendorToken);
  await status(vendor, 'Waiting for buyer counteroffer');
  await buyer.click('.mission-workbar button:last-child');
  await status(vendor, 'Your turn');
  const expires = Date.parse((await readSeat(timeout)).turnDeadlineAt);
  await vendor.command('Page.setWebLifecycleState', { state: 'frozen' });
  await pause(Math.max(0, expires - Date.now()) + 100);
  await vendor.command('Page.setWebLifecycleState', { state: 'active' });
  await vendor.command('Page.bringToFront');
  try {
    await status(vendor, 'Turn expired');
  } catch (error) {
    const browser = await vendor.read(`({ visibility: document.visibilityState,
      status: document.querySelector('.vendor-session strong')?.textContent,
      offline: !navigator.onLine })`);
    console.error(JSON.stringify({ browser, apiStatus: (await readSeat(timeout)).status,
      recentRequests: [...vendor.requests.values()].slice(-4) }));
    throw error;
  }
  assert.equal((await readSeat(timeout)).status, 'TimedOut');
  assert.equal(await vendor.read("document.querySelector('.vendor-offer fieldset').disabled"), true);
  assert.equal(await vendor.read("![...Object.values(localStorage), ...Object.values(sessionStorage)].some(v => /(?:buy|vnd)_[A-Za-z0-9_-]{43}/.test(v))"), true);
  const network = [...vendor.requests.values()];
  assert.ok(network.length >= 8);
  assert.ok(network.every(entry => entry.path.startsWith('/api/v1/vendor-seats/') && entry.vendor && !entry.owner));
  assert.ok(network.every(entry => entry.status === undefined || [200, 403].includes(entry.status)));
  assert.deepEqual(vendor.errors, []);
  assert.deepEqual(buyer.errors, []);
  const recordingSeconds = saveMovie(vendor.frames);
  const evidence = { separateContexts: true, vendorRequests: network, buyerRequests: buyer.requests.size,
    vendorResponseKeys: keys, buyerMissionControl: true, recordedVendorOffers: 2,
    inviteRotationDenial: true, invalidInvite: 403, crossedSeat: cross.status, duplicateReply: replay.status,
    staleReply: 409, changedBody: 422, walkAway: true, serverExpiry: true, frozenTabExpiry: true,
    offlineDraftRetention: true, manualCredentialReentry: true, reducedMotion: true,
    viewports: [[1440, 900], [390, 844], [768, 1024]], errors: [], recordingSeconds };
  await writeFile(new URL('verification.json', artifacts), JSON.stringify(evidence, null, 2) + '\n');
  console.log(JSON.stringify({ recordedVendorOffers: 2, vendorRequests: network.length, recordingSeconds }));
} finally {
  await cdp.close();
}
