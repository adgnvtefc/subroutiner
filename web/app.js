// The page. It asks the engine for the signed-in person's reminders and lists them: what each
// sends, when it next sends, and how the last one went. Everything is put on the page as text.
"use strict";

const KEY = "subroutiner:token";
const OK = 200;
const byId = (id) => document.getElementById(id);

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function ask(path, body) {
  const headers = { Authorization: "Bearer " + (localStorage.getItem(KEY) || "") };
  const response = await fetch(path, body ? { method: "POST", headers, body: JSON.stringify(body) } : { headers });
  return { status: response.status, data: await response.json().catch(() => ({})) };
}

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
  if (!running.length) box.append(el("p", "Nothing is running. Text the bot what to send you and when; examples are under “What you can set up”.", "small"));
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

async function showKinds() {
  const box = byId("view-kinds");
  const kinds = (await ask("/api/kinds")).data;
  box.replaceChildren();
  kinds.forEach((kind) => {
    box.append(el("h2", kind.name), el("p", kind.what), el("p", "Text the bot something like:", "small"));
    kind.examples.forEach((example) => box.append(el("code", example, "say")));
  });
  box.append(el("h2", "Other things you can text"));
  [["what reminders do I have?", "Lists them, with their numbers."],
    ["change #2 to 8 am / cancel #2", "Changes or cancels one. You are shown the change and asked to say yes."],
    ["STOP", "Nothing more is sent to you until you text START."]].forEach(([words, what]) => {
    box.append(el("code", words, "say"), el("p", what, "small"));
  });
}

async function refresh() {
  const signedIn = Boolean(localStorage.getItem(KEY));
  const mine = signedIn ? await ask("/api/me") : { status: 401 };
  if (mine.status !== OK) localStorage.removeItem(KEY);
  byId("sign-in").hidden = mine.status === OK;
  byId("mine").hidden = byId("sign-out").hidden = mine.status !== OK;
  if (mine.status === OK) showMine(mine.data);
}

function tab(name) {
  ["mine", "kinds"].forEach((other) => {
    byId("view-" + other).hidden = other !== name;
    byId("tab-" + other).classList.toggle("on", other === name);
  });
  if (name === "kinds") showKinds();
}

byId("tab-mine").addEventListener("click", () => tab("mine"));
byId("tab-kinds").addEventListener("click", () => tab("kinds"));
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
refresh();
setInterval(refresh, 15000);
