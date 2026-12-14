// 11/24 flow: writes are limited to the standalone synthetic loopback preview.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.VICABC_PREVIEW_BASE || "http://127.0.0.1:8099";
assert.equal(new URL(base).hostname, "127.0.0.1");
assert.equal((await fetch(base + "/auth/login")).headers.get("x-vicabc-preview"), "synthetic-local-only");
const output = path.resolve(process.argv[2] || "../outputs/school-review-20261130");
await fs.mkdir(output, {recursive: true});
const browser = await chromium.launch({channel: "chrome", headless: true});
const shots = [], checks = [], errors = [];
const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
const page = await context.newPage();
page.on("pageerror", error => errors.push(error.message));

async function shot(filename, selector, title, note) {
    await page.evaluate(() => document.fonts.ready);
    await page.locator(selector).screenshot({path: path.join(output, filename), animations: "disabled"});
    shots.push({filename, title, note});
}
async function layout(role) {
    for (const width of [1440, 390, 320]) {
        await page.setViewportSize({width, height: 1000});
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        assert.ok(overflow <= 1, `${role}/${width}: overflow=${overflow}`);
        checks.push({role, width, overflow});
    }
    await page.setViewportSize({width: 1440, height: 1000});
}
async function fillAccount(values) {
    for (const [name, value] of Object.entries(values)) {
        const input = page.locator(`#account-editor [name="${name}"]`);
        if (name === "grade") await input.selectOption(value);
        else await input.fill(value);
    }
}

try {
    await page.goto(base + "/__preview__/admin");
    await page.getByRole("link", {name: "교회 추가", exact: true}).click();
    const picker = page.locator(".school-owner-picker");
    const legend = await picker.locator("legend").boundingBox();
    const search = await picker.locator("#church-owner-query").boundingBox();
    const select = await picker.locator("select").boundingBox();
    assert.ok(legend.y < search.y && search.y < select.y);
    await page.locator('#church-registration [name="name"]').fill("검토용 새 교회");
    await page.locator('#church-registration [name="plan"]').selectOption("class2");
    await page.locator("#church-owner-query").fill("demo-new-owner");
    await page.getByRole("button", {name: "검색", exact: true}).click();
    assert.equal(await page.locator('#church-registration [name="name"]').inputValue(), "검토용 새 교회");
    assert.equal(await page.locator('#church-registration [name="plan"]').inputValue(), "class2");
    assert.ok(!page.url().includes("csrf"));
    await page.locator("#church-owner-selection").selectOption("demo-new-owner");
    await shot("01-admin-owner-search.png", ".school-page", "전체관리자 · 교회 총관리자 검색·선택", "교회 총관리자 제목 바로 아래 검색 바와 선택 바. 검색해도 교회 이름·인원 선택 유지");
    await layout("admin-owner-picker");
    await page.setViewportSize({width: 390, height: 1000});
    await shot("02-admin-owner-mobile.png", ".school-page", "전체관리자 · 모바일", "검색·선택 바를 세로로 배치");
    await page.setViewportSize({width: 1440, height: 1000});

    await page.goto(base + "/__preview__/master");
    await page.getByRole("link", {name: "교사", exact: true}).click();
    await page.getByRole("link", {name: "교사 등록", exact: true}).click();
    assert.equal(await page.locator('#account-editor [name="q"]').count(), 0);
    await fillAccount({full_name: "이서진", username: "review-teacher-1124", password: "ReviewTeacher1124!", phone: "010-0000-7000"});
    await shot("03-master-teacher-registration.png", ".school-page", "교회 총관리자 · 교사 직접 등록", "가입 아이디 검색 대신 이름·아이디·초기 비밀번호·연락처로 새 교사 계정 추가");
    await layout("master-registration");
    await page.getByRole("button", {name: "교사 등록", exact: true}).click();
    assert.match(await page.locator(".school-roster-table").textContent(), /review-teacher-1124/);
    checks.push({createdTeacher: true});

    await page.goto(base + "/__preview__/teacher");
    await page.getByRole("link", {name: "학생 등록", exact: true}).click();
    assert.equal(await page.locator('#account-editor [name="q"]').count(), 0);
    await fillAccount({full_name: "김유진", username: "review-student-1124", password: "8642", grade: "초등:2", phone: "010-0000-8000", parent_phone: "010-0000-9000"});
    await shot("04-teacher-student-registration.png", ".school-page", "교사 · 학생 기본정보 등록", "이름·학년·아이디·초기 비밀번호·학생 연락처·학부모 연락처를 한 번에 입력");
    await layout("teacher-registration");
    await page.setViewportSize({width: 390, height: 1000});
    await shot("05-student-registration-mobile.png", ".school-page", "학생 등록 · 모바일", "입력 항목을 한 열로 배치");
    await page.setViewportSize({width: 1440, height: 1000});
    await page.getByRole("button", {name: "학생 등록", exact: true}).click();
    assert.match(page.url(), /\/school\/students\/\d+/);
    assert.match(await page.locator(".school-panel-head").first().textContent(), /01000008000.*01000009000/s);
    await shot("06-student-registration-saved.png", ".school-page", "학생 등록 · 저장 후 상세", "학년과 두 연락처가 저장되고 등록 교사의 담당 학생으로 자동 배정");
    await page.goto(base + "/school/");
    const row = page.locator("[data-roster-row]", {hasText: "review-student-1124"});
    assert.match(await row.textContent(), /김유진/);
    await shot("07-teacher-student-list.png", ".school-page", "교사 · 등록된 학생 목록", "새 학생을 담당 목록에서 확인");

    await page.getByRole("link", {name: "학생 등록", exact: true}).click();
    await fillAccount({full_name: "중복 검사", username: "review-student-1124", password: "8642", grade: "초등:2", phone: "010-0000-8000", parent_phone: "010-0000-9000"});
    await page.getByRole("button", {name: "학생 등록", exact: true}).click();
    assert.match(await page.locator(".alert-danger").textContent(), /이미 사용 중인 아이디/);
    assert.equal(await page.locator('#account-editor [name="password"]').inputValue(), "");
    assert.equal(await page.locator('#account-editor [name="full_name"]').inputValue(), "중복 검사");
    await shot("08-duplicate-id-validation.png", ".app-content", "아이디 중복 안내", "중복 아이디는 저장하지 않고 안전한 입력값만 유지. 비밀번호는 다시 입력");
    checks.push({createdStudent: true, twoContactsSaved: true, duplicateIdRejected: true, passwordNotReflected: true});

    await page.goto(base + "/__preview__/student");
    const activity = page.locator(".learning-overview");
    assert.doesNotMatch(await activity.textContent(), /학습\s*완료|열람\s*완료|학습 중/);
    assert.match(await activity.textContent(), /인증완료/);
    assert.match(await activity.textContent(), /학습중/);
    for (const state of ["complete", "viewed", "certified"]) {
        for (const text of await activity.locator(`[data-state="${state}"] .learning-course-box span`).allTextContents()) {
            assert.equal(text.trim(), "인증완료");
        }
    }
    await shot("09-student-unified-status.png", ".learning-overview", "학생 · 통일된 학습 상태", "완료한 과는 인증완료, 진행 중인 과는 학습중. 기존 원본 기록은 보존");
    await layout("student-status");
    await page.setViewportSize({width: 390, height: 1000});
    await shot("10-student-status-mobile.png", ".learning-overview", "학생 학습현황 · 모바일", "같은 상태 명칭과 색상을 모바일에도 적용");
    const plain = await browser.newContext({javaScriptEnabled: false});
    const nojs = await plain.newPage();
    await nojs.goto(base + "/__preview__/teacher");
    await nojs.goto(base + "/school/?form=new");
    assert.equal(await nojs.locator('#account-editor [name="parent_phone"]').count(), 1);
    await nojs.goto(base + "/__preview__/admin");
    await nojs.goto(base + "/school/?tab=organizations&setup=1&owner_q=demo-new-owner");
    assert.equal(await nojs.locator('#church-owner-selection option[value="demo-new-owner"]').count(), 1);
    await plain.close();
    assert.deepEqual(errors, []);
    checks.push({unifiedLabels: true, retainedInternalSourceStates: true, noScriptForms: true, pageErrors: errors});
} finally {
    await browser.close();
}
const escape = value => value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
await fs.writeFile(path.join(output, "captures.json"), JSON.stringify(shots, null, 2));
await fs.writeFile(path.join(output, "verification.json"), JSON.stringify(checks, null, 2));
await fs.writeFile(path.join(output, "index.html"), `<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>VICABC 11/24 요청 · 11/30 검토</title><style>body{margin:0;background:#f4f7f5;color:#203c35;font:15px/1.6 system-ui}main{max-width:1180px;margin:auto;padding:24px 20px}h1{font-size:27px}h2{font-size:19px}article{background:white;padding:20px;margin:24px 0;border:1px solid #dce5df;border-radius:12px}img{display:block;max-width:100%;height:auto;margin:16px auto}article:has(img[src*=mobile]) img{max-width:390px}p{color:#596c62}</style><main><h1>11/24 요청 · 11/30 검토 화면</h1><p>모든 화면은 독립된 로컬 더미 데이터입니다. 실제 계정·연락처·비밀번호를 촬영하지 않았습니다.</p>${shots.map(s => `<article><h2>${escape(s.filename)} · ${escape(s.title)}</h2><p>${escape(s.note)}</p><img src="${escape(s.filename)}" alt="${escape(s.title)}"></article>`).join("")}</main></html>`);
console.log(JSON.stringify({images: shots.length, checks: checks.length, output}));
