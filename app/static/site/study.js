// 학습·시험 화면의 소리, 녹음, 단계. app.js 다음에 읽는다. 말하기 점수는 서버가 매기고,
// 쓰기 점수는 지금까지와 똑같은 셈법으로 여기서 매겨 서버에 보낸다. 받아쓴 글자는 항상 글자로만 넣는다.
const make = (tag, cls, text, lang) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; if (lang) el.lang = lang; return el; };
const level = (n) => n >= 85 ? "good" : n >= 65 ? "fair" : "bad";
const later = () => change.last?.updateCallbackDone ?? Promise.resolve();
const warn = (text, el) => { $(".remind").textContent = text; if (text && el) shake(el); };
const label = (button, text) => { button.lastElementChild.textContent = text; };
function progress(n, total) {
  const bar = $("[data-bar]");
  bar.setAttribute("aria-valuenow", n);
  bar.firstElementChild.style.setProperty("--p", n && Math.max(5, (n / total) * 100)); // 너무 짧으면 둥근 끝이 찌그러져 보임
  $("[data-count-now]").textContent = `${n} / ${total}`;
}

/* ── 소리는 한 번에 하나만: 듣기, 내 녹음, 마이크 ── */
let voice = null, stopMic = null;
const stops = new Set();
const quiet = () => { stops.forEach((stop) => stop()); voice?.pause(); voice = null; stopMic?.(); };
addEventListener("pagehide", quiet);

/* 서버에 물어보기. 로그인이 풀리면 JSON 대신 로그인 화면이 온다 */
async function ask(url, options) {
  let response;
  try { response = await fetch(url, options); } catch { throw new Error("인터넷 연결을 확인하고 다시 해 주세요."); }
  const data = (response.headers.get("Content-Type") || "").includes("application/json") ? await response.json().catch(() => null) : null;
  if (!data) throw new Error("로그인이 풀렸거나 연결이 끊겼어요. 화면을 새로고침해 주세요.");
  if (!response.ok || !data.success) throw Object.assign(new Error(data.error || "처리하지 못했어요. 다시 해 주세요."), { status: response.status });
  return data;
}
const send = (url, data, token) => ask(url, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": token }, body: JSON.stringify(data) });
function sendVoice(url, blob, fields) {
  const body = new FormData();
  body.append("audio", blob, "recording.webm");
  for (const [k, v] of Object.entries(fields)) body.append(k, v);
  return ask(url, { method: "POST", body });
}

/* 말하기: 누르면 녹음, 다시 누르거나 시간이 다 되면 끝 */
function setupMic(button, hear, done, limit = 20) {
  const busy = (on) => button.setAttribute("aria-busy", on);
  let run = 0, rec = null, timer, finish = null, last = null;
  const clear = () => {
    clearInterval(timer); rec?.stream.getTracks().forEach((t) => t.stop());
    rec = finish = stopMic = null; busy(false); delete button.dataset.on; label(button, button.dataset.idle);
  };
  const cancel = () => { run++; clear(); };
  async function start() {
    quiet(); warn("");
    const me = ++run, parts = [];
    stopMic = cancel; label(button, "마이크를 허용해 주세요");
    let stream = null;
    try { stream = window.MediaRecorder && await navigator.mediaDevices?.getUserMedia({ audio: true }); } catch {}
    if (me !== run) return stream?.getTracks().forEach((t) => t.stop());
    if (!stream) { clear(); return warn("마이크를 쓸 수 없어요. 주소창 옆에서 마이크를 허용한 뒤 다시 눌러 주세요.", button); }
    rec = new MediaRecorder(stream); rec.ondataavailable = (e) => parts.push(e.data); rec.start();
    let left = limit;
    const show = () => label(button, `다 말했으면 눌러요 (${left}초)`);
    button.dataset.on = ""; show();
    timer = setInterval(() => { left--; show(); if (!left) finish(); }, 1000);
    finish = async () => {
      finish = null; clearInterval(timer); delete button.dataset.on; busy(true); label(button, "점수를 매기고 있어요");
      const r = rec;
      if (r.state === "recording") await new Promise((ok) => { r.onstop = ok; r.stop(); }); // 마이크가 빠지면 이미 멈춰 있음
      r.stream.getTracks().forEach((t) => t.stop());
      const recording = new Blob(parts, { type: r.mimeType || "audio/webm" });
      let data = null, error = null;
      try { data = await hear(recording); } catch (e) { error = e; }
      if (me !== run) return;
      if (last) URL.revokeObjectURL(last);
      last = URL.createObjectURL(recording);
      clear(); done(data, last, error);
    };
  }
  button.addEventListener("click", () => { if (button.getAttribute("aria-busy") !== "true") finish ? finish() : stopMic !== cancel && start(); });
  return cancel;
}

/* 지금 단계만 보여 주는 순서 표시 */
function setupFlow(list) {
  const steps = $$("li", list), slide = make("li", "slide");
  slide.setAttribute("aria-hidden", "true"); list.prepend(slide);
  const place = () => {
    const t = $("[aria-current]", list);
    if (!t?.offsetWidth) return;
    list.style.setProperty("--x", t.offsetLeft + "px"); list.style.setProperty("--w", t.offsetWidth + "px"); list.classList.add("moves");
  };
  new ResizeObserver(place).observe(list);
  return (i) => { steps.forEach((s, j) => { i === j ? s.setAttribute("aria-current", "step") : s.removeAttribute("aria-current"); s.classList.toggle("done", j < i); }); place(); };
}

function voiceButton(recording) {
  const b = make("button", "btn sm white", "내 말 듣기"); b.type = "button";
  b.addEventListener("click", () => { quiet(); voice = new Audio(recording); voice.play().catch(() => warn("녹음을 들을 수 없어요.")); });
  return b;
}
// 말하거나 쓴 뒤에 나오는 결과: 들린 말, 점수, 자세한 내용, 맞은·빠진·더한 말
function tell(box, { score, text, note, details, words, recording }) {
  const top = make("div", "told-top"), side = make("div", "told-side");
  if (text != null) top.append(make("p", "en-s", text || "안 들렸어요", text ? "en" : "ko"));
  if (score != null) side.append(make("b", "mark " + level(score), `${score}점`));
  if (recording) side.append(voiceButton(recording));
  top.append(side); box.replaceChildren(top);
  if (note) box.append(make("p", "small", note));
  if (details) box.append(make("p", "small sub", String(details).replace(/\s*\n\s*/g, ", ")));
  for (const [name, list, cls] of words ?? []) {
    if (!list?.length) continue;
    const p = make("p", "bits"); p.append(make("span", "small sub", name), make("span", cls, list.join(cls ? " " : ", "), "en")); box.append(p);
  }
  box.hidden = false;
  box.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" }); // 아래 단추에 가려지지 않게
}

/* ── VOCA 단어 하나 ── */
function sameness(a, b) { // 글자가 얼마나 같은지 0~1
  let d = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const n = [i];
    for (let j = 1; j <= b.length; j++) n[j] = Math.min(d[j] + 1, n[j - 1] + 1, d[j - 1] + (a[i - 1] !== b[j - 1]));
    d = n;
  }
  const longest = Math.max(a.length, b.length);
  return longest ? 1 - d[b.length] / longest : 0;
}
function similarity(a, b) { // 단어 점수 0~100. 예전 화면과 같은 셈법
  return a === b ? 100 : !a.length || !b.length ? 0 : Math.round(sameness(a, b) * 100);
}

function setupWord(main, it) {
  const exam = main.dataset.word === "exam", steps = exam ? ["say", "write", "end"] : ["listen", "say", "write", "end"];
  const words = $("[data-words]"), card = $(".card"), pic = $(".card-pic"), listen = $("[data-listen]"), speak = $("[data-speak]"), told = $("[data-told]"), form = $("#write"), { en, ko } = form.elements;
  const next = $("[data-next]"), list = $("[data-list]"), flow = setupFlow($(".flow")), credit = $(".speech-recording-credit");
  let step = 0, completedListens = 0, tries = 0, warned = false, saving = false, moving = false, result = null;
  const got = { say: 0 }, now = () => steps[step];
  const block = () => now() === "listen" && completedListens < 2 ? "두 번 들으면 넘어갈 수 있어요." : now() === "say" && !tries ? "먼저 소리 내어 말해 주세요." : "";
  const gate = () => { next.setAttribute("aria-disabled", !!block()); warn(""); };

  function draw() {
    const end = now() === "end", box = make("div", "word");
    box.append(make("p", "en-xl" + (it.word.length > 8 ? " long" : ""), exam && !end ? "?" : it.word, "en"),
      make("p", "h2", !end && exam ? (step ? "들은 단어를 써 보세요" : "잘 듣고 따라 말해 보세요") : it.meaning));
    if (!end && !exam) { box.classList.add("mask"); box.setAttribute("aria-hidden", "true"); }
    if (end) box.append(make("span", "badge" + (result.ok ? " pass" : ""), result.text));
    words.replaceChildren(box);
    card.classList.toggle("low", now() === "write");
    card.classList.toggle("mid", end || now() === "say");
    card.classList.toggle("masked", !end && !exam);
    listen.hidden = end || (exam && step > 0); speak.hidden = now() !== "say"; form.hidden = now() !== "write"; $("[data-tiles]").hidden = !end;
    told.hidden = true; if (list) list.hidden = !end;
    if (credit) credit.hidden = listen.hidden;
    const share = $("[data-share]"); if (share) share.hidden = !end;
    if (exam && end) { pic.src = it.picture; }
    flow(step);
    next.textContent = now() === "write" ? "제출" : end ? it.nextLabel : "다음";
    gate();
  }
  function go(to) {
    quiet(); moving = true;
    change(() => { step = to; moving = false; draw(); }, "", { card: ".card", "card-pic": ".card-pic", words: ".card-text" });
    if (steps[to] === "write" && matchMedia("(hover: hover)").matches) later().then(() => en.focus({ preventScroll: true }));
    later().then(() => { scrollTo({ top: 0 }); if (now() === "end" && result.ok) pop(pic, 12, 110); });
  }

  const player = new window.VICSpeechPlayer({
    audioRate: it.rate, audioUrl: it.audio,
    onState(state, message) {
      listen.toggleAttribute("data-on", state === "loading" || state === "playing");
      if (state === "error") warn(message, listen);
      if (state !== "ended") return;
      completedListens++;
      label(listen, completedListens < 2 ? "한 번 더 들어 보세요" : "다시 듣기");
      gate();
    },
  });
  const stopPlayer = () => { if ("on" in listen.dataset) player.stop(); };
  stops.add(stopPlayer);
  listen.addEventListener("click", () => { if ("on" in listen.dataset) return player.stop(); quiet(); warn(""); player.play(); });

  setupMic(speak, (recording) => sendVoice(it.hear, recording, { word: it.word }), (data, recording, error) => {
    tries++;
    if (data) {
      const score = Math.trunc(data.accuracy);
      got.say = exam ? score : Math.max(got.say, score); // 학습은 높은 점수, 시험은 마지막 점수
      tell(told, { score, text: data.transcribed_text ?? "", details: data.details, recording });
    } else tell(told, { note: error.status === 500 ? "점수를 매기지 못했어요. 다시 말하거나 그대로 넘어갈 수 있어요." : error.message, recording });
    if (!exam && tries > 1) speak.hidden = true; // 학습은 다시 말하기 한 번만
    else { speak.dataset.idle = "한 번 더 말하기"; label(speak, speak.dataset.idle); }
    gate();
  });

  async function submit() {
    if (saving || moving) return; // 빠르게 두 번 눌러도 한 번만 냄
    const bad = [en, ko].filter((el) => { const p = problem(el); say(el, p); return p; });
    if (bad.length && !warned) { // 모르는 단어는 비워 둔 채로도 낼 수 있음
      warned = true; bad.forEach((el) => shake(el.closest(".box"))); bad[0].focus();
      return warn("빈 곳은 0점이에요. 그대로 내려면 한 번 더 눌러 주세요.");
    }
    got.en = similarity(en.value.trim().toLowerCase(), it.word.toLowerCase()); got.ko = similarity(ko.value.trim(), it.meaning);
    saving = true; next.setAttribute("aria-disabled", "true"); next.textContent = "저장하고 있어요";
    let data = null, problemText = "";
    try { data = await send(it.save, { ...it.payload, speaking_score: got.say, english_writing_score: got.en, korean_writing_score: got.ko }, it.token); }
    catch (e) { problemText = e.message; }
    saving = false; next.setAttribute("aria-disabled", "false"); next.textContent = "제출";
    if (!data) return warn("결과를 저장하지 못했어요. " + problemText, next);
    const ok = exam ? data.passed : data.status === 2;
    result = { ok, text: exam ? `${ok ? "합격" : "불합격"}, ${data.total_score}점` : ok ? "인증" : "학습중" };
    for (const k of ["say", "en", "ko"]) { const b = $(`[data-tile=${k}]`); b.textContent = `${got[k]}점`; b.className = "mark " + level(got[k]); }
    $("[data-mine=en]").textContent = en.value.trim(); $("[data-mine=ko]").textContent = ko.value.trim();
    go(step + 1);
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  form.addEventListener("input", (e) => { say(e.target, ""); warned = false; warn(""); });
  en.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); ko.focus(); } });
  ko.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); submit(); } });
  next.addEventListener("click", () => {
    if (moving) return;
    if (block()) return warn(block(), now() === "listen" ? listen : speak);
    if (now() === "write") return submit();
    if (now() === "end") return void (location.href = it.next);
    go(step + 1);
  });
  draw();
}

/* ── Village ── */
// 녹음 파일 듣기. 누르면 듣고, 다시 누르면 멈춤
function setupPlay(button, url, onFail) {
  button.addEventListener("click", () => {
    const mine = voice && voice.button === button;
    quiet();
    if (mine) return;
    warn("");
    const audio = voice = new Audio(url());
    audio.button = button;
    const end = () => { button.removeAttribute("data-on"); if (voice === audio) voice = null; };
    ["ended", "pause", "error"].forEach((type) => audio.addEventListener(type, end));
    button.setAttribute("data-on", "");
    audio.play().catch(() => { if (voice === audio) { end(); onFail ? onFail() : warn("소리를 들을 수 없어요. 잠시 뒤 다시 눌러 주세요.", button); } });
  });
}
// 녹음 파일이 없을 때만 브라우저 목소리로 읽음 (예전 화면과 같은 방법)
function setupRead(button, text, rate, sorry = "이 브라우저는 질문을 읽어 줄 수 없어요. 화면의 질문을 읽고 대답해 주세요.") {
  const synth = window.speechSynthesis;
  const off = () => button.removeAttribute("data-on");
  stops.add(() => { synth?.cancel(); off(); });
  const read = () => {
    quiet(); warn("");
    if (!synth) return warn(sorry);
    const line = new SpeechSynthesisUtterance(text());
    line.lang = "en-US"; line.rate = rate;
    line.voice = synth.getVoices().find((v) => v.lang === "en-US") ?? null;
    line.onstart = () => button.setAttribute("data-on", ""); line.onend = line.onerror = off;
    synth.speak(line);
  };
  button.addEventListener("click", () => "on" in button.dataset ? quiet() : read());
  return read;
}

const wordsOf = (text) => text.toLowerCase().replace(/[^a-z0-9'\s]/g, " ").split(/\s+/).filter(Boolean);
function writingScore(answer, text) { // 문장 점수: 맞은 낱말 35%, 순서 65%. 예전 화면과 같은 셈법
  const a = wordsOf(answer), b = wordsOf(text), extra = [...b], good = [], miss = [];
  for (const w of a) { const i = extra.indexOf(w); if (i < 0) miss.push(w); else { extra.splice(i, 1); good.push(w); } }
  const precision = b.length ? good.length / b.length : 0, recall = a.length ? good.length / a.length : 0;
  const words = precision + recall ? Math.round((2 * precision * recall / (precision + recall)) * 100) : 0;
  let d = Array.from({ length: b.length + 1 }, (_, j) => j);
  a.forEach((w, i) => { const n = [i + 1]; b.forEach((v, j) => { n[j + 1] = Math.min(d[j + 1] + 1, n[j] + 1, d[j] + (w !== v)); }); d = n; });
  const longest = Math.max(a.length, b.length), order = longest ? Math.round((1 - d[b.length] / longest) * 100) : 0;
  return { good, miss, extra, order, score: Math.max(0, Math.round(words * .35 + order * .65)) };
}
const bits = (good, miss, extra) => [["잘한 말", good, "good"], ["빠진 말", miss, "bad"], ["더한 말", extra, ""]];

function setupTalk(main, it) { // 대화 연습: 듣기, 두 문장 말하기, 바꿔 말하기, 쓰기
  const words = $("[data-words]"), photo = $("[data-photo]"), listen = $("[data-listen]"), example = $("[data-example]"), speak = $("[data-speak]"), told = $("[data-told]"), wrote = $("[data-wrote]"), form = $("#write"), en = $("#en"), help = $("[data-write-help]"), prev = $("[data-prev]"), next = $("[data-next]");
  let n = +main.dataset.talk - 1, saved = 0, timer;
  const talk = () => it.talks[n];
  function save() { // 열어 본 대화를 저장해야 다음에 이어서 할 수 있음
    clearTimeout(timer);
    if (saved === n + 1) return;
    timer = setTimeout(() => {
      const lesson = saved = n + 1;
      send(it.save, { village_number: it.village, lesson_number: lesson }, it.token).catch(() => { if (saved === lesson) saved = 0; });
    }, 250);
  }
  function draw() {
    const box = make("div", "talk"), t = talk();
    box.append(make("p", "bubble ask en-line", t.ask, "en"), make("p", "bubble say en-line", t.say, "en"));
    words.replaceChildren(box);
    photo.hidden = !t.picture; if (t.picture) photo.src = t.picture;
    $("[data-swaps]").replaceChildren(...t.words.map((w) => make("li", "b", w, "en")));
    form.reset(); told.hidden = true; warn("");
    prev.hidden = n === 0; next.textContent = n === it.talks.length - 1 ? "목록으로" : "다음 대화";
    progress(n + 1, it.talks.length);
    save();
  }
  function go(to) {
    quiet(); cancel(); history.replaceState(null, "", it.base + (to + 1));
    const move = to > n ? "next" : "prev"; n = to;
    change(() => { draw(); scrollTo({ top: 0 }); }, move, { card: ".stage", swap: ".stage .talk" });
  }
  setupPlay(listen, () => talk().audio); setupPlay(example, () => talk().example);
  listen.addEventListener("click", save); example.addEventListener("click", save); speak.addEventListener("click", save);
  const cancel = setupMic(speak, (recording) => sendVoice(it.hear, recording, { reference_text: talk().answer }), (data, recording, error) => {
    tell(told, data
      ? { score: data.accuracy, text: data.transcribed_text ?? "", note: data.feedback_summary, details: data.details, words: bits(data.matched_words, data.missing_words, data.extra_words), recording }
      : { note: error.message, recording });
  });
  const oops = (text) => { help.textContent = text; help.hidden = !text; };
  form.addEventListener("submit", (e) => {
    e.preventDefault(); save();
    if (!en.value.trim()) { oops("문장을 먼저 써 주세요."); shake(en.closest(".box")); return en.focus(); }
    const w = writingScore(talk().answer, en.value);
    tell(wrote, { score: w.score, details: `문장 순서 ${w.order}점`, words: bits(w.good, w.miss, w.extra),
      note: w.score >= 85 ? "문장을 거의 정확하게 썼어요." : w.score >= 65 ? "낱말 순서와 빠진 말을 조금만 더 다듬어 봐요." : "낱말 순서와 빠진 말을 다시 확인해 봐요." });
  });
  form.addEventListener("reset", () => { wrote.hidden = true; oops(""); });
  en.addEventListener("input", () => oops(""));
  prev.addEventListener("click", () => go(n - 1));
  next.addEventListener("click", () => n === it.talks.length - 1 ? void (location.href = it.back) : go(n + 1));
  draw();
}

function setupCourse(main, it) { // 과별 시험: 한 번 말하면 바로 제출. 점수와 순서는 서버가 정함
  const q = $("[data-q]"), log = $("[data-log]"), speak = $("[data-speak]");
  let state = it.state;
  function draw() {
    q.textContent = state.prompt; progress(state.revision + 1, state.question_count);
    log.hidden = !state.results.length;
    $("ol", log).replaceChildren(...[...state.results].reverse().map((r) => {
      const li = make("li", "row"), text = make("span", "row-text");
      text.append(make("span", "h3", r.prompt, "en"), make("span", "sub", "내 답 " + (r.response || "안 들렸어요")), make("span", "sub", "교재 답 " + r.expected));
      li.append(make("span", "row-no h3", r.lesson), text, make("span", "h3 mark " + (r.score >= state.pass_score ? "good" : "bad"), `${r.score}점`));
      return li;
    }));
  }
  setupRead($("[data-listen]"), () => state.prompt, it.rate);
  setupMic(speak, (recording) => sendVoice(it.send, recording, { revision: state.revision, csrf_token: it.token }), (data, recording, error) => {
    if (error) return warn(error.message, speak);
    if (data.completed || data.expired) { speak.setAttribute("aria-busy", "true"); return location.reload(); } // 결과 화면은 서버가 그림
    state = data; // 화면이 바뀌는 중에 다시 말해도 새 문제로 보냄
    change(draw, "next", { card: ".stage", swap: ".stage .talk" });
  });
  draw();
}

function setupFreeTalk(main, it) { // 종합 회화 진단: 선생님과 네 번 주고받고 바로 결과
  const chat = $("[data-chat]"), speak = $("[data-speak]");
  let n = 0, prompt = it.ask;
  const bubble = (cls, text, lang = "en") => { const li = make("li", "rowin"); if (cls === "ask") { const face = make("img", "who-face"); face.alt = ""; face.src = it.face; li.append(face); } li.append(make("p", `bubble ${cls} en-s`, text, lang)); chat.append(li); return li; };
  const down = () => scrollTo({ top: document.body.scrollHeight, behavior: calm.matches ? "auto" : "smooth" });
  const ask = () => { bubble("ask", prompt); progress(n + 1, it.total); down(); };
  const read = setupRead($("[data-listen]"), () => prompt, it.rate);
  const auto = () => stopMic || read(); // 벌써 말하고 있으면 끊지 않음
  setupMic(speak, (recording) => sendVoice(it.hear, recording, {}), (data, recording, error) => {
    if (error) return warn(error.message, speak);
    const li = data.transcribed_text ? bubble("say", data.transcribed_text) : bubble("say", "안 들렸어요", "ko"), tip = make("p", "tip small");
    tip.append(make("b", "mark " + level(data.turn_score), `${data.turn_score}점`), " " + data.turn_feedback); li.append(tip);
    if (!data.completed) { n = data.current_turn; prompt = data.next_prompt; ask(); setTimeout(auto, 350); return; }
    const done = $("[data-done]"), pic = $(".hero-pic", done);
    $("[data-level]").textContent = data.level_label; $("[data-total]").textContent = data.overall_score;
    $("[data-comment]").textContent = data.passed ? "인증을 통과했어요!" : "조금 더 연습해 봐요."; $("[data-advice]").textContent = data.level_feedback;
    if (!data.passed) { pic.removeAttribute("srcset"); pic.src = it.middle; }
    if (!data.saved) warn("결과를 저장하지 못했어요. 다시 진단해 주세요.");
    done.hidden = false; $(".study-low").hidden = true; down(); countUp($("[data-total]"));
    if (data.passed) setTimeout(() => pop(pic, 14, 130), 450);
  });
  ask(); setTimeout(auto, 600);
}

/* ── Story ── */
function storyScore(text, answer) { // 문장 부호로 나눈 문장끼리 비교한 평균 0~100. 예전 화면과 같은 셈법
  if (text === answer) return 100;
  if (!text.length || !answer.length) return 0;
  const parts = (t) => t.split(/[.!?]+/).filter((s) => s.trim()), a = parts(text), b = parts(answer);
  if (!a.length || !b.length) return Math.round(sameness(text, answer) * 100);
  const total = Math.max(a.length, b.length), line = (s) => (s ?? "").trim().toLowerCase();
  let sum = 0;
  for (let i = 0; i < total; i++) sum += sameness(line(a[i]), line(b[i]));
  return Math.round(sum / total * 100);
}

function setupTale(main, it) { // 문장 하나: 듣기, 말하기, 쓰기가 한 화면에. 시험은 정답 없이 서버가 채점
  const exam = main.dataset.tale === "exam", listen = $("[data-listen]"), aloud = $("[data-voice]"), speak = $("[data-speak]"), told = $("[data-told]"), form = $("#write"), en = $("#en"), ko = $("#ko");
  const next = $("[data-next]"), save = $("[data-save]"), saved = $("[data-saved]"), help = $("[data-write-help]"), rule = "세 점수가 모두 80점 이상이면 인증이에요.";
  const got = exam ? {} : { ...it.scores }, tried = new Set(Object.keys(got).filter((k) => got[k])); // 아직 안 한 것은 0점이 아니라 -
  let heard = false, touched = false, warned = false, saving = false;
  const mask = (on) => $("[data-line]")?.classList.toggle("mask", on);
  const lead = (a, b) => { a.classList.add("blue"); b.classList.remove("blue"); };
  const oops = (text) => { help.textContent = text; help.hidden = !text; };
  function draw() {
    for (const k of ["say", "en", "ko"]) {
      const b = $(`[data-tile=${k}]`), n = got[k], none = !tried.has(k);
      b.textContent = none ? "-" : `${n}점`; b.className = none ? "" : "mark " + level(n);
    }
  }
  function changed() { touched = true; warned = false; warn(""); draw(); if (save) { saved.textContent = rule; lead(save, next); } }

  if (aloud) setupRead(aloud, () => it.en, 0.8, "이 기기는 AI 보조 음성을 지원하지 않아요.");
  if (listen) setupPlay(listen, () => it.audio, aloud && (() => { aloud.hidden = false; warn("녹음을 들을 수 없어요. 다시 누르거나 AI 발음을 들어 보세요.", listen); }));
  setupMic(speak, (recording) => sendVoice(it.hear, recording, exam ? { exam_mode: "1", ...it.payload } : { word: it.en }), (data, recording, error) => {
    if (error) return tell(told, { note: error.message, recording });
    const score = Math.round(data.accuracy || 0), f = data.feedback ?? {};
    heard = true; tried.add("say"); got.say = Math.max(got.say ?? 0, score); // 여러 번 말하면 가장 높은 점수
    tell(told, { score, text: data.transcribed_text ?? "", note: f.summary, words: exam ? null : bits(f.matched_words, f.missing_words, f.extra_words), recording });
    speak.dataset.idle = "한 번 더 말하기"; label(speak, speak.dataset.idle);
    changed();
  }, 60);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const english = en.value.trim(), korean = ko.value.trim();
    if (!english && !korean) { oops("먼저 써 주세요."); shake(en.closest(".box")); return en.focus(); }
    oops(!english ? "영어 문장은 비어 있어서 0점이에요." : !korean ? "한글 뜻은 비어 있어서 0점이에요." : "");
    if (exam) {
      try {
        const data = await send(it.grade, { ...it.payload, english_input: english, korean_input: korean }, it.token);
        got.en = data.english_writing_score; got.ko = data.korean_writing_score;
      } catch (problem) { return oops("쓰기 점수를 매기지 못했어요. " + problem.message); }
    } else { got.en = storyScore(english.toLowerCase(), it.en.toLowerCase()); got.ko = storyScore(korean, it.ko); mask(false); }
    tried.add("en").add("ko"); changed(); document.activeElement?.blur();
    $(".sum").scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
  });
  form.addEventListener("input", () => { oops(""); warned = false; warn(""); });
  form.addEventListener("focusin", (e) => { if (e.target.matches("textarea")) mask(true); }); // 쓰는 동안에는 문장을 가림
  form.addEventListener("focusout", () => { if (!en.value.trim() && !ko.value.trim()) mask(false); });

  save?.addEventListener("click", async () => {
    if (saving) return;
    if (!touched) return warn("먼저 말하거나 써 주세요.", $(".tools"));
    saving = true; save.setAttribute("aria-disabled", "true"); saved.textContent = "저장하고 있어요";
    try {
      const data = await send(it.save, { ...it.payload, speaking_score: got.say, english_writing_score: got.en, korean_writing_score: got.ko }, it.token);
      saved.textContent = data.status === 2 ? "인증했어요!" : "학습중으로 저장했어요. " + rule;
      lead(next, save);
      if (data.status === 2) pop(save, 12, 100);
    } catch (problem) { saved.textContent = rule; warn("결과를 저장하지 못했어요. " + problem.message, save); }
    saving = false; save.setAttribute("aria-disabled", "false");
  });
  if (exam) next.addEventListener("click", async () => {
    if (saving) return; // 빠르게 두 번 눌러도 한 번만 냄
    const busy = speak.getAttribute("aria-busy") === "true" || "on" in speak.dataset;
    if (busy) return warn("말하기 점수가 나온 뒤에 제출해 주세요.", speak);
    const english = en.value.trim(), korean = ko.value.trim();
    if ((!heard || !english || !korean) && !warned) { warned = true; return warn("빈 곳은 0점이에요. 그대로 내려면 한 번 더 눌러 주세요.", next); }
    quiet(); saving = true; next.setAttribute("aria-disabled", "true"); warn("저장하고 있어요");
    try { await send(it.save, { ...it.payload, english_input: english, korean_input: korean }, it.token); location.href = it.next; }
    catch (problem) { saving = false; next.setAttribute("aria-disabled", "false"); warn("결과를 저장하지 못했어요. " + problem.message, next); }
  });
  draw();
}

/* ── 이야기: 문장과 낱말 들려주기. 녹음이 없거나 못 틀면 브라우저 목소리로 ── */
let turn = 0;
stops.add(() => { turn++; window.speechSynthesis?.cancel(); $$("[data-listen][data-on]").forEach((b) => b.removeAttribute("data-on")); });
function speakLine({ en, audio }, mine) {
  return new Promise((done) => {
    let failed = false;
    const aloud = () => {
      if (failed) return;
      failed = true;
      const synth = window.speechSynthesis;
      if (!synth || mine !== turn) return done();
      const line = new SpeechSynthesisUtterance(en), limit = setTimeout(done, 1600 + en.length * 110);
      line.lang = "en-US"; line.rate = .85; line.voice = synth.getVoices().find((v) => v.lang === "en-US") ?? null;
      line.onend = line.onerror = () => { clearTimeout(limit); done(); };
      synth.speak(line);
    };
    if (!audio) return aloud();
    const sound = voice = new Audio(audio);
    sound.onended = sound.onpause = done; sound.onerror = aloud;
    sound.play().catch(aloud);
  });
}
async function readAloud(lines, onLine) { // 끝까지 읽으면 true, 다른 소리로 바뀌면 false
  quiet();
  const mine = turn;
  for (const [i, line] of lines.entries()) {
    onLine?.(i);
    await speakLine(line, mine);
    if (mine !== turn) return false;
  }
  onLine?.(-1);
  return true;
}
function setupWordCards(list) {
  const cards = $$(".word-card", list);
  cards.forEach((card) => card.addEventListener("click", () => readAloud([{ en: card.firstElementChild.textContent }], (i) => cards.forEach((c) => c.classList.toggle("on", i === 0 && c === card)))));
}

/* 그림책 읽기: 책의 쪽들, 그다음 성경 말씀 */
function setupReader(main) {
  const pages = $$(".spread", main), prev = $("[data-prev]"), next = $("[data-next]"), meanings = $$("[data-ko]", main);
  let n = 0;
  const korean = (on) => { meanings.forEach((b) => b.setAttribute("aria-pressed", on)); $$(".lines", main).forEach((l) => l.classList.toggle("ko", on)); store.set("ko", on ? "1" : null); };
  pages.forEach((page) => {
    const lines = $$(".say-line", page), listen = $("[data-listen]", page);
    const say = (b) => ({ en: b.firstElementChild.textContent, audio: b.dataset.audio });
    const light = (now) => lines.forEach((b) => { b.classList.toggle("on", b === now); if (b === now) b.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" }); });
    lines.forEach((b) => b.addEventListener("click", () => readAloud([say(b)], (i) => light(i < 0 ? null : b))));
    listen?.addEventListener("click", async () => {
      if (listen.hasAttribute("data-on")) { quiet(); return light(null); }
      const all = readAloud(lines.map(say), (i) => light(lines[i]));
      listen.setAttribute("data-on", "");
      if (await all) listen.removeAttribute("data-on");
    });
  });
  function draw() {
    pages.forEach((p, i) => { p.hidden = i !== n; $$(".say-line.on", p).forEach((b) => b.classList.remove("on")); });
    main.classList.toggle("verse-page", "verse" in pages[n].dataset);
    prev.hidden = n === 0; next.textContent = n < pages.length - 1 ? "다음" : "문장 연습하기";
    progress(n + 1, pages.length);
  }
  const go = (to) => {
    quiet();
    change(() => { n = to; draw(); scrollTo({ top: 0 }); }, to > n ? "next" : "prev", { swap: ".spread:not([hidden])" });
    later().then(() => pages[n].focus({ preventScroll: true }));
  };
  meanings.forEach((b) => b.addEventListener("click", () => korean(b.getAttribute("aria-pressed") !== "true")));
  prev.addEventListener("click", () => go(n - 1));
  next.addEventListener("click", () => n < pages.length - 1 ? go(n + 1) : void (location.href = main.dataset.then));
  korean(!!store.get("ko")); draw();
}

/* 낱말 찾기: 그어서 찾거나, 첫 글자와 끝 글자를 차례로 누름 */
function setupPuzzle({ grid, find: list, back, then }) {
  const find = list.map(([word]) => word), size = grid[0].length, box = $("[data-grid]"), next = $("[data-next]"), done = new Set();
  const cells = [...grid.join("")].map((ch, i) => { const b = make("button", "cell", ch, "en"); b.type = "button"; b.tabIndex = i ? -1 : 0; b.setAttribute("aria-label", `${Math.floor(i / size) + 1}줄 ${i % size + 1}칸 ${ch}`); return b; });
  const rows = list.map(([f, mean]) => { const li = make("li"); li.append(make("span", "en-s", f.toLowerCase(), "en"), make("span", "sub", mean)); return li; });
  box.style.setProperty("--n", size); box.append(...cells); $("[data-finds]").append(...rows);
  const path = (a, b) => { // 가로·세로·대각선으로 이어지는 칸
    const down = Math.floor(b / size) - Math.floor(a / size), side = b % size - a % size, len = Math.max(Math.abs(down), Math.abs(side));
    return down && side && Math.abs(down) !== Math.abs(side) ? [a] : Array.from({ length: len + 1 }, (_, i) => a + (Math.sign(down) * size + Math.sign(side)) * i);
  };
  let from = null, to = null, drag = false;
  const paint = (at) => cells.forEach((c, i) => c.classList.toggle("on", at.includes(i)));
  const at = (e) => { const i = cells.indexOf(document.elementFromPoint(e.clientX, e.clientY)); return i < 0 ? null : i; };
  const show = () => { progress(done.size, find.length); next.textContent = done.size < find.length ? "이야기로 돌아가기" : "다 찾았어요! 문장 연습하기"; next.classList.toggle("blue", done.size === find.length); };
  function check(a, b) {
    const way = path(a, b), word = way.map((i) => cells[i].textContent).join(""), k = find.findIndex((f, i) => !done.has(i) && (f === word || f === [...word].reverse().join("")));
    from = to = null; paint([]);
    if (k < 0) return way.length > 1 && shake(cells[b]);
    done.add(k); rows[k].classList.add("found"); way.forEach((i) => { cells[i].classList.add("hit"); cells[i].style.setProperty("--hit", `var(--${["yellow", "green", "sky", "pink"][k % 4]})`); });
    show(); readAloud([{ en: find[k].toLowerCase() }]);
    if (done.size === find.length) pop(next, 14, 120);
  }
  const press = (i) => { if (from != null && i !== from) return check(from, i); from = to = i; paint([i]); return true; };
  box.addEventListener("pointerdown", (e) => { const i = at(e); if (i == null) return; e.preventDefault(); drag = press(i) === true; cells[i].focus({ preventScroll: true }); });
  addEventListener("pointermove", (e) => { if (!drag) return; const i = at(e); if (i != null && i !== to) { to = i; paint(path(from, i)); } });
  addEventListener("pointerup", () => { if (drag && to !== from) check(from, to); drag = false; });
  addEventListener("pointercancel", () => { drag = false; from = to = null; paint([]); });
  box.addEventListener("keydown", (e) => {
    const i = cells.indexOf(document.activeElement), step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: size, ArrowUp: -size }[e.key];
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); return press(i); }
    if (!step || !cells[i + step]) return;
    e.preventDefault(); cells[i].tabIndex = -1; cells[i + step].tabIndex = 0; cells[i + step].focus();
  });
  next.addEventListener("click", () => { location.href = done.size === find.length ? then : back; });
  show();
}

/* 퀴즈: 고르기·빈칸·고쳐 쓰기는 바로 맞혀 보고, 생각을 쓰는 문제는 이야기에서 답을 찾아봄 */
const plain = (s) => s.toLowerCase().replace(/[’‘]/g, "'").replace(/[^\p{L}\p{N}' ]/gu, " ").replace(/\s+/g, " ").trim();
function right(q, mine) { // mine: 고른 보기 번호나 써 넣은 말
  if (q.o) return mine[0] === q.a;
  return q.a.every((ok, i) => ok.some((a) => q.case ? mine[i].includes(a) : plain(a) === plain(mine[i])));
}
function setupQuiz({ quiz: list, back }) {
  const form = $("#quiz"), next = $("[data-next]");
  let checked = false;
  const boxes = list.map((q, i) => {
    const box = make("fieldset", "ask-box quiz"), top = make("legend", "quiz-ask"), blank = (label) => { const el = make("input", "blank"); el.type = "text"; el.lang = "en"; el.autocapitalize = "none"; el.spellcheck = false; el.setAttribute("aria-label", label); return el; };
    top.append(make("span", "row-no h3", i + 1), make("span", "h3", q.ask)); box.append(top);
    if (q.text) {
      const line = make("p", "en-s", null, "en"), bits = q.text.split("___");
      bits.forEach((b, j) => { line.append(b); if (j < bits.length - 1) q.o ? line.append(make("span", "gap")) : line.append(blank(`빈칸 ${j + 1}`)); });
      box.append(line);
    }
    if (q.o) { const pick = make("div", "choices"); pick.append(...q.o.map((o, j) => { const l = make("label", "choice"), r = make("input"); r.type = "radio"; r.name = "q" + i; r.value = j; l.append(r, make("b", "", o, /[가-힣]/.test(o) ? "ko" : "en")); return l; })); box.append(pick); }
    else if (q.clues || q.say || !q.text.includes("___")) { const b = make("div", "box tall"), t = make("textarea"); t.rows = 1; t.setAttribute("aria-label", "내 답"); t.placeholder = q.clues || q.say ? "내 생각을 써 보세요" : "바르게 고쳐 써 보세요"; b.append(t); box.append(b); }
    if (q.clues) {
      const b = make("button", "btn sm white", "이야기에서 찾아보기"), clue = make("div", "clue"); b.type = "button"; clue.hidden = true;
      clue.append(...q.clues.map(([en, ko]) => { const p = make("p"); p.append(make("span", "b", en, "en"), make("span", "sub", ko)); return p; }));
      b.addEventListener("click", () => { clue.hidden = !clue.hidden; b.textContent = clue.hidden ? "이야기에서 찾아보기" : "접기"; b.setAttribute("aria-expanded", !clue.hidden); }); b.setAttribute("aria-expanded", false);
      box.append(b, clue);
    }
    const out = make("p", "verdict"); out.setAttribute("role", "status"); box.append(out);
    return box;
  });
  const mine = (i) => list[i].o ? $$("input:checked", boxes[i]).map((r) => +r.value) : $$("input, textarea", boxes[i]).map((t) => t.value.trim());
  const filled = (i) => mine(i).length > 0 && mine(i).every((v) => v !== "");
  const count = () => progress(list.filter((_, i) => filled(i)).length, list.length);
  const clean = (i) => { $(".verdict", boxes[i]).textContent = ""; delete boxes[i].dataset.ok; };
  form.append(...boxes); next.textContent = "정답 확인";
  form.addEventListener("input", (e) => { count(); warn(""); clean(boxes.indexOf(e.target.closest(".quiz"))); if (checked) { checked = false; next.textContent = "정답 확인"; } });
  form.addEventListener("submit", (e) => { e.preventDefault(); next.click(); });
  form.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && e.target.matches(".blank")) { e.preventDefault(); next.click(); } });
  next.addEventListener("click", () => {
    if (checked) return void (location.href = back);
    const graded = list.map((q, i) => i).filter((i) => list[i].a != null);
    if (!graded.some(filled)) return warn("먼저 문제를 풀어 주세요.", boxes[0]);
    let good = 0;
    list.forEach((q, i) => {
      const out = $(".verdict", boxes[i]);
      if (q.a == null) { out.textContent = q.say ?? ""; return; }
      const ok = filled(i) && right(q, mine(i)); good += ok; boxes[i].dataset.ok = ok;
      out.textContent = ok ? "맞았어요!" : `정답은 ${q.o ? q.o[q.a] : q.a.map((a) => a[0]).join(", ")}`;
    });
    checked = true; next.textContent = "이야기로 돌아가기";
    $(".remind").textContent = `${graded.length}문제 중 ${good}문제 맞았어요.`;
    const miss = graded.find((i) => boxes[i].dataset.ok === "false");
    if (miss == null) pop(next, 14, 120);
    boxes[miss ?? 0].scrollIntoView({ block: "center", behavior: calm.matches ? "auto" : "smooth" });
  });
  count();
}

/* ── 시작 ── */
if ($("#item")) {
  const main = $("#main"), it = JSON.parse($("#item").textContent);
  if ("word" in main.dataset) setupWord(main, it);
  else if ("talk" in main.dataset) setupTalk(main, it);
  else if ("course" in main.dataset) setupCourse(main, it);
  else if ("freeTalk" in main.dataset) setupFreeTalk(main, it);
  else if ("tale" in main.dataset) setupTale(main, it);
  else if ("play" in main.dataset) it.kind === "puzzle" ? setupPuzzle(it) : setupQuiz(it);
}

if ($("[data-reader]")) setupReader($("[data-reader]"));
if ($("[data-words-aloud]")) setupWordCards($("[data-words-aloud]"));

/* ── 수학 시험 ── 다 골라야 서버로 보냄. 채점은 서버가 한다 */
const sheet = $("form[data-math]");
if (sheet) {
  const boxes = $$(".ask-box", sheet), left = () => boxes.filter((box) => !$("input:checked", box));
  const count = () => progress(boxes.length - left().length, boxes.length);
  sheet.noValidate = true;
  sheet.addEventListener("change", () => { count(); warn(""); });
  sheet.addEventListener("submit", (e) => {
    const empty = left();
    if (!empty.length) return;
    e.preventDefault();
    warn(`아직 안 푼 문제가 ${empty.length}개 있어요.`, empty[0]);
    empty[0].scrollIntoView({ block: "center", behavior: calm.matches ? "auto" : "smooth" });
    $("input", empty[0]).focus({ preventScroll: true });
  });
  count();
}
