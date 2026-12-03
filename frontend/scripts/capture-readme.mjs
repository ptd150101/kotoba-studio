import { chromium } from '@playwright/test';
import { mkdirSync } from 'node:fs';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
mkdirSync('visual-results', { recursive: true });
await page.goto('http://127.0.0.1:5173/');
await page.getByRole('heading', { level: 1 }).waitFor();
await page.screenshot({ path: 'visual-results/readme-home.png' });
await page.getByRole('button', { name: 'Tạo bài học mới' }).first().click();
await page.getByRole('dialog').waitFor();
await page.waitForTimeout(650); // Wait for the dialog entrance animation before capture.
await page.screenshot({ path: 'visual-results/readme-upload.png' });
await page.getByRole('dialog').getByRole('button', { name: 'Hủy' }).click();
await page.getByRole('button', { name: 'Xem bài học mẫu' }).click();
await page.getByRole('heading', { name: 'Một ngày ở Tokyo' }).waitFor();
await page.screenshot({ path: 'visual-results/readme-lesson.png' });
await page.getByRole('button', { name: 'Cài đặt', exact: true }).click();
await page.getByRole('heading', { name: 'Cài đặt xử lý' }).waitFor();
await page.screenshot({ path: 'visual-results/readme-settings.png', fullPage: true });
await browser.close();
