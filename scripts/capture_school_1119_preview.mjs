// Only the isolated loopback preview; never logs in to production.
import fs from "node:fs/promises";
import path from "node:path";
import assert from "node:assert/strict";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.VICABC_PREVIEW_BASE || "http://127.0.0.1:8097";
assert.equal(new URL(base).hostname, "127.0.0.1");
const output = path.resolve(process.argv[2] || "../outputs/school-review-20261123");
assert.equal((await fetch(base + "/auth/login")).headers.get("x-vicabc-preview"), "synthetic-local-only");
await fs.mkdir(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const shots = [], checks = [], errors = [];

async function shot(page, filename, selector, title, note) {
    await page.evaluate(() => document.fonts.ready);
    if (filename.includes("-home")) {
        // Capture the changed area, not old empty notice/ranking panels below it.
        await page.evaluate(() => window.scrollTo(0, 0));
        const section = await page.locator(selector).boundingBox();
        const products = await page.locator(".reference-products").boundingBox();
        await page.screenshot({ path: path.join(output, filename), animations: "disabled",
            clip: { x: section.x, y: section.y, width: section.width, height: products.y + products.height - section.y + 8 } });
    } else {
        await page.locator(selector).screenshot({ path: path.join(output, filename), animations: "disabled" });
    }
    shots.push({ filename, title, note });
}
async function layout(page, role) {
    for (const width of [1440, 390, 320]) {
        await page.setViewportSize({ width, height: 1050 });
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        assert.ok(overflow <= 1, role + "/" + width + " overflow=" + overflow);
        checks.push({ role, width, overflow });
    }
    await page.setViewportSize({ width: 1440, height: 1050 });
}
async function search(page, query, input = "#registered-account-query") {
    await page.locator(input).fill(query);
    await Promise.all([page.waitForURL(url => url.searchParams.get(input.includes("church") ? "owner_q" : "q") === query), page.getByRole("button", { name: "검색", exact: true }).click()]);
}

try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
    const page = await context.newPage();
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(base + "/__preview__/student");
    const activity = page.locator(".learning-overview");
    assert.match(await activity.locator("h2").textContent(), /김하늘/);
    assert.match(await activity.locator(".learning-student-grade").textContent(), /2학년/);
    assert.equal(await activity.locator("progress").count(), 0);
    assert.doesNotMatch(await activity.textContent(), /%/);
    for (const domain of ["voca", "village"]) {
        assert.equal(await activity.locator('[data-domain="' + domain + '"] .learning-course-box').count(), 4);
    }
    assert.equal(await activity.locator('[data-domain="voca"] [data-state="certified"]').count(), 1);
    assert.match(await activity.locator('[data-domain="voca"] .learning-course-summary').textContent(), /인증\s*2학년 1과[\s\S]*학습 중\s*2학년 2과/);
    assert.match(await activity.locator('[data-domain="village"]').textContent(), /종합 인증 합격 · 과별 정보 없음/);
    assert.equal(await activity.locator('[data-domain="village"] [data-state="certified"]').count(), 0);
    await shot(page, "01-student-courses.png", ".learning-overview", "이름·학년·과정 박스", "VOCA·Village는 2학년 4칸. 인증과 학습 중 위치를 별도로 표시");
    await layout(page, "student");
    await page.setViewportSize({ width: 390, height: 1050 });
    await shot(page, "02-student-mobile.png", ".learning-overview", "학생 학습현황 · 모바일", "퍼센트 대신 1~4과 상태를 확인");
    await page.setViewportSize({ width: 1440, height: 1050 });
    await page.goto(base + "/");
    assert.ok((await activity.boundingBox()).y < (await page.locator(".reference-products").boundingBox()).y);
    assert.deepEqual(await page.locator(".reference-product h2").allTextContents(), ["VOCA", "Village", "Bible Story"]);
    await shot(page, "03-home.png", ".reference-dashboard", "홈 화면 · 학습현황 우선", "홈 상단 학습현황과 그 아래 VOCA·Village·Bible 진입");
    await layout(page, "home");
    await page.setViewportSize({ width: 390, height: 1050 });
    await shot(page, "04-home-mobile.png", ".reference-dashboard", "홈 화면 · 모바일", "과정 박스를 먼저 보고 영역별 학습으로 이동");
    await page.setViewportSize({ width: 1440, height: 1050 });
    await page.goto(base + "/__preview__/new-student");
    assert.equal(await activity.locator('[data-state="learning"]').count(), 0);
    await shot(page, "05-not-started.png", ".learning-overview", "학습 전 상태", "미학습을 인증이나 학습 완료로 표시하지 않음");

    await page.goto(base + "/__preview__/teacher");
    const roster = page.locator(".school-page");
    assert.match(await page.locator("h1").textContent(), /교사 김민지 관리페이지/);
    assert.equal(await page.getByRole("columnheader", { name: "상세내용", exact: true }).count(), 0);
    assert.equal(await page.getByRole("columnheader", { name: "학습현황", exact: true }).count(), 1);
    assert.doesNotMatch(await roster.textContent(), /내 담당|선생/);
    assert.match(await roster.textContent(), /학부모 01000009001/);
    await shot(page, "06-teacher-roster.png", ".school-page", "교사 관리 · 합쳐진 학습현황", "담당 교사 실명과 학생·학부모 연락처. 진도와 보기 링크를 한 컬럼에 표시");
    await layout(page, "teacher");
    await page.setViewportSize({ width: 390, height: 1050 });
    await shot(page, "07-teacher-mobile.png", ".school-page", "교사 학생 목록 · 모바일", "학생별 이름·학년·연락처·과정 상태");
    await page.setViewportSize({ width: 1440, height: 1050 });
    await page.getByRole("link", { name: "학생 아이디 검색", exact: true }).click();
    assert.equal(await page.locator('#account-editor [name="password"]').count(), 0);
    await search(page, "registered-student");
    assert.match(await page.locator(".school-account-results").textContent(), /박서연/);
    await shot(page, "08-student-id-search.png", ".school-page", "가입 학생 아이디 검색", "새 아이디 발급 대신 기존 가입자를 검색하고 담당 학생으로 연결");
    await Promise.all([page.waitForURL(/students\/\d+\?edit=1/), page.getByRole("button", { name: "학생으로 연결", exact: true }).click()]);
    assert.equal(await page.locator("#student-details").getAttribute("open"), "");
    await page.locator('#student-details [name="phone"]').fill("010-0000-0004");
    await page.locator('#student-details [name="parent_phone"]').fill("010-0000-9004");
    await shot(page, "09-student-contacts.png", ".school-page", "학생·학부모 연락처와 학년 수정", "학생 연락처와 학부모 연락처를 분리. 매년 3월 1일 진급 안내");
    await page.getByRole("button", { name: "학년·연락처 저장", exact: true }).click();
    assert.match(await page.locator(".school-page").textContent(), /학생 연락처 01000000004 · 학부모 연락처 01000009004/);
    await page.goto(base + "/school/");
    const row = page.locator('[data-roster-row]', { hasText: "demo-student" });
    await row.getByRole("link", { name: /학습현황 보기/ }).click();
    await shot(page, "10-student-detail.png", ".school-page", "교사가 보는 학습현황 상세", "목록과 같은 과정 상태. 인증·학습 중 구분과 인쇄 버튼 유지");
    await page.evaluate(() => { window.__printed = false; window.print = () => { window.__printed = true; }; });
    await page.getByRole("button", { name: "인쇄", exact: true }).click();
    assert.equal(await page.evaluate(() => window.__printed), true);

    await page.goto(base + "/__preview__/master");
    await page.getByRole("link", { name: "교사", exact: true }).click();
    await page.getByRole("link", { name: "교사 아이디 검색", exact: true }).click();
    await search(page, "registered-teacher");
    await shot(page, "11-teacher-id-search.png", ".school-page", "교회 총관리자 · 가입 교사 검색", "‘선생’을 ‘교사’로 통일. 이미 가입한 계정을 검색해 교사로 연결");
    await Promise.all([page.waitForURL(url => url.searchParams.get("tab") === "teachers" && !url.searchParams.has("q")), page.getByRole("button", { name: "교사로 연결", exact: true }).click()]);
    assert.match(await roster.textContent(), /registered-teacher/);
    await shot(page, "12-church-teachers.png", ".school-page", "교회 총관리자 · 교사 목록", "가입자 연결 후 교사 목록에서 담당 인원을 관리");
    await page.goto(base + "/__preview__/admin");
    assert.deepEqual(await page.locator(".school-section-nav > a").allTextContents().then(x => x.map(s => s.trim())), ["교회", "교사", "학생"]);
    assert.equal(await page.locator(".school-role-guide").count(), 0);
    assert.doesNotMatch(await roster.textContent(), /선생/);
    await shot(page, "13-admin-churches.png", ".school-page", "전체 관리 · 교회", "전체 관리자 화살표 안내 제거, 교회·교사·학생 세 탭만 유지");
    await layout(page, "admin");
    await page.getByRole("link", { name: "교회 추가", exact: true }).click();
    await search(page, "demo-new-owner", "#church-owner-query");
    await page.locator('[name="master_username"]').selectOption("demo-new-owner");
    await shot(page, "14-church-owner-search.png", ".school-page", "교회 추가 · 총관리자 아이디 검색", "가입된 아이디를 검색하고 선택. 새로운 계정·비밀번호 입력 없음");

    const plainContext = await browser.newContext({ javaScriptEnabled: false });
    const plain = await plainContext.newPage();
    await plain.goto(base + "/__preview__/student");
    assert.equal(await plain.locator('[data-domain="voca"] .learning-course-box').count(), 4);
    await plain.goto(base + "/__preview__/teacher");
    await plain.goto(base + "/school/?tab=students&form=search&q=registered");
    assert.equal(await plain.locator("#registered-account-query").count(), 1);
    await plainContext.close();
    await page.goto(base + "/__preview__/student");
    await page.goto(base + "/village/5/certification");
    await shot(page, "15-village-assessment-guide.png", "#course-assessment", "Village 과별 인증 · 응시 안내", "해당 과의 12개 실제 레슨, 문장 일치 점수 평균 75점 기준");
    await page.getByRole("button", { name: "시험 시작·이어하기", exact: true }).click();
    assert.match(await page.locator("#assessment-position").textContent(), /1 \/ 12/);
    await shot(page, "16-village-assessment-question.png", "#course-assessment", "Village 과별 인증 · 질문·녹음", "마이크로 응답하고 서버가 문제 순서와 결과를 관리");
    await layout(page, "course-assessment");
    await page.goto(base + "/__preview__/certified-student");
    assert.match(await page.locator('[data-domain="village"] .learning-course-summary').textContent(), /인증\s*2학년 1과/);
    await shot(page, "17-village-certified.png", ".learning-overview", "Village 과별 인증 · 학습현황", "실제 과 번호가 저장된 합격만 그 과의 인증 박스에 반영. 데이터는 더미");
    await page.goto(base + "/__preview__/ungraded-student");
    assert.equal(await activity.locator(".learning-course-box").count(), 0);
    await shot(page, "18-unregistered-grade.png", ".learning-overview", "학년 미등록 · 안내", "미등록 학년을 추정하거나 전체 103개 과정을 한꺼번에 표시하지 않음");
    await page.locator("#learning-grade").selectOption("2");
    await page.getByRole("button", { name: "조회", exact: true }).click();
    assert.match(await activity.locator(".learning-student-grade").textContent(), /미등록/);
    for (const domain of ["voca", "village"]) {
        assert.equal(await activity.locator('[data-domain="' + domain + '"] .learning-course-box').count(), 4);
    }
    await shot(page, "19-grade-preview-only.png", ".learning-overview", "조회용 학년 선택", "2학년 과정만 조회. 실제 등록 학년은 미등록 그대로 유지");
    assert.deepEqual(errors, []);
    checks.push({ nativeCourseBoxes: true, nameAndGrade: true, noPercentUI: true, combinedRosterColumn: true, registeredStudentLink: true, registeredTeacherLink: true, savedTwoContactNumbers: true, ownerSearch: true, printButton: true, noScript: true, pageErrors: errors });
    await context.close();
} finally { await browser.close(); }
const escape = s => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
await fs.writeFile(path.join(output, "captures.json"), JSON.stringify(shots, null, 2));
await fs.writeFile(path.join(output, "verification.json"), JSON.stringify(checks, null, 2));
await fs.writeFile(path.join(output, "index.html"), `<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>11/19 요청 · 11/23 검토 화면</title><style>body{margin:0;background:#f3f6f4;color:#203c35;font:14px/1.6 system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:30px 20px}h1{font-size:27px}h2{font-size:17px}p{color:#62776a}nav{display:flex;gap:10px;flex-wrap:wrap}a{color:#306848}article{background:white;border:1px solid #dae5df;border-radius:10px;padding:20px;margin:24px 0}img{display:block;max-width:100%;height:auto;margin:18px auto 0}article:has(img[src*=mobile]) img{max-width:390px}</style><main><h1>11/19 요청 반영 · 11/23 검토 화면</h1><p>운영과 분리된 로컬 더미 화면입니다. 실제 계정·연락처·학습 기록을 캡처하지 않았습니다.<br>학년별 과정 박스, 가입 아이디 검색·연결, 학생·학부모 연락처, 관리 목록 통합과 Village 과별 인증을 확인할 수 있습니다.</p><nav>${shots.map(c => `<a href="#${c.filename.slice(0,2)}">${escape(c.title)}</a>`).join("")}</nav>${shots.map(c => `<article id="${c.filename.slice(0,2)}"><h2>${escape(c.title)}</h2><p>${escape(c.note)}</p><a href="${c.filename}">원본 이미지</a><img loading="lazy" src="${c.filename}" alt="${escape(c.title)}"></article>`).join("")}</main></html>`);
console.log(JSON.stringify({ images: shots.length, checks: checks.length, output }));
