// Portable, synthetic-only UI smoke checks and screen captures. Never use on production.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';

const {chromium, webkit, devices} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.VICABC_PREVIEW_BASE || 'http://127.0.0.1:8097';
const address = new URL(origin);
assert.equal(address.protocol, 'http:');
assert.equal(address.hostname, '127.0.0.1', 'Only the loopback synthetic preview is allowed');
assert.equal(address.pathname, '/');
const probe = await fetch(origin + '/auth/login', {redirect: 'error'});
assert.equal(probe.headers.get('x-vicabc-preview'), 'synthetic-local-only');
const output = path.resolve(process.argv[2] || 'outputs/screens');
await fs.mkdir(output, {recursive: true});
assert.equal((await fs.readdir(output)).length, 0, 'Choose an empty output folder; existing captures are not overwritten');

const launchOptions = {headless: true};
if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE) launchOptions.executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
const screenshots = [], checks = [], errors = [];
const browser = await chromium.launch(launchOptions);

async function visit(page, pathname) {
    // Audio preloading can keep the network busy; page structure is the readiness signal.
    const response = await page.goto(origin + pathname, {waitUntil: 'domcontentloaded'});
    assert.equal(response.status(), 200, pathname);
    assert.equal(response.headers()['x-vicabc-preview'], 'synthetic-local-only');
    await page.evaluate(() => document.fonts.ready);
}

async function shot(page, filename, title, selector) {
    const target = selector ? page.locator(selector).first() : page;
    await target.screenshot({path: path.join(output, filename), animations: 'disabled',
        ...(selector ? {} : {fullPage: true})});
    screenshots.push({filename, title});
}

async function checkWidth(page, screen) {
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 2, `${screen}: horizontal overflow ${overflow}`);
    checks.push({screen, horizontalOverflow: overflow});
}

try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
    page.on('pageerror', error => errors.push(error.message));
    for (const [role, filename, title, selector] of [
        ['admin', '01-admin-churches.png', '전체관리자 · 교회 검색과 관리', '.school-page'],
        ['master', '02-church-manager.png', '교회 총관리자 · 소속 교사·학생', '.school-page'],
        ['teacher', '03-teacher-students.png', '교사 · 담당 학생과 학습현황', '.school-page'],
        ['student-home', '04-student-home.png', '학생 홈 · 학년별 학습현황', '.reference-dashboard'],
        ['student', '05-student-profile.png', '학생 마이페이지 · 학습 기록', '.learning-overview'],
    ]) {
        await visit(page, '/__preview__/' + role);
        await shot(page, filename, title, selector);
        await checkWidth(page, role);
    }
    const village = page.locator('[data-domain="village"]');
    await village.getByRole('link', {name: '3학년', exact: true}).click();
    assert.equal(await village.locator('.learning-course-box').count(), 4);
    assert.match(await village.textContent(), /3학년/);
    await visit(page, '/voca/level/1/practice/word/1');
    await shot(page, '06-voca-practice.png', 'VOCA · 단어 학습과 공통 MP3');
    for (const removed of ['미리 듣기', '전체 발음 듣기', '공통 영어 음원']) {
        assert.equal(await page.getByText(removed, {exact: true}).count(), 0);
    }
    await visit(page, '/village/1');
    await shot(page, '07-village-practice.png', 'Village · 회화 학습');
    await visit(page, '/story/chapter/1');
    await shot(page, '08-bible-chapter.png', 'Bible Story · 챕터 학습');
    await visit(page, '/__preview__/admin');
    await page.locator('#church-query').fill('장성교회');
    await page.locator('.school-church-search button').click();
    assert.equal(await page.locator('.school-organization-card').count(), 1);
    assert.match(await page.locator('.school-organization-card').textContent(), /포항장성교회/);
    await visit(page, '/content/story/import');
    assert.equal(await page.locator('[name="csrf_token"]').count(), 1);
    assert.equal(await page.locator('[name="audio_zip"]').count(), 0);
    assert.deepEqual(errors, []);
} finally {
    await browser.close();
}

const mobile = await webkit.launch({headless: true});
try {
    const page = await mobile.newPage({...devices['iPhone 13']});
    page.on('pageerror', error => errors.push(error.message));
    await visit(page, '/__preview__/student-home');
    await shot(page, '09-mobile-student-home.png', '모바일 · 학생 홈 (WebKit 시뮬레이션)');
    await checkWidth(page, 'mobile-student-home');
    await visit(page, '/voca/level/1/practice/word/1');
    assert.equal(await page.locator('#btn-listen').count(), 1);
    await checkWidth(page, 'mobile-voca');
    assert.deepEqual(errors, []);
} finally {
    await mobile.close();
}

await fs.writeFile(path.join(output, 'verification.json'), JSON.stringify({
    syntheticLocalOnly: true, realMobileHardware: false, screenshots, checks, javascriptErrors: errors,
}, null, 2));
await fs.writeFile(path.join(output, 'README.md'), '# 주요 화면\n\n가상 사용자·임시 SQLite로 재현한 화면입니다. 운영 학생 데이터가 아닙니다.\n\n'
    + screenshots.map(({filename, title}) => `- [${title}](${filename})`).join('\n') + '\n');
await fs.writeFile(path.join(output, 'index.html'), '<!doctype html><html lang="ko"><meta charset="utf-8"><title>VICABC 주요 화면</title>'
    + '<style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:0 20px;background:#f3f5f8}img{width:100%;border:1px solid #ddd}section{margin:40px 0}</style>'
    + '<h1>VICABC 주요 화면</h1><p>가상 데이터 · 실제 학생 정보 없음 · 모바일은 WebKit 시뮬레이션</p>'
    + screenshots.map(({filename, title}) => `<section><h2>${title}</h2><a href="${filename}"><img src="${filename}" alt="${title}" loading="lazy"></a></section>`).join('')
    + '</html>');
console.log(`PASS: ${screenshots.length} synthetic screenshots, roles, search, grade selector, mobile layout and import form. ${output}`);
