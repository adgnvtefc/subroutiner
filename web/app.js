// The engine's page. It asks this server for two things and writes them out in plain words:
//   /api/kinds  what can be set up (anyone can read it)
//   /api/me     the signed-in person's own subroutines (needs their sign-in token)
// Everything is put on the page as text, never as HTML, so nothing a person typed can run as code.

const TOKEN_KEY = 'subroutiner:token'; // the sign-in token. Losing it loses nothing: you sign in again.
const REFRESH_MS = 15000;
const MINUTE = 60000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const UNAUTHORIZED = 401;

const $ = (id) => document.getElementById(id);

/** Make an element: el('p', 'small', 'some words', child, ...). */
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  for (const child of children) node.append(child);
  return node;
}

// ---- Words for times

function clock(ms) {
  return new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

/** "today 10:00 PM", "tomorrow 8:00 AM", "Tue Dec 15, 10:00 PM". */
function dayTime(ms, now) {
  const days = Math.round((new Date(ms).setHours(0, 0, 0, 0) - new Date(now).setHours(0, 0, 0, 0)) / DAY);
  if (days === 0) return `today ${clock(ms)}`;
  if (days === 1) return `tomorrow ${clock(ms)}`;
  if (days === -1) return `yesterday ${clock(ms)}`;
  return `${new Date(ms).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })}, ${clock(ms)}`;
}

/** "in 3 h 12 min", "in 2 days", "any moment now". */
function until(ms, now) {
  const left = ms - now;
  if (left < MINUTE) return 'any moment now';
  if (left < HOUR) return `in ${Math.round(left / MINUTE)} min`;
  if (left < DAY) return `in ${Math.floor(left / HOUR)} h ${Math.round((left % HOUR) / MINUTE)} min`;
  const days = Math.round(left / DAY);
  return `in ${days} day${days === 1 ? '' : 's'}`;
}

// ---- Words for one subroutine

const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const timed = (sub) => sub.trigger.type !== 'message';

function whenLine(sub) {
  if (sub.trigger.type === 'once') return `One time, ${sub.trigger.when}.`;
  if (sub.trigger.type === 'daily') return `${capital(sub.trigger.when)}.`;
  return 'Every time a message arrives.';
}

function whatLine(sub) {
  if (sub.process === 'template') return 'The same fixed words each time.';
  if (sub.process === 'ask') return 'The model writes the words fresh each time.';
  if (sub.process === 'manage') return 'It reads the message and sets up, lists or cancels subroutines.';
  return sub.process;
}

function whereLine(sub, me) {
  if (sub.output.type === 'textbot') return sub.output.to === me ? 'Texted to your phone.' : `Texted to ${sub.output.to}.`;
  if (sub.output.type === 'reply') return 'Sent back to whoever wrote the message.';
  return 'Written in the engine\'s log on the Mac. No text is sent.';
}

/** The three things a subroutine does, in order, in its own words. */
function stepNames(sub) {
  const last = { textbot: 'Sends the text', reply: 'Answers', print: 'Writes it in the log' }[sub.output.type] || 'Sends it';
  return timed(sub) ? ['Waits for its time', 'Writes the text', last] : ['Waits for a message', 'Works out the answer', last];
}

/** How far along it is: which of the three steps it's on (3 means all done). */
function stepNow(sub) {
  return { waiting: 0, stopped: 0, processing: 1, sending: 2, done: 3 }[sub.stage];
}

/** One sentence on where it is right now, and the colour that goes with it. */
function nowLine(sub, now) {
  if (sub.stage === 'processing') {
    return ['busy', sub.process === 'ask' ? 'Running right now: the model is writing the text.' : 'Running right now.'];
  }
  if (sub.stage === 'sending') return ['busy', 'The text is written and is waiting its turn to go out. Each person gets at most one text every 5 minutes.'];
  if (sub.stage === 'stopped') return ['held', 'On hold, because you texted STOP. Text START and it carries on.'];
  if (sub.stage === 'done') return ['', 'Finished. It won\'t run again.'];
  if (!timed(sub)) return ['', 'Waiting for a message.'];
  if (sub.trigger.next <= now) { // the engine was off at its time, and looks at it on the next minute
    return ['busy', `It was due ${dayTime(sub.trigger.next, now)}. The engine gets to it within a minute.`];
  }
  return ['', `Waiting. It runs next ${dayTime(sub.trigger.next, now)} (${until(sub.trigger.next, now)}).`];
}

function lastLine(sub, now) {
  if (!sub.last) return 'It hasn\'t run yet.';
  const at = capital(dayTime(sub.last.at, now));
  if (sub.last.skipped) return `It skipped its last run: the engine was off for more than an hour past the time. (Noticed ${dayTime(sub.last.at, now)}.)`;
  const count = `It has run ${sub.runs} time${sub.runs === 1 ? '' : 's'}.`;
  return sub.last.ok ? `${count} Last: ${at}, and it worked.` : `${count} Last: ${at}, and it failed. It's tried again, three times in all.`;
}

function originLine(sub) {
  return sub.texted
    ? `Set up by text. To remove it, text the bot: cancel ${sub.name}`
    : 'Set up by hand, in the pipelines file on the Mac. It can only be changed there.';
}

/** A finished one, in one sentence. */
function finishedLine(sub, now) {
  const ended = !sub.last ? 'It never ran.' : sub.last.ok ? `It ran ${dayTime(sub.last.at, now)}, and it worked.` : `It was tried ${dayTime(sub.last.at, now)}, and it failed.`;
  return `"${sub.label}": ${whenLine(sub).toLowerCase()} ${ended}`;
}

function card(sub, me, now) {
  const [mood, sentence] = nowLine(sub, now);
  const here = stepNow(sub);
  const steps = el('ol', 'steps');
  stepNames(sub).forEach((name, i) => steps.append(el('li', i < here ? 'past' : i === here ? 'here' : '', name)));
  const title = el('h3', '', sub.label);
  if (sub.texted) title.append(el('span', 'number', sub.name));
  const fact = (name, words) => el('li', '', el('b', '', name), words);
  return el('div', 'card', title,
    el('ul', 'facts', fact('When', whenLine(sub)), fact('What', whatLine(sub)), fact('Where', whereLine(sub, me))),
    el('p', `now ${mood}`, sentence), steps,
    el('p', 'small', lastLine(sub, now)), el('p', 'small', originLine(sub)));
}

// ---- The "Yours" view

function resultWords(result) {
  if (result === 'sent') return 'sent';
  if (result === 'unknown') return 'may not have gone out (Messages didn\'t confirm it, so it wasn\'t sent again)';
  return `not sent: ${result}`;
}

function showMine(data) {
  const box = $('mine');
  const running = data.subroutines.filter((s) => s.stage !== 'done');
  const finished = data.subroutines.filter((s) => s.stage === 'done');
  const label = (name) => (data.subroutines.find((s) => s.name === name) || { label: name }).label;
  const parts = [];

  if (data.stopped) parts.push(el('p', 'notice', 'You texted STOP, so nothing is being sent to you. Text START to get your texts again.'));

  parts.push(el('h2', '', running.length ? `Running now (${running.length})` : 'Running now'));
  if (running.length) {
    running.forEach((sub) => parts.push(card(sub, data.name, data.now)));
  } else if (data.can_text) {
    parts.push(el('div', 'notice', 'Nothing is scheduled for you. To set one up, text the bot something like:',
      el('span', 'say', 'remind me at 10 pm tomorrow to buy groceries')));
  } else {
    parts.push(el('p', 'notice', 'Nothing is scheduled for you. Setting one up by text isn\'t switched on for you yet on this Mac.'));
  }

  if (data.waiting.length) {
    parts.push(el('h2', '', 'Written, waiting to be sent'));
    data.waiting.forEach((item) => parts.push(el('p', '', `"${label(item.from)}", written ${dayTime(item.since, data.now)}.`)));
  }

  if (data.recent.length) {
    parts.push(el('h2', '', 'Texts sent to you lately'));
    const rows = el('table');
    [...data.recent].reverse().forEach((r) => rows.append(el('tr', '', el('td', '', capital(dayTime(r.at, data.now))),
      el('td', '', `"${label(r.from)}": ${resultWords(r.result)}`))));
    parts.push(rows);
  }

  if (finished.length) {
    parts.push(el('h2', '', 'Finished'));
    [...finished].reverse().forEach((sub) => parts.push(el('p', '', finishedLine(sub, data.now))));
  }

  if (data.unowned.length) {
    parts.push(el('h2', '', 'Belonging to no one'), el('p', 'small',
      'You see these because your account is the operator\'s. They were written by hand in the pipelines file and aren\'t anyone\'s own.'));
    data.unowned.forEach((sub) => parts.push(card(sub, data.name, data.now)));
  }
  box.replaceChildren(...parts);
}

// ---- The "What you can set up" view

function showKinds(kinds) {
  const parts = [el('h2', '', 'What you can ask for by text'),
    el('p', 'small', 'Text the bot in your own words. It answers with exactly what it set, and a number to cancel it by.')];
  kinds.by_text.forEach((kind) => parts.push(el('div', 'card', el('h3', '', kind.title), el('p', '', kind.what),
    el('p', 'small', 'For example, text:'), el('span', 'say', kind.example))));

  parts.push(el('h2', '', 'Managing yours by text'));
  const commands = el('table');
  kinds.commands.forEach((c) => commands.append(el('tr', '', el('td', '', el('code', '', c.text)), el('td', '', c.does))));
  parts.push(commands);

  parts.push(el('h2', '', 'What every subroutine is made of'), el('p', 'small',
    'Three parts: what starts it, what it produces, and where that goes. By text you get the combinations above. '
    + 'Written by hand on the Mac (in pipelines.json), any combination works, and it runs by the same rules.'));
  const names = { trigger: 'What starts it', process: 'What it produces', output: 'Where it goes' };
  for (const part of ['trigger', 'process', 'output']) {
    const rows = el('table');
    Object.entries(kinds.parts[part]).forEach(([type, about]) => rows.append(el('tr', '', el('td', '', el('code', '', type)), el('td', '', about))));
    parts.push(el('h3', '', names[part]), rows);
  }
  $('view-kinds').replaceChildren(...parts);
}

// ---- Signing in, and keeping the page fresh

async function ask(path, body) {
  const token = localStorage.getItem(TOKEN_KEY);
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: response.status, data: await response.json() };
}

function signedIn(yes) {
  $('sign-in').hidden = yes;
  $('mine').hidden = !yes;
  $('sign-out').hidden = !yes;
}

async function refresh() {
  if (!localStorage.getItem(TOKEN_KEY)) return signedIn(false);
  let answer;
  try {
    answer = await ask('/api/me');
  } catch {
    return undefined; // the engine is restarting; the next refresh tries again
  }
  if (answer.status === UNAUTHORIZED) { // the sign-in ended (they last 30 days, and a restart ends them all)
    localStorage.removeItem(TOKEN_KEY);
    return signedIn(false);
  }
  signedIn(true);
  return showMine(answer.data);
}

$('sign-in').addEventListener('submit', async (event) => {
  event.preventDefault();
  const error = $('sign-in-error');
  error.hidden = true;
  const { status, data } = await ask('/api/sign-in', { number: $('number').value, password: $('password').value });
  $('password').value = '';
  if (!data.token) {
    error.textContent = data.error || `Something went wrong (${status}).`;
    error.hidden = false;
    return;
  }
  localStorage.setItem(TOKEN_KEY, data.token);
  refresh();
});

$('sign-out').addEventListener('click', async () => {
  await ask('/api/sign-out', {}).catch(() => {});
  localStorage.removeItem(TOKEN_KEY);
  signedIn(false);
});

function tab(name) {
  for (const other of ['mine', 'kinds']) {
    $(`view-${other}`).hidden = other !== name;
    $(`tab-${other}`).classList.toggle('on', other === name);
  }
}
$('tab-mine').addEventListener('click', () => tab('mine'));
$('tab-kinds').addEventListener('click', () => tab('kinds'));

ask('/api/kinds').then(({ data }) => showKinds(data));
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
