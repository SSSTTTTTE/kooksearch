const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const BASE_URL = 'http://127.0.0.1:3010';
const SCREENSHOT_DIR = path.join(__dirname, '..', 'artifacts', 'screenshots');

(async () => {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1365, height: 900 } });
  const page = await context.newPage();

  // 1. 登录
  await page.goto(`${BASE_URL}/login`);
  await page.fill('input[name="email"]', 'admin@example.com');
  await page.fill('input[name="password"]', 'phase0');
  await page.click('button[type="submit"]');
  await page.waitForURL(`${BASE_URL}/dashboard`);

  // 2. 进入 KOOK 授权页
  await page.goto(`${BASE_URL}/kook/auth`);
  await page.waitForSelector('#scan-login-button');

  // 3. 点击扫码绑定
  await page.click('#scan-login-button');
  
  // 等待状态文本更新（非默认空文本）
  await page.waitForFunction(() => {
    const el = document.querySelector('#scan-login-status');
    return el && el.textContent.trim().length > 0;
  }, { timeout: 10000 });
  
  const statusText = await page.textContent('#scan-login-status');
  console.log('Status after click:', statusText.trim());

  // 等待截图出现
  await page.waitForFunction(() => {
    const img = document.querySelector('#scan-login-image');
    return img && img.src && img.src.length > 0 && !img.src.includes('undefined');
  }, { timeout: 15000 });

  // 给截图加载一点时间
  await new Promise(r => setTimeout(r, 3000));

  // 截图保存
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'scan-login-test.png'), fullPage: true });
  console.log('Screenshot saved to', path.join(SCREENSHOT_DIR, 'scan-login-test.png'));

  // 获取图片 URL
  const imgSrc = await page.getAttribute('#scan-login-image', 'src');
  console.log('Image src:', imgSrc);

  // 检查图片是否加载成功（通过自然尺寸判断）
  const imgNaturalSize = await page.evaluate(() => {
    const img = document.querySelector('#scan-login-image');
    return img ? { width: img.naturalWidth, height: img.naturalHeight } : null;
  });
  console.log('Image natural size:', imgNaturalSize);

  // 再轮询几次状态
  for (let i = 0; i < 5; i++) {
    await new Promise(r => setTimeout(r, 3000));
    const currentStatus = await page.textContent('#scan-login-status');
    console.log(`Poll ${i + 1} status:`, currentStatus.trim());
  }

  await browser.close();
})();
