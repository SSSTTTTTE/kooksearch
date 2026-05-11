import { test, expect } from '@playwright/test';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';

test('kook auth page exposes phase 2 controls without secrets', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();
  await expect(page).toHaveURL(`${baseURL}/dashboard`);

  await page.goto(`${baseURL}/kook/auth`);
  await expect(page.getByRole('heading', { name: 'KOOK 授权' })).toBeVisible();
  await expect(page.getByRole('button', { name: '扫码绑定' })).toBeVisible();
  await expect(page.getByRole('button', { name: '保存并检查' })).toBeVisible();
  await expect(page.getByRole('button', { name: '健康检查' })).toBeVisible();
  await expect(page.getByRole('button', { name: '注销 KOOK' })).toBeVisible();

  await page.getByRole('button', { name: '扫码绑定' }).click();
  await expect(page.locator('#scan-login-status')).toContainText(/扫码登录已启动|等待扫码|扫码绑定未完成/);
  await expect(page.locator('#scan-login-preview')).toBeVisible();
  await page.getByRole('button', { name: '健康检查' }).click();
  await expect(page).toHaveURL(`${baseURL}/kook/auth`);
  await expect(page.locator('#health-check-status')).toContainText(/当前 KOOK 登录状态正常|当前未绑定 KOOK|已过期|不可用|被限流/);
  await expect(page.locator('body')).not.toContainText('auth_value');
  await expect(page.locator('body')).not.toContainText('cookie_json');
  await expect(page.locator('body')).not.toContainText('super-sensitive');
});
