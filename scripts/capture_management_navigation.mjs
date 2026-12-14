// Management entry checks against the synthetic local preview only.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.VICABC_PREVIEW_BASE || 'http://127.0.0.1:8101';
assert.equal(new URL(base).hostname, '127.0.0.1');
assert.equal((await fetch(base+'/auth/login')).headers.get('x-vicabc-preview'), 'synthetic-local-only');
const output = path.resolve(process.argv[2] || '../outputs/school-navigation-20261207');
await fs.mkdir(output,{recursive:true});
const browser = await chromium.launch({channel:'chrome',headless:true});
const context = await browser.newContext({viewport:{width:1440,height:1000}});
const page = await context.newPage();
const errors=[], checks=[], shots=[];
page.on('pageerror',error=>errors.push(error.message));
async function upperShot(filename,title,note) {
    await page.evaluate(()=>document.fonts.ready);
    const box=await page.locator('.account-management-entry').boundingBox();
    await page.screenshot({path:path.join(output,filename),clip:{x:0,y:0,width:page.viewportSize().width,height:Math.ceil(box.y+box.height+20)}});
    shots.push({filename,title,note});
}
try {
    await page.goto(base+'/__preview__/admin');
    for(const [pathname,label] of [['/','home'],['/auth/profile','profile']]) {
        await page.goto(base+pathname);
        await page.getByRole('link',{name:'전체 관리 페이지',exact:true}).click();
        assert.equal(new URL(page.url()).pathname,'/school/');
        await page.goto(base+pathname);
        for(const width of [1440,1024,390,320]) {
            await page.setViewportSize({width,height:1000});
            const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
            assert.ok(overflow<=1,`${label}/${width}: ${overflow}`);
            assert.equal(await page.locator('.account-management-button').isVisible(),true);
            if(pathname!=='/' && width<992) assert.equal(await page.locator('.account-management-shortcut').isVisible(),true);
            checks.push({page:label,width,overflow});
        }
        await page.setViewportSize({width:1440,height:1000});
        await upperShot(label==='home'?'01-admin-home-entry.png':'02-admin-profile-entry.png',label==='home'?'전체관리자 홈 · 관리 진입':'마이페이지 · 관리 진입','상단 전체 관리 메뉴와 녹색 전체 관리 페이지 버튼으로 새 관리 화면 진입');
    }
    await page.setViewportSize({width:390,height:1000});
    await upperShot('03-admin-mobile-entry.png','모바일 · 항상 보이는 관리 버튼','메뉴를 펼치지 않아도 상단 바로가기와 본문 버튼으로 진입');
    await page.locator('.account-management-shortcut').click();
    assert.equal(new URL(page.url()).pathname,'/school/');
    await page.setViewportSize({width:1440,height:1000});
    await page.goto(base+'/admin/');
    await page.getByRole('link',{name:'전체 관리 페이지',exact:true}).first().click();
    assert.equal(new URL(page.url()).pathname,'/school/');
    for(const [role,label] of [['master','교회 관리 페이지'],['teacher','담당 학생 관리 페이지']]) {
        await page.goto(base+'/__preview__/'+role);
        await page.goto(base+'/');
        await page.getByRole('link',{name:label,exact:true}).click();
        assert.equal(new URL(page.url()).pathname,'/school/');
    }
    await page.goto(base+'/__preview__/student-home');
    assert.equal(await page.locator('.account-management-button').count(),0);
    assert.equal(await page.locator('.account-management-link').count(),0);
    const plain=await browser.newContext({javaScriptEnabled:false,viewport:{width:390,height:1000}});
    const nojs=await plain.newPage();
    await nojs.goto(base+'/__preview__/admin');
    await nojs.goto(base+'/auth/profile');
    await nojs.locator('.account-management-shortcut').click();
    assert.equal(new URL(nojs.url()).pathname,'/school/');
    await plain.close();
    assert.deepEqual(errors,[]);
    checks.push({roleSpecificEntries:true,studentHidden:true,mobileWithoutJavaScript:true,pageErrors:errors});
} finally { await browser.close(); }
await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(checks,null,2));
await fs.writeFile(path.join(output,'captures.json'),JSON.stringify(shots,null,2));
await fs.writeFile(path.join(output,'index.html'),`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>관리 페이지 진입</title><style>body{font:15px/1.6 system-ui;background:#f4f7f5;color:#203c35;margin:0}main{max-width:1100px;margin:auto;padding:24px}article{background:white;border:1px solid #dce5df;border-radius:12px;padding:20px;margin:20px 0}img{max-width:100%;height:auto;display:block}article:last-child img{max-width:390px}</style><main><h1>관리 페이지 진입 · 2026-12-07</h1><p>독립된 로컬 더미 데이터입니다.</p>${shots.map(s=>`<article><h2>${s.filename} · ${s.title}</h2><p>${s.note}</p><img src="${s.filename}" alt="${s.title}"></article>`).join('')}</main></html>`);
console.log(JSON.stringify({images:shots.length,checks:checks.length,output}));
