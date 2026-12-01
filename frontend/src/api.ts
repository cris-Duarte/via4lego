export type Box = { x: number; y: number; w: number; h: number };

export type Part = {
  number: string;
  name: string;
  color_id: number;
  color_name: string;
  family: string;
  rgb?: string | null;
  thumbnail?: string | null;
  image_url?: string | null;
  bl_number?: string | null;
  bl_color?: number | null;
};

export type Color = { id: number; name: string; rgb: string; bl_id?: number | null };
export type PreviewBox = { box: Box; collision: boolean };
export type LiveMatch = 'unclassified' | 'match' | 'piece' | 'color' | 'both' | 'uncertain';
export type CountSurface = 'wood' | 'mint';
export type LiveCountFrame = {
  type: 'frame';
  surface: CountSurface;
  calibrated: boolean;
  background: 'needs_registration' | 'registering' | 'ready' | null;
  status: 'paused' | 'stabilizing' | 'tie' | 'review' | 'counting';
  count: number | null;
  representative: number | null;
  thumbnail: string | null;
  warning: string | null;
  detections: { box: Box; status: LiveMatch }[];
};
export type BackgroundCommand = { type: 'register_background' };
export type BackgroundReply = { type: 'background'; error: string | null };

export type Detection = PreviewBox & {
  id: string;
  length_mm: number | null;
  candidates: { part: Part; score: number }[];
  selected: Part | null;
};

export type ReviewRow = { id: string; box: Box; part: Part | null; discard: boolean };
export type BatchSummary = {
  id: string;
  created_at: string;
  confirmed_at: string | null;
  accepted: number | null;
};

export type Batch = BatchSummary & {
  kit_id: string;
  confirmed_ids: string[];
  photo_url: string;
  capture: {
    width: number;
    height: number;
    calibrated: boolean;
    engine: string;
    detections: Detection[];
    warning: string | null;
  };
  review: { rows: ReviewRow[] };
};

export type Confirmation = {
  accepted: number;
  added: number;
  confirmed_at: string | null;
  confirmed_ids: string[];
};

export type Kit = {
  id: string;
  name: string;
  set_code: string | null;
  set_name: string | null;
};

export type Count = {
  part: Part;
  expected: number | null;
  counted: number;
  missing: number;
  crops: string[];
};

export type Inventory = Kit & {
  rows: Count[];
  completeness: number | null;
  total: number;
  expected: number | null;
  missing: number;
  xml_unmapped: { number: string; color_name: string }[];
  batches: BatchSummary[];
};

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Error('No se pudo conectar con el servicio local.');
  }
  if (!response.ok) {
    const content = await response.json().catch(() => ({}));
    const message = content.detail;
    if (typeof message === 'string') throw new Error(message);
    if (Array.isArray(message)) throw new Error('Revisá los datos ingresados.');
    throw new Error('La operación no se pudo completar. Verificá el servicio local.');
  }
  return response.json() as Promise<T>;
}

export function json(method: 'POST' | 'PUT', payload: object): RequestInit {
  return { method, body: JSON.stringify(payload), headers: { 'Content-Type': 'application/json' } };
}

export function thumb(path: string): string {
  return '/api/thumbs/' + path.split('/').at(-1);
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : 'No se pudo completar la operación.';
}
