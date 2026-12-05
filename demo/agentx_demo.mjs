// Agent X feature demo: types each command into the real Agent X page, approves the card when one appears,
// waits for the task to finish and writes timeline.json (used for the video captions).
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = process.env.DEMO_ROOT || join(HERE, '..');
const URL_BASE = process.env.DEMO_URL || 'http://127.0.0.1:8000';
const { chromium } = await import(pathToFileURL(join(ROOT, 'AgentDesk_AI', 'frontend', 'node_modules', 'playwright', 'index.mjs')).href);
const PY = join(ROOT, 'AgentDesk_AI', 'backend', '.venv', 'Scripts', 'python.exe');

const tokenFile = process.env.AGENTDESK_TOKEN_FILE
  || join(process.env.LOCALAPPDATA || join(homedir(), '.agentdesk'), 'AgentDesk', 'api_token');
const TOKEN = readFileSync(tokenFile, 'utf8').trim();

const DEMO = '~/Documents/Agent X Demo';
const STEPS = [
  ['Apps', 'Open Calculator', 'open calculator', 4],
  ['Apps', 'Close Calculator', 'close calculator', 3],
  ['Apps', 'Open Notepad', 'open notepad', 4],
  ['Apps', 'Close Notepad', 'close notepad', 3],
  ['Files', 'Create a folder (approval card)', 'create folder Agent X Demo in Documents', 3],
  ['Files', 'Write a text file', `write Hello from Agent X to ${DEMO}/notes.txt`, 3],
  ['Files', 'Rename the file', `rename the file ${DEMO}/notes.txt to agentx_todo.txt`, 3],
  ['Files', 'Move the file', `move the file ${DEMO}/agentx_todo.txt to ~/Documents`, 3],
  ['Web', 'Open Google', 'open google', 5],
  ['Web', 'Open Google Drive', 'open Google Drive', 6],
  ['Web', 'Play a song on YouTube', 'play Kesariya song', 9],
  ['Web', 'Draft an email in Gmail', 'draft an email to zainujutt00@gmail.com asking for help in study', 7],
  ['System', 'Turn the volume down', 'slow down volume', 4],
];
const DONE = new Set(['completed', 'failed', 'rejected', 'awaiting_input', 'cancelled', 'partially_completed']);
const REHEARSAL = process.env.DEMO_REHEARSAL === '1';
const OUT = REHEARSAL ? 'rehearsal.json' : 'timeline.json';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const timeline = [];
const save = () => writeFileSync(join(HERE, OUT), JSON.stringify(timeline, null, 2));

async function api(path, options = {}) {
  const res = await fetch(URL_BASE + path, { ...options, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${TOKEN}` } });
  return res.json();
}

function toFront(page) {
  // Bring the Agent X window back in front of the apps the last step opened (best effort, Windows only).
  if (process.platform !== 'win32' || !existsSync(PY)) return;
  const code = [
    'import pygetwindow as gw',
    "ws=[w for w in gw.getAllWindows() if 'AgentDesk AI - Demo Run' in w.title]",
    'w=ws[0] if ws else None',
    'if w:',
    '  try:',
    '    w.minimize(); w.restore()',
    '  except Exception: pass',
    '  try:',
    '    w.activate()',
    '  except Exception: pass',
  ].join('\n');
  try { execFileSync(PY, ['-c', code], { timeout: 8000, stdio: 'ignore' }); } catch { /* window stays where it is */ }
}

async function newestTask(command, since) {
  const list = await api('/tasks?limit=5');
  const items = Array.isArray(list) ? list : (list.items || list.tasks || []);
  return items.find((t) => t.command === command && Date.parse(t.created_at + (t.created_at.endsWith('Z') ? '' : 'Z')) >= since - 5000);
}

async function runStep(page, [section, label, command, hold]) {
  await page.evaluate(() => { document.title = 'AgentDesk AI - Demo Run'; });
  toFront(page);
  await sleep(1200);
  const entry = { section, label, command, start: Date.now() / 1000 };
  timeline.push(entry); save();
  const input = page.locator('#command-input');
  await input.waitFor({ state: 'visible', timeout: 30000 });
  await page.waitForFunction(() => !document.querySelector('#command-input')?.disabled, null, { timeout: 60000 });
  await input.click();
  await input.fill('');
  await input.pressSequentially(command, { delay: 35 });
  await sleep(500);
  const since = Date.now();
  await page.getByRole('button', { name: 'Run command' }).click();
  let task = null;
  const deadline = Date.now() + 45000;
  let approvedAt = 0;
  while (Date.now() < deadline) {
    await sleep(700);
    const dialog = page.getByRole('dialog', { name: 'Shall I do this?' });
    if (await dialog.isVisible().catch(() => false) && Date.now() - approvedAt > 4000) {
      await sleep(1500);                                   // let the viewer read the card
      const approve = dialog.getByRole('button', { name: /^Approve( all)?$/ });
      try {
        await approve.click({ timeout: 6000 });
      } catch {
        const t = await newestTask(command, since).catch(() => null);
        if (t) { await api(`/tasks/${t.id}/approve`, { method: 'POST', body: '{}' }); await api(`/tasks/${t.id}/run`, { method: 'POST', body: '{}' }); }
      }
      approvedAt = Date.now(); entry.approved = true;
    }
    task = await newestTask(command, since).catch(() => null);
    if (task && DONE.has(task.status)) break;
  }
  entry.status = task?.status || 'timeout';
  entry.note = (task?.plan_note || task?.error || '').slice(0, 200);
  entry.end = Date.now() / 1000;
  save();
  console.log(`${entry.status.padEnd(16)} ${command}  ${entry.note.replace(/\s+/g, ' ').slice(0, 100)}`);
  await sleep((REHEARSAL ? 1 : hold) * 1000);              // show what the step did on screen
  entry.shown_until = Date.now() / 1000;
  save();
}

const launchOptions = { headless: process.env.DEMO_HEADLESS === '1', args: ['--start-maximized'] };
if (process.env.DEMO_EXECUTABLE) launchOptions.executablePath = process.env.DEMO_EXECUTABLE;
else launchOptions.channel = process.env.DEMO_CHANNEL || 'chrome';
const browser = await chromium.launch(launchOptions);
const context = await browser.newContext({ viewport: process.env.DEMO_VIEWPORT ? JSON.parse(process.env.DEMO_VIEWPORT) : null });
const page = await context.newPage();
try {
  await page.goto(`${URL_BASE}/#token=${encodeURIComponent(TOKEN)}`);
  await page.locator('#command-input').waitFor({ timeout: 30000 });
  const skip = page.getByTestId('onboarding').getByRole('button', { name: 'Skip' });
  await skip.waitFor({ state: 'visible', timeout: 7000 }).then(() => skip.click()).catch(() => {});   // first-run tour, if shown
  timeline.push({ section: 'Intro', label: 'Agent X: natural-language Windows desktop assistant', command: '', start: Date.now() / 1000 });
  save();
  await sleep(4000);
  timeline.at(-1).end = timeline.at(-1).shown_until = Date.now() / 1000;
  for (const step of STEPS) {
    for (let attempt = 1; attempt <= 2; attempt += 1) {
      try { await runStep(page, step); } catch (e) { console.log('step error', step[2], String(e).slice(0, 200)); timeline.at(-1).status ??= 'error'; save(); }
      timeline.at(-1).attempt = attempt; save();
      if (timeline.at(-1).status === 'completed') break;
    }
  }
  toFront(page);
  await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
  timeline.push({ section: 'Outro', label: 'Every command is planned, checked and verified', command: '', start: Date.now() / 1000 });
  await sleep(5000);
  timeline.at(-1).end = timeline.at(-1).shown_until = Date.now() / 1000;
  save();
} finally {
  await browser.close();
}
