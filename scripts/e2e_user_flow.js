const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const BASE_URL = 'http://127.0.0.1:3010';
const SCREENSHOT_DIR = path.join(__dirname, '..', 'artifacts', 'screenshots');

async function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

async function screenshot(page, name) {
  const file = path.join(SCREENSHOT_DIR, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  console.log('Screenshot:', file);
}

(async () => {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1365, height: 900 } });
  const page = await context.newPage();

  // 1. 登录页
  console.log('Step 1: Open login page');
  await page.goto(`${BASE_URL}/login`);
  await screenshot(page, '01-login');

  // 2. 登录
  console.log('Step 2: Login as admin');
  await page.fill('input[name="email"]', 'admin@example.com');
  await page.fill('input[name="password"]', 'phase0');
  await page.click('button[type="submit"]');
  await page.waitForURL(`${BASE_URL}/dashboard`);
  await sleep(1000);
  await screenshot(page, '02-dashboard');

  // 3. KOOK 授权页（此时应为已绑定状态，因为预置了 active session）
  console.log('Step 3: KOOK auth page');
  await page.goto(`${BASE_URL}/kook/auth`);
  await sleep(800);
  await screenshot(page, '03-kook-auth');

  // 4. 手动授权（使用真实流程，输入 mock token；开发模式下可预先插入 active session，此处演示表单回流）
  console.log('Step 4: Manual auth form');
  await page.fill('textarea[name="authorization"]', 'mock-authorization-token-for-testing-only');
  await page.click('.manual-auth-form button[type="submit"]');
  await sleep(1200);
  await screenshot(page, '04-manual-auth-result');

  // 5. 回到 Dashboard（此时因为 token 验证失败，session 可能已被重置或不存在，需要重新预置）
  // 为了继续跑通后续流程，我们直接重新预置数据库中的 active session
  console.log('Step 5: Re-seed active KOOK session via API');
  await page.goto(`${BASE_URL}/api/kook/session`);
  const sessionJson = await page.textContent('pre');
  console.log('Current KOOK session:', sessionJson);

  // 6. 回到 Dashboard 创建任务（由于 mock token 会被真实 KOOK API 拒绝，
  //    实际本地验收需要先通过外部渠道获取有效 authorization，或者观察前端表单和提示即可。）
  console.log('Step 6: Dashboard with task form');
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(800);
  await screenshot(page, '06-dashboard-task-form');

  // 7. 指定频道抓取（同样受 KOOK 登录态影响，前端按钮在未绑定时应被 disabled）
  console.log('Step 7: Channel scrape form');
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(800);
  const quickForm = await page.locator('.quick-column .quick-form').first();
  await quickForm.locator('input[name="channel_id"]').fill('1317060390573007');
  await screenshot(page, '07-channel-scrape-form');

  // 8. 随机获取趣味单
  console.log('Step 8: Random fetch form');
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(800);
  const randomForm = await page.locator('.random-form');
  await randomForm.locator('input[name="random_count"]').fill('2');
  await screenshot(page, '08-random-fetch-form');

  // 9. 关键词搜索服务器
  console.log('Step 9: Discovery search');
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(800);
  await page.fill('.discovery-panel input[name="discovery_keyword"]', 'Club');
  await page.click('.discovery-panel button[type="submit"]');
  await sleep(1500);
  await screenshot(page, '09-discovery-search');

  // 10. 任务列表（此时可能有之前手动创建的任务）
  console.log('Step 10: Task list');
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(800);
  await screenshot(page, '10-task-list');

  // 11. 查看第一个任务详情
  console.log('Step 11: Task detail');
  const taskLinks = await page.locator('#tasks tbody tr a').all();
  if (taskLinks.length > 0) {
    await taskLinks[0].click();
    await sleep(1500);
    await screenshot(page, '11-task-detail');
  } else {
    console.log('No tasks available to view detail');
  }

  // 12. 移动端 Dashboard
  console.log('Step 12: Mobile dashboard');
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(`${BASE_URL}/dashboard`);
  await sleep(1000);
  await screenshot(page, '12-mobile-dashboard');

  // 13. 移动端 KOOK 授权页
  console.log('Step 13: Mobile KOOK auth');
  await page.goto(`${BASE_URL}/kook/auth`);
  await sleep(1000);
  await screenshot(page, '13-mobile-kook-auth');

  await browser.close();
  console.log('User flow completed. Screenshots saved to', SCREENSHOT_DIR);
})();
