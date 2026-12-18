// Invalidate the extension's own registration while the regular browser is stopped.
import { execFileSync, spawn } from 'node:child_process';
import {
  closeSync, cpSync, existsSync, fsyncSync, lstatSync, mkdirSync, mkdtempSync,
  openSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync,
} from 'node:fs';
import { join, resolve } from 'node:path';

const [chromium, mv, profile, id, build] = process.argv.slice(2);
if (!chromium || !mv || !profile || !/^[a-p]{32}$/.test(id ?? '') || !build) {
  throw new Error('expected Chromium and mv executables, profile directory, extension ID and build');
}

const origin = `chrome-extension://${id}`;
const defaultDir = resolve(profile, 'Default');
const liveStore = join(defaultDir, 'Service Worker');
const stagePrefix = '.captcha-assist-refresh-';
const buildMarker = 'captcha-assist-build';
const buildRecord = build + '\n';
const refreshSeconds = 30;
const deadline = performance.now() + refreshSeconds * 1000;
const deadlineError = `worker refresh exceeded ${refreshSeconds} seconds`;
const copiedStore = mkdtempSync(join(defaultDir, stagePrefix));
let removeCopy = true;
try {
  cpSync(liveStore, copiedStore, {
    recursive: true,
    filter(source) {
      const entry = lstatSync(source);
      if (!entry.isDirectory() && !entry.isFile()) {
        throw new Error('unexpected entry in the service worker store');
      }
      return true;
    },
  });
  const refreshProfile = mkdtempSync(join(defaultDir, stagePrefix + 'profile-'));
  try {
    // A CDP page can trigger session restore. Use a separate profile with only
    // the copied store, staged next to the live directory for the exchange.
    mkdirSync(join(refreshProfile, 'Default'));
    const refreshStore = join(refreshProfile, 'Default', 'Service Worker');
    const database = join(copiedStore, 'Database');
    const hasDatabase = existsSync(database);
    symlinkSync(copiedStore, refreshStore, 'dir');
    const before = await inspectWorkerStore(refreshProfile, hasDatabase, true);

    // Reopen the database left on disk after Chromium exits. Keep any writes
    // or recovery by this second browser out of the store we will publish.
    rmSync(refreshStore);
    mkdirSync(refreshStore);
    const databaseExistsAfterRefresh = existsSync(database);
    if (databaseExistsAfterRefresh) {
      cpSync(database, join(refreshStore, 'Database'), { recursive: true });
    }
    const after = await inspectWorkerStore(refreshProfile, hasDatabase || databaseExistsAfterRefresh);
    checkRegistrations(before, after);
  } finally {
    rmSync(refreshProfile, { recursive: true, force: true, maxRetries: 3 });
  }
  writeFileSync(join(copiedStore, buildMarker), buildRecord);
  syncTree(copiedStore);
  syncPath(defaultDir);
  if (performance.now() >= deadline) throw new Error(deadlineError);
  const exchange = ['--exchange', '--no-copy', '-T', copiedStore, liveStore];
  removeCopy = false;
  try {
    execFileSync(mv, exchange);
  } catch (error) {
    // The rename may have completed before mv reported an error.
    const liveMarker = join(liveStore, buildMarker);
    if (!existsSync(liveMarker) || readFileSync(liveMarker, 'utf8') !== buildRecord) {
      syncPath(defaultDir);
      removeCopy = true;
      throw error;
    }
  }
  try {
    syncPath(defaultDir);
    removeCopy = true;
  } catch (error) {
    execFileSync(mv, exchange); // Restore the old name so the next start can retry.
    syncPath(defaultDir);
    removeCopy = true;
    throw error;
  }
} finally {
  try {
    if (removeCopy) rmSync(copiedStore, { recursive: true, force: true, maxRetries: 3 });
  } catch (error) {
    console.error('Could not remove the temporary worker store:', error.message);
  }
}

function syncPath(path) {
  const fd = openSync(path, 'r');
  try {
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
}

function syncTree(path) {
  if (lstatSync(path).isDirectory()) {
    for (const name of readdirSync(path)) syncTree(join(path, name));
  }
  syncPath(path);
}

function checkRegistrations(before, after) {
  const isCaptchaAssist = ({ scopeURL }) => scopeURL.startsWith(origin + '/');
  const remaining = new Map(after.map(({ registrationId, scopeURL }) => [registrationId, scopeURL]));
  if (after.some(isCaptchaAssist) || before.some((entry) =>
    !isCaptchaAssist(entry) && remaining.get(entry.registrationId) !== entry.scopeURL)) {
    throw new Error('Captcha Assist worker refresh did not preserve the expected registrations');
  }
}

async function inspectWorkerStore(refreshProfile, hasDatabase, clear = false) {
  const remainingTime = deadline - performance.now();
  if (remainingTime <= 0) throw new Error(deadlineError);
  const browser = spawn(chromium, [
    `--user-data-dir=${refreshProfile}`, '--headless', '--remote-debugging-pipe',
    '--disable-extensions', '--disable-background-networking', '--no-first-run',
    '--no-startup-window',
  ], { stdio: ['ignore', 'ignore', 'inherit', 'pipe', 'pipe'] });
  const [, , , requests, replies] = browser.stdio;
  const closed = new Promise((resolve) => {
    browser.once('error', () => resolve(null));
    browser.once('close', resolve);
  });
  requests.on('error', () => {}); // process exit also ends pending commands

  let buffer = '';
  let serial = 0;
  let receive;
  let registrationSnapshot;
  replies.setEncoding('utf8').on('data', (chunk) => {
    const messages = (buffer + chunk).split('\0');
    buffer = messages.pop();
    for (const text of messages) {
      const message = JSON.parse(text);
      if (message.id === serial) receive(message);
      if (message.method === 'ServiceWorker.workerRegistrationUpdated') {
        registrationSnapshot?.(message.params.registrations);
      }
    }
  });

  async function command(method, params = {}, sessionId) {
    const reply = new Promise((resolve) => { receive = resolve; });
    requests.write(`${JSON.stringify({ id: ++serial, method, params, sessionId })}\0`);
    const message = await Promise.race([reply, closed.then(() => null)]);
    if (!message || message.error) throw new Error(`Chromium could not complete ${method}`);
    return message.result;
  }

  async function registrations(sessionId) {
    const snapshot = new Promise((resolve) => { registrationSnapshot = resolve; });
    try {
      await command('ServiceWorker.enable', {}, sessionId);
      const entries = await Promise.race([snapshot, closed.then(() => null)]);
      if (!entries) throw new Error('Chromium did not list service worker registrations');
      await command('ServiceWorker.disable', {}, sessionId);
      return entries.filter((entry) => !entry.isDeleted);
    } finally {
      registrationSnapshot = undefined;
    }
  }

  async function checkDatabase() {
    // CDP can report an empty list when the database read failed. Chromium
    // also records service worker database failures and recovery separately.
    const { histograms } = await command('Browser.getHistograms', { query: 'ServiceWorker.' });
    const database = histograms.filter(({ name }) => name.startsWith('ServiceWorker.Database.'));
    const opened = database.some(({ name }) => name === 'ServiceWorker.Database.OpenResult');
    if ((hasDatabase && !opened) ||
        database.some(({ buckets }) => buckets.some(({ low }) => low !== 0)) ||
        histograms.some(({ name }) => name === 'ServiceWorker.Storage.DeleteAndStartOverResult')) {
      throw new Error('Chromium reported a service worker database failure');
    }
  }

  const timeout = setTimeout(() => browser.kill('SIGKILL'), remainingTime);
  try {
    const { targetId } = await command('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await command('Target.attachToTarget', { targetId, flatten: true });
    const before = await registrations(sessionId);
    await checkDatabase();
    if (clear) {
      await command('Storage.clearDataForOrigin', {
        origin, storageTypes: 'service_workers',
      }, sessionId);
      checkRegistrations(before, await registrations(sessionId));
      await checkDatabase();
    }
    await command('Browser.close');
    if (await closed !== 0) throw new Error('Chromium did not shut down cleanly');
    return before;
  } catch (error) {
    if (browser.exitCode === null && browser.signalCode === null) {
      await command('Browser.close').then(() => closed, () => {});
    }
    throw error;
  } finally {
    if (browser.exitCode === null && browser.signalCode === null) browser.kill('SIGKILL');
    await closed;
    clearTimeout(timeout);
  }
}
