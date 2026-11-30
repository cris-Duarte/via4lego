import { expect, test } from 'vitest';
import { rectangle } from './review-math';

test('normalizes rectangles drawn backwards and clamps them to the visible photo', () => {
  expect(rectangle(0.5, 0.75, -0.1, 1.25)).toEqual({ x: 0, y: 0.75, w: 0.5, h: 0.25 });
});
