import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('dashboard random card creates a realtime scrape task', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);

  // 先通过手动授权绑定 KOOK（使用开发模式允许的 e2e-test-token）
  await page.goto(`${baseURL}/kook/auth`);
  await page.locator('textarea[name="authorization"]').fill('e2e-test-token');
  await page.locator('.manual-auth-form button').click();
  await expect(page.locator('.notice.success')).toContainText('授权已保存', { timeout: 10000 });

  await page.goto(`${baseURL}/dashboard`);
  const randomCard = page.locator('.random-form');
  await page.getByLabel('随机任务').check();
  await randomCard.getByLabel('随机数量').fill('3');
  await randomCard.getByLabel('随机关键词').fill('趣味单');
  await randomCard.getByRole('button', { name: '随机获取' }).click();

  await expect(page).toHaveURL(/\/tasks\/\d+$/);
  await expect(page.getByRole('heading', { name: /任务 #/ })).toBeVisible();
  await expect(page.getByText('9577911194650617')).toBeVisible();
  await expect(page.getByText('random_pool_insufficient')).toHaveCount(0);
  await expect(page.getByText('素材池不足')).toHaveCount(0);
});
