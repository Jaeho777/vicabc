// 새 디자인의 공통 움직임. 채점은 모두 서버가 하므로 여기에는 정답이나 점수 계산을 넣지 않는다.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const root = document.documentElement;
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const store = { // 비공개 창에서 막혀도 화면은 그대로 움직이게
  get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch {} },
};

/* ── 화면 사이: 누른 그림이 다음 화면의 큰 그림으로 이어짐 ── */
const mainPic = () => $(".hero-pic, .card-pic");
const seen = (el) => el && el.offsetParent !== null;
const after = (t, done) => { t.ready.catch(() => {}); t.finished.catch(() => {}).finally(done); }; // 중간에 끊겨도 조용히 마무리
let tapped = null;
addEventListener("click", (e) => { tapped = e.target.closest("a")?.querySelector("img[data-pic]") ?? null; }, true);
addEventListener("pageswap", (e) => {
  if (!e.viewTransition) return;
  const img = tapped ?? mainPic();
  store.set("pic", img?.dataset.pic);
  if (!img) return;
  img.style.viewTransitionName = "pic";
  after(e.viewTransition, () => { img.style.viewTransitionName = ""; });
});
addEventListener("pagereveal", (e) => {
  if (!e.viewTransition) return root.classList.add("enter");
  const name = store.get("pic");
  const img = name && [mainPic(), ...$$("main [data-pic]")].find((i) => i?.dataset.pic === name && seen(i));
  if (!img) return;
  img.style.viewTransitionName = "pic";
  after(e.viewTransition, () => { img.style.viewTransitionName = ""; });
});
if (!("onpagereveal" in window)) root.classList.add("enter");

// 뒤로 가기로 되살아난 화면은 방금 한 학습이나 로그아웃을 모르므로 새로 읽음
addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });

/* 한 화면 안에서 내용 바꾸기. names: 이어서 움직일 요소 */
function change(update, move = "", names = {}) {
  if (!document.startViewTransition || calm.matches) return update();
  const set = (on) => Object.entries(names).forEach(([n, s]) => { const el = $(s); if (el) el.style.viewTransitionName = on ? n : ""; });
  set(true);
  root.dataset.move = move;
  const t = document.startViewTransition(update);
  change.last = t;
  after(t, () => { if (change.last === t) { set(false); delete root.dataset.move; } });
}

function shake(el) {
  el.classList.remove("shake"); el.offsetWidth; el.classList.add("shake");
}

/* ── 입력 확인 ── */
const helpOf = (el) => document.getElementById(el.closest("[aria-describedby]")?.getAttribute("aria-describedby"));
function say(el, text, kind = "bad") {
  const help = helpOf(el);
  const group = el.type === "radio" ? $$(`[name=${el.name}]`, el.form) : [el];
  group.forEach((g) => kind === "bad" && text ? g.setAttribute("aria-invalid", "true") : g.removeAttribute("aria-invalid"));
  if (!help) return;
  help.textContent = text || help.dataset.hint || "";
  help.hidden = !help.textContent;
  help.className = "help" + (text ? " " + kind : "");
}
function problem(el) {
  if (el.validity.valueMissing || (el.required && el.type !== "checkbox" && el.type !== "radio" && !el.value.trim())) return el.dataset.need ?? $(`[name=${el.name}][data-need]`, el.form)?.dataset.need;
  if (el.dataset.same && el.value !== el.form.elements[el.dataset.same].value) return "비밀번호가 서로 달라요.";
  if (el.value && !el.validity.valid) return el.dataset.wrong ?? "다시 확인해 주세요.";
  return "";
}

function setupForm(form) {
  form.noValidate = true;
  const steps = $$(".step", form);
  let now = Math.max(0, steps.findIndex((s) => !s.hidden));
  const inputs = (at = now) => $$("input, select", steps[at] ?? form).filter((el, i, all) => el.type !== "hidden" && (el.type !== "radio" || all.findIndex((x) => x.name === el.name) === i));
  const show = (i) => { // 가입처럼 단계가 나뉜 입력
    const move = i > now ? "next" : "prev";
    change(() => { steps[now].hidden = true; now = i; steps[now].hidden = false; }, move, { swap: ".step:not([hidden])" });
    if (!calm.matches && document.startViewTransition) change.last.updateCallbackDone.then(() => { steps[now].style.viewTransitionName = "swap"; });
    (change.last?.updateCallbackDone ?? Promise.resolve()).then(() => {
      requestAnimationFrame(() => requestAnimationFrame(() => $$(".steps i", steps[now]).forEach((b, j) => b.classList.toggle("on", j <= now))));
      $("h1", steps[now]).focus({ preventScroll: true }); scrollTo({ top: 0 });
    });
    (change.last?.finished ?? Promise.resolve()).finally(() => steps.forEach((s) => { s.style.viewTransitionName = ""; }));
  };
  form.addEventListener("input", (e) => {
    const el = e.target;
    if (el.type === "tel") el.value = phone(el.value.replace(/\D/g, "").slice(0, 11));
    if (el.getAttribute("aria-invalid") && !problem(el)) say(el, "");
  });
  if (steps.length) form.addEventListener("focusout", (e) => { const el = e.target; if (el.matches("input, select") && el.value && el.type !== "radio" && el.type !== "checkbox") say(el, problem(el)); });
  form.addEventListener("click", (e) => { if (e.target.closest("[data-prev]")) show(now - 1); });
  const locked = $("[data-needs]", form); // 동의에 체크해야 눌리는 버튼
  if (locked) {
    const need = form.elements[locked.dataset.needs], sync = () => { locked.disabled = !need.checked; };
    need.addEventListener("change", sync); addEventListener("pageshow", sync); sync();
  }
  form.addEventListener("submit", (e) => {
    const bad = inputs().filter((el) => { const p = problem(el); say(el, p); return p; });
    if (bad.length) {
      e.preventDefault();
      bad.forEach((el) => shake(el.closest(".box, .picks, .check") ?? el));
      bad[0].focus();
    } else if (now < steps.length - 1) { e.preventDefault(); show(now + 1); }
    else if (steps.length) { // 서버가 돌려보낸 뒤 비워진 비밀번호처럼 앞 단계에 빠진 칸이 있으면 그 단계로
      const back = steps.findIndex((_, i) => inputs(i).some(problem));
      if (back < 0) return;
      e.preventDefault(); inputs(back).forEach((el) => say(el, problem(el))); show(back);
    }
  });
}
function phone(d) { // 010-1234-5678, 02-123-4567
  const a = d.startsWith("02") ? 2 : 3;
  if (d.length <= a) return d;
  const mid = d.length > a + 7 ? 4 : 3;
  return d.length <= a + mid ? `${d.slice(0, a)}-${d.slice(a)}` : `${d.slice(0, a)}-${d.slice(a, a + mid)}-${d.slice(a + mid)}`;
}

// 톡톡: 작은 말풍선이 사방으로 톡 터짐. 맞혔을 때와 인증했을 때만.
function pop(el, count = 10, reach = 90) {
  if (calm.matches || !el?.animate) return;
  const r = el.getBoundingClientRect(), colors = ["--blue", "--yellow", "--pink", "--green"];
  for (let i = 0; i < count; i++) {
    const b = document.createElement("i"), a = (i / count) * Math.PI * 2 - Math.PI / 2, d = reach * (i % 2 ? 1 : .72);
    b.className = "pop";
    b.style.cssText = `left:${r.left + r.width / 2}px;top:${r.top + r.height / 2}px;background:var(${colors[i % 4]})`;
    document.body.append(b);
    b.animate([
      { transform: "scale(0)", opacity: 1 },
      { transform: `translate(${Math.cos(a) * d}px,${Math.sin(a) * d}px) scale(1.1)`, opacity: 1, offset: .55 },
      { transform: `translate(${Math.cos(a) * d * 1.15}px,${Math.sin(a) * d * 1.15 + 14}px) scale(0)`, opacity: 0 },
    ], { duration: 800, easing: "cubic-bezier(.22,1,.36,1)" }).finished.finally(() => b.remove());
  }
}
function countUp(el) {
  const to = +el.textContent;
  if (calm.matches || !Number.isInteger(to)) return;
  const from = performance.now(), ms = 900;
  (function tick(now) {
    const p = Math.min(1, Math.max(0, (now - from) / ms));
    el.textContent = Math.round(to * (1 - (1 - p) ** 3));
    if (p < 1) requestAnimationFrame(tick);
  })(from);
}

/* ── 시작 ── */
$$("[data-open]").forEach((b) => b.addEventListener("click", () => document.getElementById(b.dataset.open).showModal()));
$$("dialog").forEach((d) => d.addEventListener("click", (e) => { // 바깥을 눌러 닫기
  if (e.target !== d) return;
  const r = d.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
}));
$$("[data-more]").forEach((b) => b.addEventListener("click", () => {
  const rest = $$("li[hidden]", document.getElementById(b.dataset.more)), some = rest.slice(0, 12);
  some.forEach((li) => { li.hidden = false; li.classList.add("rowin"); });
  if (rest.length <= 12) b.hidden = true;
  $("a", some[0]).focus({ preventScroll: true });
}));
const outcome = $("[data-result]");
if (outcome) {
  countUp($("[data-score]", outcome));
  if (outcome.dataset.result === "pass") setTimeout(() => pop($(".hero-pic", outcome), 14, 150), 450);
}
$$("form[method=post]:not([data-math])").forEach(setupForm);
$("form[data-grade]")?.addEventListener("change", (e) => e.currentTarget.submit());
const book = $("[data-book]"); // 문제집: 쪽 고르기와 방향키
if (book) {
  const jump = $("[data-jump]", book);
  jump.addEventListener("change", () => { location.href = jump.value; });
  addEventListener("keydown", (e) => {
    if (e.target === jump || e.altKey || e.ctrlKey || e.metaKey) return;
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) $(`[data-turn="${step}"][href]`, book)?.click();
  });
}
$$(".show").forEach((b) => b.addEventListener("click", () => {
  const input = document.getElementById(b.getAttribute("aria-controls")), on = input.type === "password";
  input.type = on ? "text" : "password";
  b.textContent = on ? "숨기기" : "보기";
  b.setAttribute("aria-label", on ? "비밀번호 숨기기" : "비밀번호 보기");
}));
