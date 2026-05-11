import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('dashboard renders Phase 0 modules and captures screenshot', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);

  // 确保测试间隔离：先注销可能存在的 KOOK 登录态
  await page.goto(`${baseURL}/kook/auth`);
  const revokeButton = page.locator('form[action="/kook/auth/revoke"] button');
  if (await revokeButton.isVisible().catch(() => false)) {
    await revokeButton.click();
  }

  await page.goto(`${baseURL}/dashboard`);
  await expect(page.getByRole('heading', { name: '仪表盘' })).toBeVisible();
  const kookStatus = page.locator('.topbar-actions');
  await expect(kookStatus).toContainText(/KOOK (未绑定|已注销)/);
  await expect(page.getByRole('heading', { name: '任务队列' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '创建抓取任务' })).toBeVisible();
  await expect(page.getByLabel('关键词搜索')).toBeVisible();
  await expect(page.getByLabel('随机任务')).toBeVisible();
  await expect(page.getByText('示例服务器')).toHaveCount(0);
  await expect(page.getByText('/api/tasks/1022/download.zip')).toHaveCount(0);
  await page.screenshot({ path: 'artifacts/screenshots/dashboard-final.png', fullPage: true });
});
