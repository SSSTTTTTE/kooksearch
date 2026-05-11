import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('dashboard searches discovery candidates and creates batch tasks', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);

  await expect(page.getByRole('heading', { name: '创建抓取任务' })).toBeVisible();
  await page.getByLabel('关键词搜索').check();
  await page.getByLabel('搜索关键词').fill('Club');
  const beforeSearchUrl = page.url();
  await page.getByRole('button', { name: '搜索候选服务器' }).click();

  await expect(page).toHaveURL(beforeSearchUrl);
  await expect(page.locator('.candidate-main').filter({ hasText: '方块电竞俱乐部' })).toHaveCount(1);
  await expect(page.getByText('fixture 命中“Club”（未实时联调）')).not.toHaveCount(0);
  await expect(page.getByRole('button', { name: '创建批量任务' })).toBeVisible();

  await expect(page.getByRole('button', { name: '创建批量任务' })).toBeEnabled();
  await expect(page.getByText('discovery_batch')).not.toBeVisible();
});
