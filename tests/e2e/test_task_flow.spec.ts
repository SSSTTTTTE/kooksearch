import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('dashboard blocks search task creation before KOOK binding', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);

  await page.getByLabel('搜索关键词').fill('9577911194650617');
  await page.getByRole('button', { name: '搜索候选服务器' }).click();
  await expect(page.locator('.candidate-main')).not.toHaveCount(0);
  await page.getByRole('button', { name: '创建批量任务' }).click();
  await expect(page.locator('.notice.error')).toContainText(/KOOK/);
});

test('random form accepts count and keyword', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();

  await page.getByLabel('随机任务').check();
  await page.getByLabel('随机数量').fill('3');
  await page.getByLabel('随机关键词').fill('充值福利');
  await page.getByRole('button', { name: '随机获取' }).click();
  await expect(page.locator('.notice.error')).toContainText(/KOOK/);
});
