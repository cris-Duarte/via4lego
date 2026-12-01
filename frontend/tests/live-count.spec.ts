import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

async function scene(page: Page, detail: string) {
  await page.evaluate((next) => window.dispatchEvent(new CustomEvent('via4lego-test-scene', { detail: next })), detail);
}

test('conteo en vivo registra la madera y actualiza el grupo, el recorte y el empate', async ({ page }) => {
  await page.addInitScript(() => {
    const markers = [
      ['000000', '010110', '001010', '000110', '000100', '000000'],
      ['000000', '000000', '011110', '010010', '010100', '000000'],
      ['000000', '000110', '000110', '000100', '011010', '000000'],
      ['000000', '010010', '010010', '001000', '001100', '000000'],
    ];
    const positions = [[40, 40], [792, 40], [792, 592], [40, 592]];
    let current = 'empty';
    window.addEventListener('via4lego-test-scene', (event) => {
      current = (event as CustomEvent<string>).detail;
    });
    Object.defineProperty(Object.getPrototypeOf(navigator.mediaDevices), 'getUserMedia', {
      value: async function mockCamera() {
        const canvas = document.createElement('canvas');
        canvas.width = 880;
        canvas.height = 680;
        const context = canvas.getContext('2d')!;
        function render() {
          context.fillStyle = current === 'mint' ? '#83dcb1' : '#ab8959';
          context.fillRect(0, 0, 880, 680);
          if (current === 'mint') {
            context.fillStyle = '#05131d';
            context.fillRect(150, 160, 70, 28);
            context.fillRect(250, 160, 70, 28);
            return;
          }
          context.fillStyle = '#917143';
          context.fillRect(0, 300, 880, 10);
          markers.forEach((rows, i) => {
            if (current === 'no-marker' && i === 0) return;
            const [x, y] = positions[i];
            context.fillStyle = 'white';
            context.fillRect(x - 7, y - 7, 62, 62);
            rows.forEach((row, j) => [...row].forEach((color, k) => {
              context.fillStyle = color === '1' ? 'white' : 'black';
              context.fillRect(x + k * 8, y + j * 8, 8, 8);
            }));
          });
          if (current === 'empty') return;
          context.fillStyle = '#05131d';
          context.fillRect(150, 160, 70, 28);
          context.fillRect(250, 160, 70, 28);
          context.fillStyle = '#c91a09';
          context.fillRect(370, 160, 70, 28);
          if (current === 'tie' || current === 'red' || current === 'no-marker') {
            context.fillRect(470, 160, 70, 28);
          }
          if (current === 'red' || current === 'no-marker') {
            context.fillRect(570, 160, 70, 28);
          }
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
  const count = page.getByRole('status', { name: 'Piezas del grupo más numeroso' });
  const thumbnail = page.getByRole('img', { name: 'Pieza del grupo contado' });
  const surface = page.getByRole('combobox', { name: 'Superficie' });
  await expect(surface).toHaveValue('wood');
  await expect(count).toHaveText('—');
  await page.getByRole('button', { name: 'Activar cámara', exact: true }).click();
  await page.getByRole('button', { name: 'Registrar mesa vacía' }).click();
  await expect(count).toHaveText('0');

  await scene(page, 'black');
  await expect(count).toHaveText('2');
  await expect(thumbnail).toHaveAttribute('src', /^data:image\/jpeg;base64,/);
  const original = await thumbnail.getAttribute('src');
  await expect(page.getByText('Color distinto', { exact: true })).toBeVisible();

  await scene(page, 'tie');
  await expect(page.getByText('Empate entre grupos', { exact: true })).toBeVisible();
  await expect(count).toHaveText('—');
  await expect(thumbnail).toHaveCount(0);

  await scene(page, 'red');
  await expect(count).toHaveText('3');
  await expect(thumbnail).not.toHaveAttribute('src', original!);
  await expect(page.locator('.count-mark.representative')).toBeVisible();

  await scene(page, 'no-marker');
  await expect(count).toHaveText('—');
  await expect(page.getByText('Mostrá los cuatro marcadores ArUco completos.')).toBeVisible();
  await scene(page, 'red');
  await expect(count).toHaveText('3');

  await scene(page, 'mint');
  await surface.selectOption('mint');
  await expect(count).toHaveText('2');
  await page.getByRole('button', { name: 'Apagar cámara' }).click();
  await expect(count).toHaveText('—');
  await expect(page.getByText('Cámara inactiva', { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const numberBox = await count.boundingBox();
  const cameraBox = await page.getByRole('heading', { name: 'Cámara', exact: true }).boundingBox();
  expect(numberBox!.y + numberBox!.height).toBeLessThan(cameraBox!.y);
});
