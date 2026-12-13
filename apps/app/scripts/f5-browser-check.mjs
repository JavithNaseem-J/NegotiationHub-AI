import assert from 'node:assert/strict';
import { randomBytes, randomUUID } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { connectCdp } from './_cdp.mjs';

const api = 'http://127.0.0.1:8000/api/v1';
const site = `http://127.0.0.1:${process.env.F5_APP_PORT ?? '5173'}`;
const artifacts = new URL('../../../review/f5/', import.meta.url);
await mkdir(artifacts, { recursive: true });
const debugPort = process.env.F5_CHROME_PORT ?? '9223';
const cdp = await connectCdp({ debugPort, site, artifacts });
const { page } = cdp;

const pause = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const buyerHeaders = token => ({ Authorization: `Bearer ${token}` });
const privateValue = /(?:buy|vnd)_[A-Za-z0-9_-]{43}/;
const storageIsClear = `![...Object.values(localStorage), ...Object.values(sessionStorage)]
  .some(value => ${privateValue}.test(value))`;
const layouts = [[1440, 900], [768, 1024], [390, 844], [320, 800]];

async function captureLayouts(browser, name) {
  const results = [];
  for (const [width, height] of layouts) {
    for (const theme of ['dark', 'light']) {
      await browser.viewport(width, height, theme, 'reduce');
      await browser.wait("document.getAnimations().length === 0");
      assert.equal(await browser.read('innerHeight'), height);
      await browser.read('scrollTo(0, 0)');
      await pause(80);
      const heading = await browser.read('document.querySelector("h1").getBoundingClientRect().top');
      results.push({ width, height, theme, heading: Math.round(heading) });
      if (width === 1440 || width === 390) await browser.screenshot(`${name}-${width}-${theme}`);
    }
  }
  await browser.viewport(1440, 900);
  return results;
}

async function readOwned(id, owner) {
  const response = await fetch(`${api}/rfqs/${id}`, { headers: buyerHeaders(owner) });
  assert.equal(response.status, 200);
  return response.json();
}

async function fixture(recovery = false) {
  const owner = `buy_${randomBytes(32).toString('base64url')}`;
  const request = recovery ? {
    itemName: 'Calibration tools', quantity: 20, targetUnitPrice: 100, maxUnitPrice: 100, maxDeliveryDays: 10,
    preferredPaymentTerm: 'NET_30', allowedPaymentTerms: ['NET_30'], scoringPreset: 'CUSTOM',
    customWeights: { price: 65, delivery: 0, payment: 35 },
    vendors: [
      { vendorKey: 'f3_blocked_late', vendorName: 'Vector Works', mode: 'AI' },
      { vendorKey: 'f3_blocked', vendorName: 'Helix Supply', mode: 'AI' },
    ],
  } : { scenarioKey: 'ergonomic-chairs', includeLiveHuman: false };
  const response = await fetch(`${api}/rfqs${recovery ? '' : '/demo'}`, {
    method: 'POST', headers: { ...buyerHeaders(owner), 'Content-Type': 'application/json', 'Idempotency-Key': randomUUID() },
    body: JSON.stringify(request),
  });
  assert.equal(response.status, 201);
  return { id: (await response.json()).id, owner };
}

async function enterBuyer(browser, owner) {
  await browser.wait("document.querySelector('#buyer-token[type=password]')");
  await browser.fill('#buyer-token', owner);
  await browser.click('.access-card button');
}

async function openBuyer(browser, { id, owner }) {
  await browser.navigate(`/?rfq=${id}`);
  await enterBuyer(browser, owner);
}

async function start(browser) {
  await browser.wait("document.querySelector('.mission-workbar .button-primary')");
  await browser.click('.mission-workbar .button-primary');
}

async function outcome(browser) {
  await browser.wait("document.querySelector('.mission-handoff button')");
  const transport = await browser.read("document.querySelector('.mission-workbar')?.textContent ?? ''");
  assert.doesNotMatch(transport, /reconnecting|retry observation/i);
}

async function compare(browser) {
  await outcome(browser);
  await browser.click('.mission-handoff button');
  await browser.wait("document.querySelector('.compare-workspace')");
}

async function decide(browser, selector, reason, checkEscape = false) {
  await browser.click(selector);
  await browser.wait("document.querySelector('.commercial-dialog[open]')");
  assert.equal(await browser.read('document.activeElement.textContent'), 'Cancel');
  if (checkEscape) {
    await browser.key('Escape', 27);
    await browser.wait("!document.querySelector('.commercial-dialog[open]')");
    assert.equal(await browser.read('document.activeElement.textContent'), 'Approve recommended');
    await browser.click(selector);
  }
  await browser.fill('#decision-reason', reason);
  await browser.key('Tab', 9);
  await browser.key('Tab', 9);
  assert.equal(await browser.read("document.activeElement.matches('.commercial-dialog .button-primary')"), true);
  await pause(500);
  await browser.key('Enter', 13);
  await browser.wait("document.querySelector('.decision-receipt')");
}

async function saveJourney(frames) {
  const encoder = await page();
  await encoder.command('Page.bringToFront');
  const recorded = frames.filter(frame => Number.isFinite(frame.time));
  assert.ok(recorded.length >= 10);
  const result = await encoder.command('Runtime.evaluate', {
    expression: `(async (frames) => {
      const canvas = document.createElement('canvas');
      canvas.width = 1280; canvas.height = 800;
      document.body.append(canvas);
      const context = canvas.getContext('2d');
      const recorder = new MediaRecorder(canvas.captureStream(24), { mimeType: 'video/webm' });
      const chunks = [];
      recorder.ondataavailable = event => chunks.push(event.data);
      const stopped = new Promise(resolve => { recorder.onstop = resolve; });
      const image = async frame => {
        const picture = new Image();
        picture.src = 'data:image/jpeg;base64,' + frame.data;
        await picture.decode();
        return picture;
      };
      const pictures = await Promise.all(frames.map(image));
      recorder.start();
      const start = performance.now();
      for (let index = 0; index < frames.length; index++) {
        const time = (frames[index].time - frames[0].time) * 1000;
        await new Promise(resolve => setTimeout(resolve, Math.max(0, time - (performance.now() - start))));
        context.drawImage(pictures[index], 0, 0, canvas.width, canvas.height);
      }
      await new Promise(resolve => setTimeout(resolve, 700));
      recorder.stop();
      await stopped;
      const reader = new FileReader();
      return new Promise(resolve => {
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.readAsDataURL(new Blob(chunks, { type: 'video/webm' }));
      });
    })(${JSON.stringify(recorded)})`,
    returnByValue: true, awaitPromise: true,
  });
  assert.ok(!result.exceptionDetails && result.result.value, 'Chrome could not encode the buyer journey');
  await writeFile(new URL('buyer-journey.webm', artifacts), Buffer.from(result.result.value, 'base64'));
  return Number((recorded.at(-1).time - recorded[0].time + .7).toFixed(2));
}

async function measureMission(browser, name) {
  await browser.read('scrollTo(0, 0)');
  await browser.screenshot(name);
  const measurement = await browser.read(`({
    panelTop: Math.round(document.querySelector('.mission-panel').getBoundingClientRect().top),
    lanesTop: Math.round(document.querySelector('.mission-lanes').getBoundingClientRect().top),
    activeAnimations: document.getAnimations().length,
    assets: performance.getEntriesByType('resource').filter(entry => entry.name.includes('/assets/')
      && (entry.name.endsWith('.js') || entry.name.endsWith('.css')))
      .map(entry => ({ name: entry.name.split('/').at(-1), decodedBytes: entry.decodedBodySize }))
  })`);
  await writeFile(new URL(`${name}-measurement.json`, artifacts), JSON.stringify(measurement, null, 2) + '\n');
}

async function captureBaseline() {
  const browser = await page();
  await browser.navigate('/');
  await browser.wait("document.querySelector('.scenario-card')");
  await browser.viewport(1440, 900, 'dark', 'reduce');
  await browser.click('.summary-card .button-primary');
  await start(browser);
  await browser.wait("document.querySelector('.mission-handoff button')");
  await browser.wait("document.querySelector('.mission-workbar')?.textContent.includes('Saved outcome confirmed')");
  await measureMission(browser, 'mission-before');
}

async function profileMission(stage) {
  const runs = [];
  for (let index = 0; index < 3; index++) {
    const browser = await page();
    await browser.command('Performance.enable');
    await browser.command('Emulation.setCPUThrottlingRate', { rate: 4 });
    await browser.navigate('/');
    await browser.wait("document.querySelector('.scenario-card')");
    await browser.viewport(1440, 900);
    await browser.command('Page.bringToFront');
    await browser.click('.summary-card .button-primary');
    await browser.wait("document.querySelector('.mission-wiring')");
    await browser.read(`window.f5LongTasks = []; new PerformanceObserver(list => {
      window.f5LongTasks.push(...list.getEntries().map(entry => Math.round(entry.duration)));
    }).observe({ type: 'longtask' });`);
    const metrics = async () => Object.fromEntries((await browser.command('Performance.getMetrics')).metrics.map(({ name, value }) => [name, value]));
    const before = await metrics();
    await start(browser);
    await browser.wait("document.querySelector('.mission-handoff button')");
    await pause(850);
    const after = await metrics();
    const milliseconds = name => Number(((after[name] - before[name]) * 1000).toFixed(2));
    runs.push({ script: milliseconds('ScriptDuration'), layout: milliseconds('LayoutDuration'),
      style: milliseconds('RecalcStyleDuration'), task: milliseconds('TaskDuration'), longTasks: await browser.read('window.f5LongTasks') });
  }
  await writeFile(new URL(`performance-${stage}.json`, artifacts), JSON.stringify({ cpuThrottle: 4, runs }, null, 2) + '\n');
}

async function verifyIntegrated() {
  const buyer = await page();
  await buyer.navigate('/');
  await buyer.wait("document.querySelectorAll('.scenario-card').length === 3");
  const launchLayouts = await captureLayouts(buyer, 'launch');
  await buyer.command('Page.bringToFront');
  await buyer.command('Page.startScreencast', { format: 'jpeg', quality: 78, maxWidth: 1280, maxHeight: 800 });
  await pause(800);
  await buyer.click('.summary-card .button-primary');
  await buyer.wait("document.querySelector('.mission-wiring')");
  await pause(800);
  await start(buyer);
  await outcome(buyer);
  await buyer.read('scrollTo(0, 0)');
  await pause(1100);
  await measureMission(buyer, 'mission-after');
  await compare(buyer);
  await pause(900);
  await decide(buyer, '.decision-actions .button-primary', 'Best fit for this purchase', true);
  await buyer.reveal('.decision-receipt');
  await pause(1200);
  await buyer.command('Page.stopScreencast');
  const recordingSeconds = await saveJourney(buyer.frames);
  assert.match(await buyer.read("document.querySelector('.decision-receipt').innerText"), /Approve recommended/);

  const switched = await fixture();
  await openBuyer(buyer, switched);
  await start(buyer);
  await outcome(buyer);
  assert.equal(await buyer.read("document.querySelector('.mission-summary .status-attention').textContent"), 'Pending Approval');
  const streamCount = () => [...buyer.requests.values()].filter(entry => entry.path.endsWith('/stream')).length;
  const streams = streamCount();
  await pause(1500);
  assert.equal(streamCount(), streams);
  await buyer.click('.rfq-id summary');
  assert.equal(await buyer.read("document.querySelector('.rfq-id code').textContent"), switched.id);
  await buyer.click('.rfq-id summary');
  const missionLayouts = await captureLayouts(buyer, 'mission');
  await compare(buyer);
  const comparisonLayouts = await captureLayouts(buyer, 'compare');
  await buyer.click('.sidebar button:last-of-type');
  await buyer.wait("document.querySelector('.mission-wiring')");
  await compare(buyer);
  const ranked = (await readOwned(switched.id, switched.owner)).rankedOffers;
  assert.ok(ranked.length >= 2);
  await buyer.command('DOM.focus', { nodeId: await buyer.reveal('#decision-supplier') });
  await buyer.key('ArrowDown', 40);
  if (await buyer.read("document.querySelector('#decision-supplier').selectedIndex === 0")) {
    await buyer.key('ArrowDown', 40);
    await buyer.key('Enter', 13);
  }
  await buyer.wait("document.querySelector('#decision-supplier').selectedIndex === 1");
  await decide(buyer, '.decision-actions .button-primary', 'Choose eligible alternative');
  const approved = await readOwned(switched.id, switched.owner);
  assert.equal(approved.winningThreadId, ranked[1].threadId);
  await buyer.command('Page.reload');
  await buyer.wait("document.querySelector('#buyer-token')");
  assert.equal(await buyer.read("document.querySelector('.decision-receipt') === null"), true);
  await enterBuyer(buyer, switched.owner);
  await buyer.wait("document.querySelector('.decision-receipt')?.textContent.includes('Choose eligible alternative')");

  const rejected = await fixture();
  await openBuyer(buyer, rejected);
  await start(buyer);
  await compare(buyer);
  await decide(buyer, '.reject-action', 'Budget review');
  assert.equal((await readOwned(rejected.id, rejected.owner)).status, 'Rejected');

  const recovery = await fixture(true);
  await openBuyer(buyer, recovery);
  await start(buyer);
  await compare(buyer);
  const parent = await readOwned(recovery.id, recovery.owner);
  assert.equal(parent.status, 'NoDeal');
  assert.deepEqual(parent.closestRejectedOffers.map(offer => offer.vendorName), ['Helix Supply', 'Vector Works']);
  await buyer.fill('#retry-maximum', '118');
  await buyer.click('.recovery-form button');
  await buyer.wait("document.querySelector('.commercial-dialog[open]')");
  await buyer.click('.commercial-dialog .button-primary');
  await buyer.wait("document.querySelector('.parent-rfq') && !location.search.includes('view=compare')");
  const childId = await buyer.read("new URLSearchParams(location.search).get('rfq')");
  const child = await readOwned(childId, recovery.owner);
  assert.equal(child.parentRfqId, recovery.id);
  assert.equal(child.maxUnitPrice, 118);
  assert.deepEqual([child.scoringPreset, child.weightPrice, child.weightDelivery, child.weightPayment], ['CUSTOM', 65, 0, 35]);
  await buyer.click('.parent-rfq');
  await buyer.wait("document.querySelector('.recovery-rejected')");
  const history = await buyer.command('Page.getNavigationHistory');
  await buyer.command('Page.navigateToHistoryEntry', { entryId: history.entries[history.currentIndex - 1].id });
  await buyer.wait(`location.search === '?rfq=${childId}' && document.querySelector('.parent-rfq')`);
  await buyer.command('Page.navigateToHistoryEntry', { entryId: history.entries[history.currentIndex].id });
  await buyer.wait("document.querySelector('.recovery-rejected')");
  await buyer.command('Page.navigateToHistoryEntry', { entryId: history.entries[history.currentIndex - 1].id });
  await buyer.wait(`location.search === '?rfq=${childId}' && document.querySelector('.parent-rfq')`);
  await start(buyer);
  await outcome(buyer);
  const linkedOutcome = await readOwned(childId, recovery.owner);
  assert.equal(linkedOutcome.status, 'PendingApproval');
  assert.equal(linkedOutcome.rankedOffers[0]?.vendorName, 'Helix Supply');

  await buyer.navigate('/');
  await buyer.wait("document.querySelector('.scenario-card')");
  await buyer.click('.mode-picker button:nth-child(2)');
  await buyer.fill('#itemName', 'F5 Custom Office Chairs');
  await buyer.click('.inline-actions button:nth-child(2)');
  await buyer.click('.summary-card .button-primary');
  await buyer.wait("document.querySelector('#current-token')");
  const humanId = await buyer.read("new URLSearchParams(location.search).get('rfq')");
  const owner = await buyer.read("document.querySelector('#current-token[type=password]').value");
  const human = await readOwned(humanId, owner);
  assert.equal(human.itemName, 'F5 Custom Office Chairs');
  assert.ok(human.liveSeatThreadId);
  await buyer.click('.issue-invitation');
  await buyer.wait("document.querySelector('#vendor-credential[type=password]')");
  const invitation = await buyer.read("document.querySelector('#vendor-credential').value");
  const vendor = await page();
  assert.notEqual(buyer.context, vendor.context);
  await vendor.navigate(`/vendor-seat/${human.liveSeatThreadId}`);
  await vendor.wait("document.querySelector('#vendor-token[type=password]')");
  await vendor.fill('#vendor-token', invitation);
  await vendor.click('.vendor-entry-card button');
  await vendor.wait("document.querySelector('.vendor-session strong')?.textContent.includes('Waiting for buyer')");
  await start(buyer);
  await vendor.wait("document.querySelector('.vendor-session strong')?.textContent === 'Your turn'");
  const vendorLayouts = await captureLayouts(vendor, 'vendor');
  await vendor.fill('#vendor-price', '160');
  await vendor.fill('#vendor-days', '8');
  await vendor.command('DOM.focus', { nodeId: await vendor.reveal('#vendor-payment') });
  await vendor.key('End', 35);
  await vendor.key('ArrowUp', 38);
  await vendor.key('ArrowUp', 38);
  await vendor.key('Enter', 13);
  assert.equal(await vendor.read("document.querySelector('#vendor-payment').value"), 'NET_30');
  await vendor.fill('#vendor-message', 'Our final offer includes delivery in eight days.');
  await vendor.network(true);
  await vendor.wait("document.querySelector('.vendor-session p')?.textContent.includes('Connection lost')");
  assert.equal(await vendor.read("document.querySelector('.vendor-offer fieldset').disabled"), true);
  await vendor.network(false);
  await vendor.wait("!document.querySelector('.vendor-offer fieldset').disabled");
  assert.match(await vendor.read("document.querySelector('#vendor-message').value"), /eight days/);
  await buyer.network(true);
  await vendor.click('.vendor-offer button[type=submit]');
  await vendor.wait("document.querySelector('.vendor-session strong')?.textContent === 'Terms agreed'");
  await vendor.wait("document.querySelector('.vendor-entry-buyer') && document.querySelector('.vendor-entry-vendor')");
  await vendor.reveal('.vendor-transcript');
  await vendor.screenshot('vendor-conversation');
  await buyer.wait("document.querySelector('.mission-workbar')?.textContent.includes('Reconnecting')");
  await buyer.network(false);
  await outcome(buyer);
  const finalHuman = await readOwned(humanId, owner);
  assert.equal(finalHuman.status, 'PendingApproval');
  assert.equal(finalHuman.rounds.filter(round => round.actor === 'HUMAN_VENDOR').length, 1);
  assert.ok(finalHuman.threads.some(thread => thread.id === human.liveSeatThreadId && thread.status === 'Converged'));
  await buyer.read('scrollTo(0, 0)');
  await buyer.screenshot('mission-human-outcome');
  const seatResponse = await fetch(`${api}/vendor-seats/${human.liveSeatThreadId}`, {
    headers: { 'X-Vendor-Seat-Token': invitation },
  });
  assert.equal(seatResponse.status, 200);
  const vendorKeys = Object.keys(await seatResponse.json()).sort();
  assert.deepEqual(vendorKeys, ['buyerOffer', 'itemName', 'quantity', 'round', 'seatId', 'status', 'transcript', 'turnDeadlineAt', 'turnRef', 'vendorName']);
  const crossed = await fetch(`${api}/rfqs/${humanId}`, { headers: buyerHeaders(invitation) });
  assert.equal(crossed.status, 403);
  const buyerAtSeat = await fetch(`${api}/vendor-seats/${human.liveSeatThreadId}`, {
    headers: { 'X-Vendor-Seat-Token': owner },
  });
  assert.equal(buyerAtSeat.status, 403);
  await vendor.command('Page.reload');
  await vendor.wait("document.querySelector('#vendor-token[type=password]')");
  assert.equal(await vendor.read("document.querySelector('.vendor-transcript') === null"), true);
  await vendor.fill('#vendor-token', invitation);
  await vendor.click('.vendor-entry-card button');
  await vendor.wait("document.querySelector('.vendor-session strong')?.textContent === 'Terms agreed'");
  const buyerNetwork = [...buyer.requests.values()];
  const vendorNetwork = [...vendor.requests.values()];
  assert.ok(buyerNetwork.filter(entry => entry.path.startsWith('/api/v1/rfqs')).every(entry => entry.owner && !entry.vendor));
  assert.ok(vendorNetwork.length >= 4 && vendorNetwork.every(entry => entry.path.startsWith('/api/v1/vendor-seats/') && entry.vendor && !entry.owner));
  assert.equal(await buyer.read(storageIsClear), true);
  assert.equal(await vendor.read(storageIsClear), true);
  assert.deepEqual(buyer.errors, []);
  assert.deepEqual(vendor.errors, []);
  const evidence = {
    launchLayouts, missionLayouts, comparisonLayouts, vendorLayouts, recordingSeconds,
    demo: 'Approved', alternative: approved.status, rejection: 'Rejected', noDeal: parent.status,
    linked: child.status, linkedOutcome: linkedOutcome.status, authorizedReopening: true, vendorReopening: true,
    navigationHistory: true, keyboardConfirmation: true,
    buyerRecovery: finalHuman.status, vendorDraftRecovery: true, observedAfterApproval: false,
    humanReplyCount: 1, vendorKeys, vendorCapabilityOnBuyerRoute: crossed.status, buyerCapabilityOnVendorRoute: buyerAtSeat.status,
    buyerNetwork, vendorNetwork,
  };
  await writeFile(new URL('browser-verification.json', artifacts), JSON.stringify(evidence, null, 2) + '\n');
  console.log('F5 integrated browser verification passed.');
}

try {
  const stage = process.env.F5_PROFILE_STAGE;
  if (stage === 'f4' || stage === 'f5') {
    await profileMission(stage);
  } else if (process.env.F5_CAPTURE_BASELINE === '1') {
    await captureBaseline();
  } else {
    await verifyIntegrated();
  }
} finally {
  await cdp.close();
}
