import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const baseURL = process.env.BASE_URL || 'http://127.0.0.1:3001';
const root = process.cwd();

test('browser automation source refuses microphone and dismisses unsafe dialogs', async () => {
  const browserLogin = fs.readFileSync(path.join(root, 'app/browser_login.py'), 'utf8');
  const policy = fs.readFileSync(path.join(root, 'app/temporary_join_policy.py'), 'utf8');

  expect(browserLogin).toContain('browser_context_options()');
  expect(browserLogin).toContain('dialog.dismiss()');
  expect(policy).toContain('"permissions": []');
  expect(policy).toContain('--disable-features=MediaStream');
  expect(`${browserLogin}\n${policy}`).not.toContain('grant_permissions');
  expect(`${browserLogin}\n${policy}`).not.toContain('microphone"]');
});

test('dashboard blocks unauthorized task creation without credentials', async ({ page }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByLabel('用户名').fill('admin@example.com');
  await page.getByLabel('密码').fill('phase0');
  await page.getByRole('button', { name: '进入仪表盘' }).click();

  await page.getByLabel('搜索关键词').fill(`safety-${Date.now()}`);
  await page.getByRole('button', { name: '搜索候选服务器' }).click();
  await page.getByRole('button', { name: '创建批量任务' }).click();
  await expect(page.locator('.notice.error')).toContainText(/KOOK/);
  await expect(page.locator('body')).not.toContainText(/authorization|cookie|PHPSESSID/i);
});
