/* Local HTML only: outbound requests are blocked before opening the preview. */
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
let browser;

(async () => {
  const root = path.resolve(__dirname, "..");
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 }, deviceScaleFactor: 1 });
  const errors = [], external = [], checks = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    external.push(route.request().url());
    return route.abort();
  });
  await page.goto(pathToFileURL(path.join(root, "artifacts/preview.html")).href);
  const finalFrame = async () => {
    await page.locator("#scrub").evaluate(el => {
      el.value = el.max;
      el.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  const noOverflow = async () => {
    const bounds = await page.evaluate(() => ({
      content: document.documentElement.scrollWidth, viewport: innerWidth
    }));
    assert.ok(bounds.content <= bounds.viewport, JSON.stringify(bounds));
    const footers = await page.locator(".run-metrics").evaluateAll(nodes => nodes.map(el => ({
      width: el.clientWidth, content: el.scrollWidth,
      last: el === el.parentElement.lastElementChild,
      mixed: !!el.closest(".answer"),
      present: ["Agentloop", "Token"].every(x => el.textContent.includes(x)) &&
        (el.textContent.includes("tok/s") || el.textContent.includes("输出均速"))
    })));
    for (const f of footers) assert.ok(f.width >= f.content && f.last && !f.mixed && f.present, JSON.stringify(f));
  };
  const scenarioCount = await page.locator(".scenario").count();
  assert.equal(scenarioCount, 15);
  let framesChecked = 0;
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 1080 });
    for (let i = 0; i < scenarioCount; i++) {
      await page.locator(".scenario").nth(i).click();
      const max = Number(await page.locator("#scrub").getAttribute("max"));
      for (let j = 0; j <= max; j++) {
        await page.locator("#scrub").evaluate((el, value) => {
          el.value = value; el.dispatchEvent(new Event("input", { bubbles: true }));
        }, j);
        await noOverflow(); framesChecked++;
      }
      assert.ok(await page.locator(".answer,.plain-answer,.session-button").count());
    }
  }
  checks.push("all scenarios and every frame at 320, 390, 768 and 1440 px without page overflow");
  await page.getByRole("button", {name: /精简状态栏/}).click();
  await finalFrame();
  const compactPanel = page.locator(".run-metrics");
  const compactSummary = compactPanel.locator(":scope > summary");
  const compactText = await compactSummary.innerText();
  assert.ok(compactText.includes("8,760") && !compactText.includes("deepseek-flash"), compactText);
  await compactSummary.click();
  const expandedText = await compactPanel.innerText();
  for (const fact of ["deepseek-flash", "缓存", "30.6"]) assert.ok(expandedText.includes(fact), expandedText);
  checks.push("compact footer retains model, cache and output rate one click away");
  await page.locator('.scenario').nth(8).click();
  await finalFrame();
  const fullFooter = await page.locator('.run-metrics>summary').innerText();
  await page.locator('.scenario').nth(12).click();
  await finalFrame();
  const compactFooter = (await page.locator('.run-metrics>summary').innerText()).replace(/\s+/g, ' ');
  assert.ok(compactFooter.length < fullFooter.length);
  for (const fact of ['Agentloop 2', '36s', 'deepseek-flash', 'Token 8,760', '30.6 tok/s']) {
    assert.ok(compactFooter.includes(fact), compactFooter);
  }
  const exactAnswer = await page.locator('.answer').innerText();
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({width,height:1080}); await noOverflow();
    assert.equal(await page.locator('.answer').innerText(), exactAnswer);
  }
  checks.push('narrow topic footer retains exact model, token count, elapsed and rate with shorter labels');
  await page.locator(".scenario").nth(1).click();
  await finalFrame();
  assert.equal(await page.locator(".card").count(), 2);
  await page.locator(".process summary").first().click();
  assert.equal(await page.locator(".process").first().getAttribute("open"), "");
  await page.screenshot({ path: path.join(root, "artifacts/preview-desktop.png"), fullPage: true });
  checks.push("main and continuation remain separate; process disclosure works");
  await page.locator(".scenario").nth(2).click();
  await finalFrame();
  assert.equal(await page.locator("#send-count").textContent(), "1");
  checks.push("lost ACK scenario ends with one committed reply");
  await page.locator(".scenario").nth(3).click();
  await finalFrame();
  assert.ok(!(await page.locator("#cards").innerText()).includes("迟到内容"));
  checks.push("late output is absent after cancellation");
  await page.locator(".scenario").nth(5).click();
  assert.ok((await page.locator(".status").innerText()).includes("未完成"));
  assert.equal(await page.locator(".card").count(), 1);
  await page.locator(".scenario").nth(6).click();
  await page.locator("#scrub").evaluate(el => {
    el.value = Number(el.max) - 1; el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  assert.ok((await page.locator(".card").innerText()).includes("长文预览"));
  const liveTail = await page.locator(".card .answer").getAttribute("data-full");
  assert.ok(liveTail.length > 0 && liveTail.length <= 1200);
  await finalFrame();
  const pieces = await page.locator(".plain-answer").allTextContents();
  assert.ok(pieces.length > 1);
  assert.ok(pieces.join("").endsWith("全文结束 · END"));
  const expected = await page.evaluate(() => JSON.parse(document.querySelector("#preview-data").textContent).scenarios[6].frames.at(-1).texts.join(""));
  assert.equal(pieces.join(""), expected);
  checks.push("error remains one card; long answer preserves every chunk and tail");
  await page.locator("#reset").click();
  assert.equal(await page.locator("#play").textContent(), "暂停");
  await page.locator("#play").click();
  assert.equal(await page.locator("#play").textContent(), "播放");
  await page.locator("#reduce").check();
  assert.ok(await page.locator("#play").isDisabled());
  await page.locator("#reset").click();
  assert.equal(await page.locator("#scrub").inputValue(), "0");
  checks.push("play, pause, replay, scrubbing and reduced motion work");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".scenario").nth(4).click();
  assert.equal(await page.locator(".answer table").count(), 1);
  assert.equal(await page.locator(".answer pre").count(), 1);
  await page.locator('[data-width="mobile"]').click();
  await noOverflow();
  await page.screenshot({ path: path.join(root, "artifacts/preview-mobile.png"), fullPage: true });
  checks.push("mobile code and table render; width control works");
  await page.locator("#theme").click();
  assert.equal(await page.locator("#theme").getAttribute("aria-pressed"), "true");
  await noOverflow();
  await page.screenshot({ path: path.join(root, "artifacts/preview-dark.png"), fullPage: true });
  // Clear the manual preference so disabled state proves the media change
  // was handled, rather than passing on an earlier checkbox selection.
  await page.locator("#reduce").uncheck();
  assert.ok(await page.locator("#play").isEnabled());
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForFunction(() => document.querySelector("#reduce").checked && document.querySelector("#play").disabled);
  checks.push("dark preview and system reduced-motion preference work");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  // matchMedia change is asynchronous; wait for its UI update before the
  // next interaction instead of racing it with a checkbox click.
  await page.waitForFunction(() => !document.querySelector("#reduce").checked);
  await page.locator(".scenario").nth(8).click();
  const stats = await page.locator(".run-metrics > summary").innerText();
  assert.ok(stats.includes("36秒"));
  assert.ok(stats.includes("deepseek-flash") && stats.includes("30.6 tok/s") && stats.includes("8,760"));
  await page.locator(".run-metrics").scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(root, "artifacts/preview-metrics-mobile.png"), fullPage: true });
  await page.locator(".card").screenshot({ path: path.join(root, "artifacts/footer-mobile.png") });
  await page.locator('#presentation').selectOption('typewriter');
  const first = await page.evaluate(() => { frameIndex = 1; draw(true, true); return document.querySelector(".answer").innerText; });
  await page.waitForFunction(initial => document.querySelector(".answer").innerText.length > initial.length, first);
  const next = await page.locator(".answer").innerText();
  assert.ok(next.length > first.length);
  await page.waitForFunction(() => document.querySelector(".answer").innerText === document.querySelector(".answer").dataset.full);
  await page.evaluate(() => { frameIndex = 1; draw(true, true); });
  await page.locator("#reduce").check();
  assert.equal(await page.locator(".answer").innerText(), await page.locator(".answer").getAttribute("data-full"));
  checks.push("reported usage totals; progressive typewriter; reduced motion immediately reveals full text");
  await page.locator(".scenario").nth(9).click();
  await page.getByRole("combobox", { name: "切换会话" }).selectOption({label:"方案讨论"});
  assert.ok((await page.locator(".desk-current").innerText()).includes("方案讨论"));
  await page.getByRole("button", { name: "新建会话", exact: true }).click();
  assert.ok((await page.locator(".desk-current").innerText()).includes("新会话"));
  await page.getByRole("button", { name: "另开话题", exact: true }).click();
  assert.equal(await page.locator(".card").count(), 3);
  assert.ok(await page.getByRole("button", { name: "新建会话", exact: true }).isDisabled());
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  await page.locator(".session-desk summary").first().click();
  await page.getByRole("button", { name: "打字机 · 开", exact: true }).click();
  assert.equal(await page.getByRole("button", { name: "打字机 · 关", exact: true }).count(), 1);
  await page.getByRole('button', { name: '状态动效 · 开', exact: true }).click();
  assert.equal(await page.getByRole('button', { name: '状态动效 · 关', exact: true }).count(), 1);
  assert.equal(await page.getByRole('button', { name: '打字机 · 关', exact: true }).count(), 1);
  await page.getByRole('button', { name: '打字机 · 关', exact: true }).click();
  assert.equal(await page.getByRole('button', { name: '状态动效 · 关', exact: true }).count(), 1);
  assert.equal(await page.getByRole('button', { name: '打字机 · 开', exact: true }).count(), 1);
  await noOverflow();
  await page.screenshot({ path: path.join(root, "artifacts/preview-sessions-mobile.png"), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1080 });
  await page.locator("#theme").click();
  await page.locator('[data-width="desktop"]').click();
  await page.screenshot({ path: path.join(root, "artifacts/preview-sessions-desktop.png"), fullPage: true });
  await page.locator(".scenario").nth(8).click();
  await page.locator(".card").screenshot({ path: path.join(root, "artifacts/footer-desktop.png") });
  await page.locator(".process > summary").click();
  assert.equal(await page.locator(".loop-detail").filter({hasText:"核对参考资料"}).getAttribute("open"), "");
  const detail = await page.locator(".process > .steps").innerText();
  assert.ok(detail.includes("核对参考资料") && detail.includes("✓"));
  assert.equal(detail.split("核对参考资料").length-1,1);
  assert.ok(detail.includes("比较资料中的关键结论"));
  assert.ok(!detail.includes("0.0s") && !detail.includes("· 已完成"));
  const markers = await page.locator('.process summary').evaluateAll(nodes => nodes.map(el => ({
    before: getComputedStyle(el, '::before').content,
    after: getComputedStyle(el, '::after').content
  })));
  assert.ok(markers.every(m => ['none', 'normal', '""'].includes(m.before) && m.after !== 'none'));
  assert.equal(await page.locator(".usage-summary:visible").count(), 1);
  const facts = await page.locator(".process > .steps").innerText();
  assert.ok(/用量\s+输入/.test(facts) && !facts.includes("耗时参考已积累"));
  const usage = page.locator('.usage-summary');
  assert.equal(await usage.locator('summary').count(),0);
  assert.ok(facts.includes('非缓存输入') && facts.includes('工具回传') && facts.includes('含推理'));
  await page.locator(".card").screenshot({ path: path.join(root, "artifacts/footer-expanded-desktop.png") });
  checks.push("footer remains last and separate in every streaming/terminal frame; model and reported turn-average output rate; no footer overflow");
  checks.push("offline session panel switches, creates, opens parallel topics and independently toggles typing and state motion; busy switch disabled");
  await page.getByRole('button',{name:'理解配置',exact:true}).click();
  assert.equal(await page.locator('#design-guide').getAttribute('open'),'');
  const beforeConfig=await page.locator('.answer').innerText();
  await page.locator('#preview-decoration').uncheck();
  await page.locator('#preview-density').selectOption('compact');
  assert.equal(await page.locator('.answer').innerText(),beforeConfig);
  assert.equal(await page.locator('.card>.status').isVisible(),false);
  assert.ok(await page.locator('.run-metrics').isVisible());
  await page.getByRole('button',{name:'恢复预览默认',exact:true}).click();
  assert.ok(await page.locator('.card>.status').isVisible());
  for(const width of [320,390,768,1440]){await page.setViewportSize({width,height:1080});await noOverflow();}
  await page.getByRole('button',{name:'体验多会话',exact:true}).click();
  await page.getByRole('button',{name:'另开话题',exact:true}).click();
  assert.ok((await page.locator('#cards').innerText()).includes('话题 A · 资料整理'));
  assert.ok((await page.locator('#cards').innerText()).includes('话题 B · 预算核对'));
  assert.ok((await page.locator('#cards').innerText()).includes('资料整理'));
  checks.push('configuration preview preserves answer and metrics; two topics show distinct context and usage');
  // The design proposal is driven by the same bounded CardKit data. Changing
  // cosmetics must not change text, hide failures, or reset a reader's panel.
  await page.locator('#reduce').uncheck();
  await page.getByRole('button',{name:'等待动画',exact:true}).click();
  assert.equal(await page.locator('.answer').count(),0);
  const waitingOrbit=page.locator('.stream-state .motion-indicator img:visible');
  assert.equal(await waitingOrbit.count(),1);
  assert.ok((await waitingOrbit.boundingBox()).width<=16);
  const sky = page.locator('.card .header-engraving').first();
  assert.equal(await sky.getAttribute('data-shown'),'galaxy');
  await page.evaluate(()=>{window.heldSky=document.querySelector('.header-engraving');draw();});
  assert.ok(await sky.evaluate(el=>el===window.heldSky));
  const badge=page.locator('.card .status-phase').first();
  assert.equal(await badge.innerText(),'待首字');
  await page.locator('.process > summary').first().click();
  const expanded=await page.locator('.process').first().evaluate(el=>el.open);
  await page.getByRole('button',{name:'工具执行中',exact:true}).click();
  assert.equal(await badge.innerText(),'调用中');
  assert.equal(await page.locator('.answer').count(),0);
  assert.ok((await page.locator('.stream-state').innerText()).includes('web_search'));
  await page.getByRole('button',{name:'两段之间',exact:true}).click();
  assert.equal(await badge.innerText(),'回复中');
  assert.ok((await page.locator('.answer').innerText()).includes('周六上午'));
  assert.equal(await page.locator('.process').first().evaluate(el=>el.open),expanded);
  assert.ok(await sky.evaluate(el=>el===window.heldSky));
  checks.push('native stage badge distinguishes a tool before first text, the returning answer and quiet waits; shortcuts retain open details and the same sky');
  await page.locator('#reduce').check();
  assert.equal(await sky.getAttribute('data-shown'),'still');
  await page.locator('#reduce').uncheck();
  const firstFrame=await sky.screenshot();
  await page.waitForTimeout(640);
  assert.ok(!firstFrame.equals(await sky.screenshot()),'header pixels change without new events');
  await finalFrame();
  assert.equal(await sky.getAttribute('data-shown'),'still');
  await sky.evaluate(el=>el.decode());
  const settledSky=await sky.screenshot();
  await page.waitForTimeout(640);
  assert.ok(settledSky.equals(await sky.screenshot()),'completed header stays still');
  assert.equal(await page.locator('.stream-state').count(),0);
  checks.push('header galaxy animates during quiet waits, freezes on completion, respects reduced motion and reuses the image across text updates');

  await page.getByRole('button',{name:'体验 Agentloop',exact:true}).click();
  await page.locator('#presentation').selectOption('immediate');
  const instant=await page.evaluate(()=>{draw(true,true);return {shown:document.querySelector('.answer').innerText,full:document.querySelector('.answer').dataset.full};});
  assert.ok(instant.shown.includes('手工装订'));
  assert.equal(await page.evaluate(()=>typingTimer),null);
  const originalText=await page.locator('.answer').innerText();
  const trouble=page.locator('[data-panel$=":loop_2"]');
  assert.equal(await trouble.getAttribute('open'),'');
  await trouble.locator('summary').click();
  await page.evaluate(()=>draw());
  assert.equal(await trouble.getAttribute('open'),null);
  await trouble.locator('summary').click();
  assert.ok((await trouble.innerText()).includes('请求超时'));
  assert.ok((await trouble.innerText()).includes('read_file'));
  await trouble.locator('summary').focus();
  const scrollBefore=await page.locator('#stage').evaluate(el=>el.scrollTop);
  await page.evaluate(()=>draw());
  assert.equal(await trouble.getAttribute('open'),'');
  assert.ok(await trouble.locator('summary').evaluate(el=>el===document.activeElement));
  assert.equal(await page.locator('#stage').evaluate(el=>el.scrollTop),scrollBefore);
  await page.locator('[data-design="legacy"]').click();
  assert.equal(await page.locator('.answer').innerText(),originalText);
  assert.equal(await trouble.getAttribute('open'),'');
  await page.locator('#activity-mode').selectOption('static');
  assert.equal(await page.locator('.activity-ripple:visible').count(),0);
  await page.locator('[data-design="modern"]').click();
  assert.equal(await page.locator('.answer').innerText(),originalText);
  await page.locator('#activity-mode').selectOption('static');
  assert.equal(await page.locator('.motion-indicator img:visible').count(),0);
  await page.getByRole('button',{name:'等待动画',exact:true}).click();
  await page.locator('#activity-mode').selectOption('orbit');
  assert.ok(await page.locator('.motion-indicator img:visible').count()>0);
  await page.locator('#reduce').check();
  assert.equal(await page.locator('.motion-indicator img:visible').count(),0);
  await page.locator('#reduce').uncheck();
  await page.getByRole('button',{name:'体验 Agentloop',exact:true}).click();
  assert.equal(await page.locator('.stream-state .motion-indicator img').count(),1);
  for(const style of ['paper','fog','graphite']){
    await page.locator('#visual-style').selectOption(style);
    for(const width of [320,390,768,1440]){
      await page.setViewportSize({width,height:1080});await noOverflow();
    }
    assert.equal(await page.locator('.answer').innerText(),originalText);
  }
  await page.locator('#visual-style').selectOption('paper');
  const visualDir=path.resolve(root,process.env.PREVIEW_ARTIFACT_DIR||'artifacts/visual-20261107');fs.mkdirSync(visualDir,{recursive:true});
  await page.locator('.workspace').screenshot({path:path.join(visualDir,'expanded-desktop.png')});
  await page.setViewportSize({width:390,height:1080});
  await page.locator('.workspace').screenshot({path:path.join(visualDir,'expanded-mobile.png')});
  await finalFrame();
  assert.equal(await page.locator('.motion-indicator img:visible').count(),0);
  checks.push('visual variants preserve answers, failure details, nested open state and focus; immediate output and state-bound GIF with static fallback');
  await page.getByRole('button',{name:'100 轮展开',exact:true}).click();
  const roundCount=await page.locator('.loop-round').count();
  assert.equal(roundCount,5);
  assert.ok(await page.locator('details.loop-round:not([open])').count() >= 1);
  const longText=await page.locator('.process').innerText();
  assert.ok(longText.includes('共 100 轮') && longText.includes('较早关键调用'));
  const older = page.locator('.older-calls');
  assert.equal(await older.getAttribute('open'),null);
  assert.ok(!longText.includes('请求超时'));
  await older.locator('summary').click();
  assert.ok((await older.innerText()).includes('请求超时'));
  await older.locator('summary').click();
  const nativeBytes=await page.evaluate(()=>new TextEncoder().encode(JSON.stringify(data.scenarios[active].frames[frameIndex].cards[0])).length);
  assert.ok(nativeBytes<24000);
  for(const width of [320,390,768,1440]){
    await page.setViewportSize({width,height:1080});
    await page.locator('.loop-detail').evaluateAll(nodes=>nodes.forEach(el=>{if(el.tagName==='DETAILS')el.open=true;}));
    await noOverflow();
    const roundNumber = page.locator('.round-number').filter({hasText:/^100$/});
    assert.equal(await roundNumber.evaluate(el => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return range.getClientRects().length;
    }),1);
  }
  await page.locator('.workspace').screenshot({path:path.join(visualDir,'hundred-rounds.png')});
  checks.push(`100 native rounds produce ${roundCount} recent rows and a ${nativeBytes}-byte card; important older failure remains accessible`);
  await page.locator('.scenario').nth(12).click(); await finalFrame();
  await page.setViewportSize({width:390,height:1080});
  await page.locator('.workspace').screenshot({path:path.join(visualDir,'narrow-footer.png')});
  assert.deepEqual(errors, []);
  assert.deepEqual(external, []);
  const report = { passed: true, checks, browser_errors: errors, external_requests: external,
    viewports: [320, 390, 768, 1440], frames_checked: framesChecked,
    hundred_rounds: {recent_rows:roundCount,card_bytes:nativeBytes},
    note: "Local HTML simulation only; not Feishu client rendering acceptance." };
  fs.writeFileSync(path.join(root, "artifacts/ui-verification.json"), JSON.stringify(report, null, 2) + "\n");
  await browser.close();
  console.log(JSON.stringify(report, null, 2));
})().catch(async error => {
  console.error(error);
  if (browser) await browser.close();
  process.exitCode = 1;
});
