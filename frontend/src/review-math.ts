import type { Box } from './api';

export function rectangle(ax: number, ay: number, bx: number, by: number): Box {
  ax = Math.min(1, Math.max(0, ax));
  ay = Math.min(1, Math.max(0, ay));
  bx = Math.min(1, Math.max(0, bx));
  by = Math.min(1, Math.max(0, by));
  return { x: Math.min(ax, bx), y: Math.min(ay, by), w: Math.abs(ax - bx), h: Math.abs(ay - by) };
}
