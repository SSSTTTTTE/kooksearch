import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('login and logout protect dashboard', async ({ page }) => {
  await page.goto(`${baseURL}/dashboard`);
  await expect(page).toHaveURL(`${baseURL}/login`);

  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);
  await expect(page.getByRole('heading', { name: '任务队列' })).toBeVisible();

  await page.getByRole('button', { name: '退出' }).click();
  await expect(page).toHaveURL(`${baseURL}/login`);

  await page.goto(`${baseURL}/dashboard`);
  await expect(page).toHaveURL(`${baseURL}/login`);
});
