import { expect, test } from '@playwright/test';

test('conteo en vivo toma una referencia y sigue los cambios de la cámara', async ({ page }) => {
  await page.addInitScript(() => {
    let scene = 'initial';
    window.addEventListener('via4lego-test-scene', (event) => {
      scene = (event as CustomEvent<string>).detail;
    });
    Object.defineProperty(Object.getPrototypeOf(navigator.mediaDevices), 'getUserMedia', {
      value: async function mockCamera() {
        const canvas = document.createElement('canvas');
        canvas.width = 640;
        canvas.height = 400;
        const context = canvas.getContext('2d')!;
        function render() {
          context.fillStyle = '#83dcb1';
          context.fillRect(0, 0, 640, 400);
          if (scene === 'empty') return;
          context.fillStyle = '#05131d';
          context.fillRect(100, 130, 70, 28);
          if (scene === 'shorter') return;
          context.fillRect(220, 129, 28, 70);
          context.fillRect(310, 130, 45, 45);
          context.fillStyle = '#c91a09';
          context.fillRect(450, 130, 70, 28);
        }

        render();
        const stream = canvas.captureStream(30);
        const track = stream.getVideoTracks()[0];
        const timer = window.setInterval(() => {
          if (track.readyState === 'ended') window.clearInterval(timer);
          else render();
        }, 32);
        return stream;
      },
    });
  });

  await page.goto('/');
  expect(await page.evaluate(() => navigator.mediaDevices.getUserMedia.name)).toBe('mockCamera');
  await page.getByRole('button', { name: 'Conteo en vivo' }).click();
  const count = page.getByRole('status', { name: 'Piezas que coinciden' });
  await expect(count).toHaveText('—');
  await page.getByRole('button', { name: 'Activar cámara' }).click();
  await page.getByRole('button', { name: 'Elegir pieza 1 como referencia' }).click();
  await expect(count).toHaveText('2');
  await expect(page.getByText('Color distinto', { exact: true })).toBeVisible();
  await expect(page.getByText('Pieza distinta', { exact: true })).toBeVisible();
  await expect(page.getByText('2 distintas', { exact: true })).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('via4lego-test-scene', { detail: 'shorter' })));
  await expect(count).toHaveText('1');
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('via4lego-test-scene', { detail: 'empty' })));
  await expect(count).toHaveText('0');
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('via4lego-test-scene', { detail: 'initial' })));
  await expect(count).toHaveText('2');
  await page.getByRole('button', { name: 'Cambiar referencia' }).click();
  await expect(count).toHaveText('—');
  await page.getByRole('button', { name: 'Elegir pieza 3 como referencia' }).click();
  await expect(count).toHaveText('1');
  await page.getByRole('button', { name: 'Apagar cámara' }).click();
  await expect(count).toHaveText('—');
  await expect(page.getByText('Cámara inactiva', { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const numberBox = await count.boundingBox();
  const cameraBox = await page.getByRole('heading', { name: 'Cámara', exact: true }).boundingBox();
  expect(numberBox!.y + numberBox!.height).toBeLessThan(cameraBox!.y);
});
