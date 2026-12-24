#!/usr/bin/env node
// captcha-assist-key.mjs [--provider nopecha|openrouter] [--check|--credit|--use]
// The provider keys of the Captcha Assist extension in the VM. NopeCHA is the default provider.
//   (no option)  read a key on stdin and store it in the extension
//   --check      print "key: set" or "key: not set", and which provider reads reCAPTCHA images
//   --credit     print the plan, the credit left and the quota of the stored key; for OpenRouter,
//                what is left of the key's own limit, in millionths of a US dollar
//   --use        send reCAPTCHA images to this provider from now on; its key must be stored already
// It asks through the extension's own options page, which never shows a stored key.
// Never prints the key. Exit status: 0 ok, 1 it failed or cannot tell, 2 usage.
import { readFileSync } from 'node:fs';

// The id that follows from the public key vm/configuration.nix puts in the manifest.
const ID = 'lhglmaeagpllegljklgnnjjfjfphiail';
const base = `http://127.0.0.1:${process.env.BROWSER_VM_CDP_PORT || '9333'}`;
const fail = (m, code = 1) => { console.error(`captcha-assist-key: ${m}`); process.exit(code); };
const http = (path, init) => fetch(base + path, init).catch(() => fail(`no browser on ${base}. Run \`browser-vm up\` first.`));

const args = process.argv.slice(2);
const provider = args[0] === '--provider' ? args.splice(0, 2)[1] : 'nopecha';
const mode = args[0] ?? 'import';
if (args.length > 1 || !['nopecha', 'openrouter'].includes(provider) || !['import', '--check', '--credit', '--use'].includes(mode)) {
  fail('usage: captcha-assist-key [--provider nopecha|openrouter] [--check|--credit|--use]', 2);
}
let key;
if (mode === 'import') {
  key = readFileSync(0, 'utf8').split('\n')[0].trim();
  if (!key) fail('reads the key from stdin, e.g.  <password-manager get command> | browser-vm captcha-assist-key');
}

const page = await (await http(`/json/new?chrome-extension://${ID}/src/options/options.html`, { method: 'PUT' })).json();
const finish = async (text, code = 0) => {
  await http(`/json/close/${page.id}`);
  if (code) fail(text, code);
  console.log(text);
  process.exit(0);
};
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((res) => { ws.onopen = res; ws.onerror = () => finish('could not attach to the options page', 1); });
let seq = 0;
const evaluate = (expression) => new Promise((res) => {
  const id = ++seq;
  ws.addEventListener('message', (m) => { const d = JSON.parse(m.data); if (d.id === id) res(d.result?.result?.value); });
  ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } }));
});
setTimeout(() => finish('the extension did not answer within 60 s', 1), 60000);
const ask = (message) => evaluate(`chrome.runtime.sendMessage(${JSON.stringify(message)})`);

for (let i = 0; i < 20 && !(await evaluate('!!globalThis.chrome?.runtime?.sendMessage')); i++) await new Promise((r) => setTimeout(r, 500));
const unknown = `this Captcha Assist build has no provider "${provider}"`;
if (key) {
  const saved = await ask({ type: 'ui/save-credentials', provider, credentials: { keys: [key] } });
  if (saved?.reason === 'unknown-provider') await finish(unknown, 1);
  if (!saved?.ok) await finish('the extension did not store the key (is it loaded, and is the key one line without spaces?)', 1);
}
if (mode === '--credit') {
  const reply = await ask({ type: 'ui/provider-status', provider });
  if (reply?.reason === 'unknown-provider') await finish(unknown, 1);
  const a = reply?.status?.accounts?.[0];
  if (provider === 'openrouter' && a && !a.error && a.credit === null) {
    await finish('no credit figure: this key has no spending limit. Set one on the key at OpenRouter', 1);
  }
  if (!Number.isFinite(a?.credit)) await finish(`no credit figure: ${a?.error?.kind ?? reply?.status?.error?.kind ?? 'no answer from the extension'}`, 1);
  if (provider === 'openrouter') {
    await finish(`plan: ${a.plan}\ncredit: ${Math.round(a.credit * 1e6)}\nunit: millionths of a US dollar, left of the key's limit`);
  }
  await finish(`plan: ${a.plan}\ncredit: ${a.credit}\nquota: ${a.quota}`);
}
const state = await ask({ type: 'ui/get-state' });
if (state?.ok && !state.credentials?.[provider]) await finish(unknown, 1);
const count = state?.credentials?.[provider]?.keys;
if (!Number.isInteger(count)) await finish('could not read the Captcha Assist extension state', 1);
// Builds older than the choice have no such setting, and send every image to their one provider.
const images = (settings) => (settings?.image_grid_provider === undefined ? '' : `\nreCAPTCHA images: ${settings.image_grid_provider || settings.provider}`);
if (mode === '--use') {
  if (!count) await finish(`no key is stored for ${provider}. Import it first`, 1);
  const saved = await ask({ type: 'ui/save-settings', settings: { image_grid_provider: provider } });
  if (saved?.settings?.image_grid_provider !== provider) await finish('the extension did not change the provider (is this build new enough to offer the choice?)', 1);
  await finish(images(saved.settings).trim());
}
await finish((count ? 'key: set' : 'key: not set') + images(state.settings));
