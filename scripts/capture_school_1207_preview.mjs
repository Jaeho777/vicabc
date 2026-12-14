// Only synthetic loopback data. No production login or account mutations.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const base = process.env.VICABC_PREVIEW_BASE || "http://127.0.0.1:8100";
assert.equal(new URL(base).hostname, "127.0.0.1");
assert.equal((await fetch(base + "/auth/login")).headers.get("x-vicabc-preview"), "synthetic-local-only");
const output = path.resolve(process.argv[2] || "../outputs/school-review-20261207");
await fs.mkdir(output, {recursive: true});
const browser = await chromium.launch({channel: "chrome", headless: true});
const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
const page = await context.newPage();
const shots = [], checks = [], errors = [];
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
try {
    await page.goto(base + "/__preview__/admin");
    await shot("01-admin-church-search.png", ".school-page", "전체관리자 · 교회 검색", "교회 이름으로 검색. 교회 추가와 교사·학생 탭은 그대로 유지");
    await page.locator("#church-query").fill("인천");
    await page.locator(".school-church-search button").click();
    assert.equal(await page.locator(".school-organization-card").count(), 1);
    assert.match(await page.locator(".school-organization-card").textContent(), /인천온누리교회/);
    await shot("02-admin-church-result.png", ".school-page", "교회 검색 · 일치 결과", "교회 이름 일부로 검색하고 결과 수 확인. 전체 보기로 필터 해제");
    await layout("church-search");
    await page.setViewportSize({width: 390, height: 1000});
    await shot("03-admin-search-mobile.png", ".school-page", "교회 검색 · 모바일", "검색·결과·전체 보기의 모바일 배치");
    await page.setViewportSize({width: 1440, height: 1000});
    await page.locator("#church-query").fill("없는 교회");
    await page.locator(".school-church-search button").click();
    assert.equal(await page.locator(".school-organization-card").count(), 0);
    assert.match(await page.locator(".school-empty").textContent(), /검색 결과가 없습니다/);
    await shot("04-admin-search-empty.png", ".school-page", "교회 검색 · 결과 없음", "미등록 교회를 검색한 경우 안내. 등록된 교회가 없는 상태와 구분");
    await page.getByRole("link", {name: "전체 보기", exact: true}).click();
    assert.equal(await page.locator(".school-organization-card").count(), 2);

    await page.goto(base + "/__preview__/student");
    const voca = await page.locator('[data-domain="voca"]').innerHTML();
    const bible = await page.locator('[data-domain="story"]').innerHTML();
    const village = page.locator('[data-domain="village"]');
    assert.match(await page.locator(".learning-student-grade").textContent(), /2학년/);
    assert.match(await village.textContent(), /2학년 · 4개 과정/);
    await shot("05-student-village-grade2.png", ".learning-overview", "학생 · 기본 2학년 조회", "등록 학년인 2학년으로 시작. Village 제목 옆 1~4학년 선택 박스");
    await village.getByRole("link", {name: "3학년", exact: true}).click();
    assert.match(await village.textContent(), /3학년 · 4개 과정/);
    assert.match(await village.textContent(), /학습중\s+3학년 1과/);
    assert.equal(await village.locator('.learning-course-box[href="/village/9"]').count(), 1);
    assert.equal(await village.locator(".learning-course-box").count(), 4);
    assert.equal(await village.locator('[aria-current="true"]').textContent(), "3학년");
    assert.equal(await page.locator('[data-domain="voca"]').innerHTML(), voca);
    assert.equal(await page.locator('[data-domain="story"]').innerHTML(), bible);
    assert.match(await page.locator(".learning-student-grade").textContent(), /2학년/);
    await shot("06-student-village-grade3.png", ".learning-overview", "학생 · 3학년 Village 조회", "2학년 학생이 학습한 3학년 1과 표시. VOCA·Bible·등록 학년은 변경되지 않음");
    await layout("village-grade-selector");
    await page.setViewportSize({width: 390, height: 1000});
    await shot("07-student-village-mobile.png", ".learning-overview", "Village 학년 선택 · 모바일", "학년 선택 박스와 4개 과정 상태를 작은 화면에서도 확인");
    await page.setViewportSize({width: 1440, height: 1000});
    for (const grade of [1, 2, 3, 4]) {
        await village.getByRole("link", {name: `${grade}학년`, exact: true}).click();
        assert.match(await village.textContent(), new RegExp(`${grade}학년 · 4개 과정`));
    }
    await page.goto(base + "/__preview__/student-home");
    await page.locator('[data-domain="village"]').getByRole("link", {name: "3학년", exact: true}).click();
    await shot("08-home-village-grade3.png", ".learning-overview", "학생 홈 · Village 3학년 조회", "홈에서도 동일하게 학년별 Village 현황을 조회");

    await page.goto(base + "/__preview__/teacher");
    await page.locator('[data-roster-row]', {hasText: "김하늘"}).getByRole("link").first().click();
    await page.locator('[data-domain="village"]').getByRole("link", {name: "3학년", exact: true}).click();
    assert.match(page.url(), /\/school\/students\/\d+\?village_grade=3/);
    await shot("09-teacher-student-grade3.png", ".learning-overview", "교사 · 학생의 Village 3학년 조회", "담당 학생 상세에서도 같은 조회 기능 제공. 담당자 권한 범위 유지");

    const plain = await browser.newContext({javaScriptEnabled: false});
    const nojs = await plain.newPage();
    await nojs.goto(base + "/__preview__/student");
    await nojs.locator('[data-domain="village"]').getByRole("link", {name: "3학년", exact: true}).click();
    assert.match(await nojs.locator('[data-domain="village"]').textContent(), /3학년 · 4개 과정/);
    await nojs.goto(base + "/__preview__/admin");
    await nojs.locator("#church-query").fill("인천");
    await nojs.locator(".school-church-search button").click();
    assert.equal(await nojs.locator(".school-organization-card").count(), 1);
    await plain.close();
    assert.deepEqual(errors, []);
    checks.push({gradeLinks: [1,2,3,4], otherAreasUnchanged: true, registeredGradeUnchanged: true, noJavaScriptRequired: true, pageErrors: errors});
} finally {
    await browser.close();
}
const escape = value => value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
await fs.writeFile(path.join(output, "captures.json"), JSON.stringify(shots, null, 2));
await fs.writeFile(path.join(output, "verification.json"), JSON.stringify(checks, null, 2));
await fs.writeFile(path.join(output, "index.html"), `<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>VICABC 교회 검색·Village 학년 선택</title><style>body{margin:0;background:#f4f7f5;color:#203c35;font:15px/1.6 system-ui}main{max-width:1180px;margin:auto;padding:24px 20px}h1{font-size:27px}h2{font-size:19px}article{background:white;padding:20px;margin:24px 0;border:1px solid #dce5df;border-radius:12px}img{display:block;max-width:100%;height:auto;margin:16px auto}article:has(img[src*=mobile]) img{max-width:390px}p{color:#596c62}</style><main><h1>교회 검색·Village 학년 선택 · 2026-12-07</h1><p>독립된 로컬 더미 데이터로 검증한 화면입니다. 각 파일명 아래에 화면 의미를 설명했습니다.</p>${shots.map(s => `<article><h2>${escape(s.filename)} · ${escape(s.title)}</h2><p>${escape(s.note)}</p><img src="${escape(s.filename)}" alt="${escape(s.title)}"></article>`).join("")}</main></html>`);
console.log(JSON.stringify({images: shots.length, checks: checks.length, output}));
