// The page. "My Subroutines" asks the engine for the signed-in person's reminders and lists them:
// what each sends, when it next sends, and how the last one went. "Create a Subroutine" makes one
// from a template's fill-in-the-blank sentence. "Subroutine Templates" describes each kind you
// can set up, and can create one too. Everything is put on the page as text.
"use strict";

const KEY = "subroutiner:token";
// On this Mac the engine served the page itself; anywhere else (GitHub Pages), ask the public
// server through Tailscale Funnel.
const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
const ENGINE = LOCAL ? "" : "https://hanmos-mac-studio.tail6c4683.ts.net/subroutiner";
const OK = 200, SIGNED_OUT = 401;
const byId = (id) => document.getElementById(id);
let signedIn = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function ask(path, body) {
  const headers = { Authorization: "Bearer " + (localStorage.getItem(KEY) || "") };
  const response = await fetch(ENGINE + path, body ? { method: "POST", headers, body: JSON.stringify(body) } : { headers });
  return { status: response.status, data: await response.json().catch(() => ({})) };
}

// ---- My Subroutines ---------------------------------------------------------------------------

// "2026-12-16T07:00" -> "tomorrow, 7:00 AM", counted from the engine's own clock.
function when(stamp, now) {
  const at = new Date(stamp);
  const days = Math.round((new Date(stamp.slice(0, 10)) - new Date(now.slice(0, 10))) / 86400000);
  const time = at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const day = { "-1": "yesterday", 0: "today", 1: "tomorrow" }[days]
    || at.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  return day + ", " + time;
}

const RESULTS = { sent: "sent", missed: "not sent: it was over an hour late", unsure: "may not have gone out",
  refused: "not sent: textbot refused it", "not linked to textbot": "not sent: texting isn't connected yet" };

function row(reminder, now) {
  const line = el("div", undefined, "row");
  line.append(el("span", "#" + reminder.id, "number"));
  const sends = el("div", undefined, "sends");
  reminder.sends.forEach((words) => sends.append(el("p", words)));
  line.append(sends);
  const right = el("div", undefined, "when");
  if (reminder.state === "set") right.append(el("b", "Next: " + when(reminder.next, now)));
  if (reminder.state === "not set yet") right.append(el("b", "Waiting for your yes"));
  const last = reminder.sent[reminder.sent.length - 1];
  if (last) right.append(el("span", "Last: " + when(last.at, now) + ", " + (RESULTS[last.result] || last.result), last.result === "sent" ? "" : "bad"));
  line.append(right);
  return line;
}

function showMine(data) {
  const box = byId("mine");
  box.replaceChildren();
  if (data.stopped) box.append(el("p", "You texted STOP, so nothing is being sent to you. Text START to turn it back on.", "notice"));
  const running = data.reminders.filter((r) => r.state === "set");
  const waiting = data.reminders.filter((r) => r.state === "not set yet" && r.sends.length);
  const over = data.reminders.filter((r) => r.state === "finished" || r.state === "cancelled");
  box.append(el("h2", "Running now (" + running.length + ")"));
  if (!running.length) {
    const none = el("p", "Nothing is running. ", "small");
    const create = el("a", "Create one");
    create.href = "#create";
    none.append(create, document.createTextNode(", or text the bot what to send you and when."));
    box.append(none);
  }
  running.forEach((r) => box.append(row(r, data.now)));
  if (waiting.length) {
    box.append(el("h2", "Drafted, waiting for your yes (" + waiting.length + ")"));
    waiting.forEach((r) => box.append(row(r, data.now)));
  }
  if (over.length) {
    box.append(el("h2", "Finished or cancelled"));
    over.forEach((r) => box.append(el("p", "#" + r.id + " (" + r.state + "): " + r.sends.join("; "), "old")));
  }
}

// ---- The blanks --------------------------------------------------------------------------------
// Each blank is its parameter's own picker. say() is the choice as written in a text to the bot
// ("" when nothing is chosen yet), and value() is the same choice as the engine keeps it.

function blankFor(parameter, choose) {
  return { time: timePicker, days: daysPicker, text: textBlank }[parameter.picker](parameter, choose);
}

const pad = (n) => String(n).padStart(2, "0");

// Hour, minute and AM/PM, starting at 7:00 AM.
function timePicker(parameter, choose) {
  const box = el("span", undefined, "time");
  const select = (label, values, start) => {
    const pick = el("select", undefined, "blank");
    pick.setAttribute("aria-label", label);
    values.forEach((value) => pick.append(new Option(value, value)));
    pick.value = start;
    pick.addEventListener("change", choose);
    return pick;
  };
  const hour = select("hour", Array.from({ length: 12 }, (_, i) => String(i + 1)), "7");
  const minute = select("minute", Array.from({ length: 60 }, (_, i) => pad(i)), "00");
  const half = select("AM or PM", ["AM", "PM"], "AM");
  // Reminders follow this Mac's clock, which is on US Eastern Time. Fixed words for now.
  box.append(hour, el("span", ":", "colon"), minute, half, el("span", "US Eastern Time", "zone"));
  box.say = () => hour.value + (minute.value === "00" ? "" : ":" + minute.value) + " " + half.value.toLowerCase();
  box.value = () => ({ time: pad(Number(hour.value) % 12 + (half.value === "PM" ? 12 : 0)) + ":" + minute.value });
  return box;
}

// Words you type, starting from the template's example. An <input> already has a .value (its
// text), so the blank is a span around it.
function textBlank(parameter, choose) {
  const words = el("input", undefined, "blank words");
  words.type = "text";
  words.value = parameter.example;
  words.maxLength = parameter.max;
  words.setAttribute("aria-label", parameter.name);
  words.addEventListener("input", choose);
  const box = el("span");
  box.append(words);
  box.say = () => words.value.split(/\s+/).filter(Boolean).join(" ");
  box.value = () => ({ text: box.say() });
  return box;
}

// Every day of the week, any of them, or one date instead.
const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

function daysWords(on) {
  if (on.length === 7) return "every day";
  if (on.join() === DAYS.slice(0, 5).join()) return "every weekday";
  const names = on.map((day) => day.slice(0, 3));
  return names.length ? "every " + (names.length === 1 ? on[0] : names.slice(0, -1).join(", ") + " and " + names[names.length - 1]) : "";
}

function daysPicker(parameter, choose) {
  const box = el("span", undefined, "days");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "days");
  const toggle = (button, on) => button.setAttribute("aria-pressed", String(on));

  // One date or the days of the week: whichever isn't in use is greyed out.
  let once = false;
  const useOnce = (on) => {
    once = on;
    toggle(oneDate, on);
    days.forEach((button) => button.classList.toggle("off", on));
    date.classList.toggle("off", !on);
    choose();
  };

  const days = DAYS.map((day, i) => {
    const button = el("button", day.slice(0, 2).replace(/^./, (c) => c.toUpperCase()), "day");
    button.type = "button";
    button.setAttribute("aria-label", day);
    toggle(button, i < 5);
    button.addEventListener("click", () => {
      if (once) {      // back from one date: the day tapped is on
        toggle(button, true);
        useOnce(false);
      } else {
        toggle(button, button.getAttribute("aria-pressed") !== "true");
        choose();
      }
    });
    return button;
  });
  const oneDate = el("button", "one date", "day wide");
  oneDate.type = "button";
  oneDate.addEventListener("click", () => useOnce(!once));
  const date = el("input", undefined, "date");
  date.type = "date";
  const tomorrow = new Date(Date.now() + 86400000);
  date.value = date.min = [tomorrow.getFullYear(), pad(tomorrow.getMonth() + 1), pad(tomorrow.getDate())].join("-");
  date.setAttribute("aria-label", "the date");
  const pickDate = () => { if (!once) useOnce(true); };      // using the date box means one date
  date.addEventListener("pointerdown", pickDate);
  date.addEventListener("focus", pickDate);
  date.addEventListener("change", choose);

  const on = () => DAYS.filter((_, i) => days[i].getAttribute("aria-pressed") === "true");
  box.append(...days, oneDate, date);
  useOnce(false);
  box.say = () => {
    if (once) return date.value ? "on " + new Date(date.value + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
    return daysWords(on());
  };
  box.value = () => (once ? { date: date.value } : { days: on().map((day) => day.slice(0, 3)) });
  return box;
}

// ---- A template's sentence, and making one from it ---------------------------------------------

// The sentence with a picker in each blank. watch(fn) runs fn now and on every change.
function filler(template) {
  const parameters = Object.fromEntries(template.parameters.map((p) => [p.name, p]));
  const sentence = el("p", undefined, "sentence");
  const picks = {}, watchers = [];
  const changed = () => watchers.forEach((fn) => fn());
  template.sentence.forEach((part) => {
    if (typeof part === "string") sentence.append(document.createTextNode(part));
    else sentence.append(picks[part.blank] = blankFor(parameters[part.blank], changed));
  });
  return {
    sentence,
    watch: (fn) => { watchers.push(fn); fn(); },
    missing: () => Object.keys(picks).filter((name) => !picks[name].say()),
    say: () => template.say.replace(/\{(\w+)\}/g, (_, name) => picks[name].say()),
    entry: () => Object.assign({}, ...Object.values(picks).map((pick) => pick.value())),
  };
}

// The sentence and a button that makes it into a subroutine of yours, set at once.
function creator(template, label) {
  const fill = filler(template);
  const box = el("div", undefined, "creator");
  const button = el("button", label, "make");
  button.type = "button";
  const result = el("p", undefined, "result");
  result.hidden = true;
  const tell = (words, bad, link) => {
    result.replaceChildren(document.createTextNode(words + " "));
    if (link) {
      const a = el("a", link.text);
      a.href = link.href;
      result.append(a);
    }
    result.classList.toggle("bad", bad);
    result.hidden = false;
  };
  fill.watch(() => {
    const missing = fill.missing();
    button.disabled = missing.length > 0;
    button.title = missing.length ? "Fill in the " + missing.join(" and ") + " first" : "";
  });
  button.addEventListener("click", async () => {
    if (!localStorage.getItem(KEY)) return tell("Sign in first.", true, { text: "Sign in", href: "#create" });
    button.disabled = true;
    const answer = await ask("/api/create", { entries: [fill.entry()] });
    button.disabled = false;
    if (answer.status === OK) {
      tell("Set. " + answer.data.words, false, { text: "See it in My Subroutines", href: "#mine" });
      refresh();
    } else if (answer.status === SIGNED_OUT) {
      localStorage.removeItem(KEY);
      tell("Your sign-in ended. Sign in again first.", true, { text: "Sign in", href: "#create" });
      refresh();
    } else {
      tell("Not set: " + (answer.data.error || "something went wrong. Try again."), true);
    }
  });
  box.append(fill.sentence, button, result);
  return { box, fill };
}

// ---- Subroutine Templates ----------------------------------------------------------------------
// Each template drawn as a technical document: its sentence (which can create one), then where
// you set one up, what starts it, what it takes, and what it does.

function field(label, ...contents) {
  const row = el("div", undefined, "field");
  const body = el("div");
  body.append(...contents);
  row.append(el("h3", label), body);
  return row;
}

function named(items) {
  return items.map((item) => {
    const p = el("p");
    p.append(el("b", item.name || item.where), document.createTextNode(": " + (item.what || item.how)));
    return p;
  });
}

function templateDoc(template) {
  const doc = el("article", undefined, "doc");
  const { box, fill } = creator(template, "Create Now");
  const say = el("code", undefined, "say");
  fill.watch(() => {
    const missing = fill.missing();
    say.textContent = missing.length ? "(fill in the " + missing.join(" and ") + ")" : fill.say();
  });

  const table = el("div", undefined, "parameters");
  template.parameters.forEach((p) => {
    const row = el("div", undefined, "parameter");
    row.append(el("code", p.name), el("p", p.what), el("p", p.values, "small"));
    table.append(row);
  });
  if (template.limits) table.append(el("p", template.limits, "small"));

  const manage = template.manage.map(([words, what]) => {
    const p = el("p");
    p.append(el("code", words, "inline"), document.createTextNode(" " + what));
    return p;
  });

  doc.append(el("h2", template.name), el("p", template.what), box,
    el("p", "Or text the bot something like:", "small"), say,
    field("Set up from", ...named(template.set_up)),
    field("Inputs", ...named(template.inputs)),
    field("Parameters", table),
    field("Outputs", ...named(template.outputs)),
    field("Change or stop it, by text", ...manage));
  return doc;
}

let templates;     // fetched once: the templates don't change while the page is open
const getTemplates = () => (templates = templates || ask("/api/templates").then((answer) => answer.data));

// The list: each template's name and an arrow to its own page (#templates/<id>).
async function showList() {
  const list = byId("templates");
  if (list.dataset.drawn) return;
  list.dataset.drawn = "yes";
  (await getTemplates()).forEach((template) => {
    const item = el("a", undefined, "entry");
    item.href = "#templates/" + template.id;
    item.append(el("span", template.name), el("span", "→", "arrow"));
    item.querySelector(".arrow").setAttribute("aria-hidden", "true");
    list.append(item);
  });
}

// One template's page. Each is drawn once, so what you filled in stays while the page is open.
const drawn = {};
async function showOne(id) {
  const template = (await getTemplates()).find((t) => t.id === id);
  const box = byId("template");
  if (!template) return box.replaceChildren(el("p", "There's no template here.", "small"));
  drawn[id] = drawn[id] || templateDoc(template);
  box.replaceChildren(drawn[id]);
}

async function drawOnce(id, draw) {
  const box = byId(id);
  if (box.dataset.drawn) return;
  box.dataset.drawn = "yes";
  (await getTemplates()).forEach((template) => box.append(draw(template)));
}

const createCard = (template) => {
  const card = el("article", undefined, "doc");
  card.append(el("h2", template.name), el("p", template.what), creator(template, "Create").box);
  return card;
};

// ---- Which view, and signing in ------------------------------------------------------------------

// Which view shows comes from the address (#mine, #create, #templates or #templates/<id>), so a
// reload keeps it.
const VIEWS = ["mine", "create", "templates"];
const where = () => location.hash.slice(1).split("/");
const view = () => (VIEWS.includes(where()[0]) ? where()[0] : "mine");

function show() {
  const name = view();
  VIEWS.forEach((other) => {
    byId("view-" + other).hidden = other !== name;
    byId("go-" + other).classList.toggle("on", other === name);
  });
  // Signing in goes where it's needed: under My Subroutines or Create, while signed out.
  const signing = byId("signing");
  signing.hidden = signedIn || name === "templates";
  if (!signing.hidden) byId("view-" + name).querySelector(".slot").append(signing);
  byId("mine").hidden = byId("create").hidden = byId("sign-out").hidden = !signedIn;
  if (name === "templates") {
    const id = where()[1];
    byId("template-list").hidden = Boolean(id);
    byId("template-one").hidden = !id;
    if (id) showOne(id); else showList();
  }
  if (name === "create" && signedIn) drawOnce("create", createCard);
}

async function refresh() {
  const mine = localStorage.getItem(KEY) ? await ask("/api/me") : { status: SIGNED_OUT };
  if (mine.status !== OK) localStorage.removeItem(KEY);
  signedIn = mine.status === OK;
  show();
  if (signedIn) showMine(mine.data);
}

window.addEventListener("hashchange", show);
byId("sign-out").addEventListener("click", async () => {
  await ask("/api/sign-out", {});
  localStorage.removeItem(KEY);
  refresh();
});
byId("sign-in").addEventListener("submit", async (event) => {
  event.preventDefault();
  const answer = await ask("/api/sign-in", { number: byId("number").value, password: byId("password").value });
  byId("sign-in-error").hidden = answer.status === OK;
  byId("sign-in-error").textContent = answer.data.error || "";
  if (answer.status === OK) {
    localStorage.setItem(KEY, answer.data.token);
    byId("password").value = "";
    refresh();
  }
});
show();
refresh();
setInterval(refresh, 15000);
