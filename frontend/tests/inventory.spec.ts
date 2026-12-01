import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';

async function createKit(page: Page, name: string, code?: string) {
  await page.getByRole('button', { name: 'Nueva caja' }).click();
  await page.getByLabel('Nombre de la caja').fill(name);
  if (code) {
    await page.getByRole('radio', { name: /Set oficial/ }).check();
    await page.getByLabel('Código del set').fill(code);
  }
  await page.getByRole('button', { name: 'Crear caja' }).click();
  await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
  const box = await page.locator('.kit-button.current').boundingBox();
  const sidebar = await page.getByLabel('Cajas de inventario').boundingBox();
  expect(box!.x + box!.width).toBeLessThanOrEqual(sidebar!.x + sidebar!.width);
}

async function loadPhoto(page: Page) {
  const base64 = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 640;
    canvas.height = 400;
    const context = canvas.getContext('2d')!;
    context.fillStyle = '#83dcb1';
    context.fillRect(0, 0, 640, 400);
    context.fillStyle = '#05131d';
    context.fillRect(120, 100, 160, 25);
    context.fillStyle = '#c91a09';
    context.fillRect(365, 195, 155, 45);
    return canvas.toDataURL('image/png').split(',')[1];
  });
  await expect(page.getByRole('button', { name: 'Cargar foto' })).toBeEnabled();
  await page.locator('input[type=file]').setInputFiles({
    name: 'tapete.png', mimeType: 'image/png', buffer: Buffer.from(base64, 'base64'),
  });
  await expect(page.getByRole('heading', { name: 'Revisión del lote' })).toBeVisible();
}

async function download(page: Page, name: string) {
  const pending = page.waitForEvent('download');
  await page.getByRole('link', { name, exact: true }).click();
  const file = await pending;
  return readFile((await file.path())!);
}

test('caja libre, borrador persistente, revisión y evidencia en PDF', async ({ page }) => {
  await page.goto('/');
  await createKit(page, 'Repuestos del aula');
  await loadPhoto(page);
  await page.getByText('Identificar manualmente', { exact: true }).click();
  await page.getByLabel('Código de pieza').fill('32073');
  await page.getByLabel('Nombre de pieza').fill('Eje 5L');
  await page.getByLabel('Color de pieza').selectOption('0');
  await page.getByRole('button', { name: 'Aplicar identificación' }).click();
  await page.getByRole('button', { name: 'Sumar 1 pieza lista' }).click();
  await expect(page.getByRole('status').filter({ hasText: '1 pieza sumada' })).toBeVisible();

  await page.reload();
  await page.getByRole('button', { name: /1 en inventario · Pendiente/ }).click();
  await expect(page.getByText('0 listas · 1 pendientes', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Recorte 2', exact: true }).click();
  await page.getByRole('button', { name: 'Descartar recorte' }).click();
  await page.getByRole('button', { name: 'Cerrar lote' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Lote cerrado.' })).toBeVisible();
  const item = page.getByRole('row').filter({ hasText: 'Eje 5L' });
  await expect(item.getByText('Black')).toBeVisible();
  await expect(item.getByRole('link', { name: '1 foto' })).toBeVisible();
  expect((await download(page, 'Catálogo PDF')).subarray(0, 4).toString()).toBe('%PDF');
});

test('set oficial muestra los faltantes y exporta CSV y BrickLink XML', async ({ page }) => {
  await page.goto('/');
  await createKit(page, 'SPIKE del laboratorio', '45678-1');
  await page.getByRole('button', { name: 'Inventario', exact: true }).click();
  await expect(page.getByText('3 piezas faltantes de 3')).toBeVisible();
  await page.getByLabel('Solo faltantes').check();
  await expect(page.getByRole('row').filter({ hasText: 'Technic Control Hub' })).toBeVisible();
  const csv = (await download(page, 'CSV')).toString();
  expect(csv).toContain('32073,0,2,False');
  const xml = (await download(page, 'XML')).toString();
  expect(xml).toContain('<ITEMID>32073</ITEMID>');
  expect(xml).toContain('<COLOR>11</COLOR>');
  expect(xml).toContain('<MINQTY>2</MINQTY>');
});

test('cámara del navegador activa la superposición y permite capturar', async ({ browser, baseURL }) => {
  const context = await browser.newContext({ baseURL, permissions: ['camera'] });
  const page = await context.newPage();
  try {
    await page.goto('/');
    await createKit(page, 'Caja de cámara');
    await page.getByRole('button', { name: 'Activar cámara' }).click();
    await expect(page.getByText('En vivo', { exact: true })).toBeVisible();
    await expect(page.getByText('OpenCV', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Capturar lote' }).click();
    await expect(page.getByRole('heading', { name: 'Revisión del lote' })).toBeVisible();
  } finally {
    await context.close();
  }
});
