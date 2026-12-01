import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Check, CircleAlert, Crosshair, PencilLine, Plus, Save, Search, Trash2 } from 'lucide-react';
import { useRef, useState } from 'react';
import type { FormEvent, PointerEvent } from 'react';
import { api, errorText, json, thumb } from './api';
import type { Batch, Box, Color, Confirmation, Detection, Part, ReviewRow } from './api';
import { boxStyle } from './Camera';
import { rectangle } from './review-math';

function hasIdentity(row: ReviewRow) {
  return row.part !== null && row.part.color_id >= 0;
}

function newPart(number: string, name: string): Part {
  return { number, name, color_id: -1, color_name: 'Por elegir', family: 'Otras piezas' };
}

export function ReviewPanel({
  kitId, batch, onBack, onConfirmed,
}: {
  kitId: string; batch: Batch; onBack: () => void; onConfirmed: (amount: number) => void;
}) {
  const client = useQueryClient();
  const [rows, setRows] = useState(batch.review.rows);
  const [selected, setSelected] = useState(batch.review.rows.find((row) => !row.discard && !hasIdentity(row))?.id ?? batch.review.rows[0]?.id);
  const [mode, setMode] = useState<'add' | 'adjust' | null>(null);
  const [outline, setOutline] = useState<Box | null>(null);
  const anchor = useRef<{ x: number; y: number } | null>(null);
  const [saved, setSaved] = useState(false);
  const [notice, setNotice] = useState('');
  const current = rows.find((row) => row.id === selected);
  const detections = new Map(batch.capture.detections.map((row) => [row.id, row]));
  const counted = new Set(batch.confirmed_ids);
  const open = rows.filter((row) => !row.discard && !counted.has(row.id));
  const pending = open.filter((row) => !hasIdentity(row)).length;
  const ready = open.length - pending;
  const locked = batch.confirmed_at !== null;
  const currentCounted = !!current && counted.has(current.id);
  const path = '/api/batches/' + batch.id;
  const save = useMutation({
    mutationFn: () => api<Batch>(path, json('PUT', { rows })),
    onSuccess: (updated) => {
      client.setQueryData(['batch', batch.id], updated);
      setRows(updated.review.rows);
      setSaved(true);
    },
  });
  const confirm = useMutation({
    mutationFn: () => api<Confirmation>(path + '/confirm?partial=true', json('POST', { rows })),
    onSuccess: (result) => {
      client.setQueryData<Batch>(['batch', batch.id], (previous) => previous && ({
        ...previous, accepted: result.accepted, confirmed_ids: result.confirmed_ids,
        confirmed_at: result.confirmed_at, review: { rows },
      }));
      void client.invalidateQueries({ queryKey: ['kit', kitId] });
      void client.invalidateQueries({ queryKey: ['batch', batch.id] });
      if (result.confirmed_at) {
        onConfirmed(result.added);
      } else {
        setNotice(result.added > 0
          ? result.added + (result.added === 1 ? ' pieza sumada.' : ' piezas sumadas.')
          : 'Las piezas listas ya están en el inventario.');
        setMode(null);
        setSaved(true);
      }
    },
  });
  const busy = save.isPending || confirm.isPending;
  const issue = save.error || confirm.error;
  const original = current ? detections.get(current.id) : undefined;
  const currentDetection = current && original && JSON.stringify(current.box) === JSON.stringify(original.box)
    ? original : undefined;

  function updateRow(id: string, values: Partial<ReviewRow>) {
    setSaved(false);
    setRows((previous) => previous.map((row) => row.id === id ? { ...row, ...values } : row));
  }

  function chooseRow(id: string) {
    setMode(null);
    setSelected(id);
  }

  function point(event: PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    return { x: (event.clientX - bounds.left) / bounds.width, y: (event.clientY - bounds.top) / bounds.height };
  }

  function startBox(event: PointerEvent<HTMLDivElement>) {
    if (!mode || locked || busy || event.button !== 0) return;
    anchor.current = point(event);
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveBox(event: PointerEvent<HTMLDivElement>) {
    if (!anchor.current) return;
    const end = point(event);
    setOutline(rectangle(anchor.current.x, anchor.current.y, end.x, end.y));
  }

  function finishBox(event: PointerEvent<HTMLDivElement>) {
    if (!anchor.current) return;
    const end = point(event);
    const box = rectangle(anchor.current.x, anchor.current.y, end.x, end.y);
    anchor.current = null;
    setOutline(null);
    if (box.w < 0.006 || box.h < 0.006) return;
    if (mode === 'adjust' && current) {
      updateRow(current.id, { box });
    } else {
      const id = crypto.randomUUID();
      setRows((previous) => [...previous, { id, box, part: null, discard: false }]);
      setSaved(false);
      setSelected(id);
    }
    setMode(null);
  }

  return (
    <section className="review-layout">
      <div className="review-main">
        <div className="panel">
          <div className="panel-heading">
            <div className="panel-title"><Crosshair size={19} /><h2>{locked ? 'Lote confirmado' : 'Revisión del lote'}</h2></div>
            <span className={'status-chip' + (batch.capture.calibrated ? ' good' : '')}><i /> {batch.capture.calibrated ? 'Tapete calibrado' : 'Sin calibración'}</span>
          </div>
          <div className="review-photo-wrap">
            <div className={'review-photo' + (mode ? ' draw' : '')} onPointerDown={startBox} onPointerMove={moveBox} onPointerUp={finishBox} onPointerCancel={() => {
              anchor.current = null;
              setOutline(null);
            }}>
              <img src={batch.photo_url} alt="Foto capturada del tapete" draggable={false} width={batch.capture.width} height={batch.capture.height} />
              {rows.map((row, index) => (
                <button key={row.id} type="button" disabled={mode !== null} className={
                  'review-box ' + (row.discard ? 'discarded' : hasIdentity(row) ? 'resolved' : 'unresolved') +
                  (selected === row.id ? ' selected' : '')
                } style={boxStyle(row.box)} onClick={() => chooseRow(row.id)} aria-label={'Recorte ' + (index + 1)}>
                  <span>{String(index + 1).padStart(2, '0')}</span>
                </button>
              ))}
              {outline && <div className="review-box outline" style={boxStyle(outline)} />}
            </div>
          </div>
          <div className="camera-bar">
            <button className="button secondary" onClick={onBack}><ArrowLeft size={16} /> Volver al escaneo</button>
            {!locked && <>
              <button className={'button ' + (mode === 'add' ? 'primary' : 'secondary')} disabled={busy || rows.length >= 250} onClick={() => setMode(mode === 'add' ? null : 'add')}><Plus size={16} /> Dibujar recorte</button>
              <button className={'button ' + (mode === 'adjust' ? 'primary' : 'secondary')} disabled={busy || !current || currentCounted} onClick={() => setMode(mode === 'adjust' ? null : 'adjust')}><PencilLine size={16} /> Ajustar</button>
            </>}
          </div>
          {mode && <p className="inline-notice" role="status">Arrastrá sobre la foto para {mode === 'adjust' ? 'reemplazar el recorte' : 'marcar una pieza'}.</p>}
        </div>
        {batch.capture.warning && <p className="warning-strip"><CircleAlert size={17} />{batch.capture.warning}</p>}
        <div className="panel review-list">
          <div className="panel-heading">
            <div className="panel-title"><h2>Piezas del lote</h2></div>
            <span className="subtle">{ready} listas · {pending} pendientes</span>
          </div>
          {rows.length === 0 && <p className="empty-list">Dibujá un recorte sobre la foto para identificar una pieza.</p>}
          <div className="review-rows">
            {rows.map((row, index) => (
              <button key={row.id} className={'review-row' + (selected === row.id ? ' active' : '')} onClick={() => chooseRow(row.id)}>
                <span className={'row-index ' + (row.discard ? 'muted' : hasIdentity(row) ? 'green' : 'amber')}>{String(index + 1).padStart(2, '0')}</span>
                <span><strong>{row.part?.name ?? 'Pieza sin identificar'}</strong><small>{counted.has(row.id) ? 'En inventario · ' + row.part?.color_name : row.discard ? 'Descartada' : row.part?.color_name ?? (detections.get(row.id)?.collision ? 'Posible colisión' : 'Pendiente')}</small></span>
                {hasIdentity(row) && !row.discard && <Check size={16} />}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="review-aside">
        <div className="panel editor">
          {current ? <PartEditor key={current.id} row={current} detection={currentDetection}
            index={rows.indexOf(current)} kitId={kitId} locked={locked || busy || currentCounted}
            onChange={(part) => updateRow(current.id, { part })}
            onDiscard={() => updateRow(current.id, { discard: !current.discard })} /> : (
            <div className="card-empty"><Crosshair size={21} /><h2>Identificar una pieza</h2><p>Seleccioná un recorte de la foto para editar su código y color.</p></div>
          )}
        </div>
        {!locked && <div className="panel commit-panel">
          <h2>Confirmar lote</h2>
          <p>{ready} listas para sumar · {pending} pendientes{counted.size ? ' · ' + counted.size + ' en inventario' : ''}.</p>
          {pending > 0 && <p>Las pendientes quedan guardadas para revisar después.</p>}
          {notice && <p className="success-strip" role="status">{notice}</p>}
          {issue && <p className="error-strip" role="alert">{errorText(issue)}</p>}
          <button className="button primary" disabled={busy || (!ready && (pending > 0 || !rows.length))} onClick={() => confirm.mutate()}>
            <Check size={17} /> {confirm.isPending ? 'Confirmando…'
              : pending ? ready ? 'Sumar ' + ready + (ready === 1 ? ' pieza lista' : ' piezas listas') : 'Sumar piezas listas'
              : ready ? 'Confirmar lote' : 'Cerrar lote'}
          </button>
          <button className="button secondary" disabled={busy || saved} onClick={() => save.mutate()}><Save size={16} /> {saved ? 'Borrador guardado' : save.isPending ? 'Guardando…' : 'Guardar borrador'}</button>
        </div>}
      </div>
    </section>
  );
}

function PartEditor({ row, detection, index, kitId, locked, onChange, onDiscard }: {
  row: ReviewRow; detection?: Detection; index: number; kitId: string; locked: boolean;
  onChange: (part: Part) => void; onDiscard: () => void;
}) {
  const [input, setInput] = useState('');
  const [query, setQuery] = useState('');
  const [number, setNumber] = useState(row.part?.number ?? '');
  const [name, setName] = useState(row.part?.name ?? '');
  const [color, setColor] = useState(String(row.part?.color_id ?? -1));
  const [colorId, setColorId] = useState(row.part && row.part.color_id >= 0 ? String(row.part.color_id) : '');
  const [colorName, setColorName] = useState(row.part?.color_name ?? '');
  const colors = useQuery({ queryKey: ['colors'], queryFn: () => api<Color[]>('/api/colors') });
  const matches = useQuery({
    queryKey: ['catalog', kitId, query], enabled: query.length >= 2,
    queryFn: ({ signal }) => api<{ parts: Part[]; warning?: string }>(
      '/api/kits/' + kitId + '/parts?q=' + encodeURIComponent(query), { signal },
    ),
  });

  function choose(part: Part) {
    setNumber(part.number);
    setName(part.name);
    setColor(String(part.color_id));
    onChange(part);
  }

  function manual(event: FormEvent) {
    event.preventDefault();
    const previous = row.part?.number === number.trim() ? row.part : null;
    const part = previous ? { ...previous, name: name.trim() } : newPart(number.trim(), name.trim());
    const paletteColor = colors.data?.find((entry) => String(entry.id) === color);
    if (color === 'other' || paletteColor) {
      const nextId = color === 'other' ? Number(colorId) : paletteColor!.id;
      if (previous && previous.color_id >= 0 && previous.color_id !== nextId) {
        part.thumbnail = null;
        part.image_url = null;
      }
      part.color_id = nextId;
      part.color_name = color === 'other' ? colorName.trim() : paletteColor!.name;
      part.rgb = paletteColor?.rgb ?? null;
      part.bl_color = paletteColor?.bl_id ?? null;
    } else if (color === '-1') {
      part.color_id = -1;
      part.color_name = 'Por elegir';
      part.rgb = null;
      part.bl_color = null;
    } else if (row.part && String(row.part.color_id) === color) {
      part.color_id = row.part.color_id;
      part.color_name = row.part.color_name;
      part.rgb = row.part.rgb;
    }
    choose(part);
  }

  return <>
    <div className="panel-heading"><div className="panel-title"><h2>Recorte {String(index + 1).padStart(2, '0')}</h2></div>
      {detection?.length_mm != null && <span className="status-chip">{detection.length_mm.toFixed(1)} mm</span>}
    </div>
    <div className="editor-body">
      {row.discard && <p className="warning-strip">Este recorte quedó descartado.</p>}
      {detection?.collision && !row.discard && <p className="warning-strip"><CircleAlert size={16} /> Posible colisión. Ajustá o separá los recortes.</p>}
      {row.part && <div className="selection">
        <span className="swatch" style={{ background: row.part.rgb ? '#' + row.part.rgb : undefined }} />
        <span><strong>{row.part.name}</strong><small>{row.part.number} · {row.part.color_name}</small></span>
      </div>}
      {!locked && !row.discard && <>
        {!!detection?.candidates.length && <div className="candidate-list">
          <h3>Candidatos</h3>
          {detection.candidates.map(({ part, score }) =>
            <button key={part.number + ':' + part.color_id} className="candidate" onClick={() => choose(part)}>
              {part.thumbnail ? <img src={thumb(part.thumbnail)} alt="" onError={(event) => { event.currentTarget.style.visibility = 'hidden'; }} /> : <span className="candidate-placeholder" />}
              <span><strong>{part.name}</strong><small>{part.number} · {part.color_name}</small></span>
              <b>{Math.round(score * 100)} %</b>
            </button>
          )}
        </div>}
        <form className="search-form" onSubmit={(event) => { event.preventDefault(); setQuery(input.trim()); }}>
          <label htmlFor="part-search">Buscar en el catálogo</label>
          <div><input id="part-search" value={input} onChange={(event) => setInput(event.target.value)} placeholder="Código o nombre de pieza" minLength={2} maxLength={80} required />
            <button className="button icon" aria-label="Buscar pieza"><Search size={17} /></button></div>
        </form>
        {query && <div className="search-results" aria-live="polite">
          {matches.isFetching ? <p>Buscando…</p> : matches.error ? <p>{errorText(matches.error)}</p> :
            matches.data?.parts.length ? matches.data.parts.map((part) =>
              <button key={part.number + ':' + part.color_id} onClick={() => { choose(part); setQuery(''); }}>
                <strong>{part.number}</strong> {part.name} {part.color_id >= 0 && '· ' + part.color_name}
              </button>
            ) : <p>{matches.data?.warning ?? 'Sin coincidencias. Podés ingresar la pieza manualmente.'}</p>}
        </div>}
        {row.part && row.part.color_id < 0 && <label>Color de la pieza elegida
          <select value="" onChange={(event) => {
            const selectedColor = colors.data?.find((entry) => String(entry.id) === event.target.value);
            if (row.part && selectedColor) {
              choose({
                ...row.part, color_id: selectedColor.id, color_name: selectedColor.name,
                rgb: selectedColor.rgb, bl_color: selectedColor.bl_id,
              });
            }
          }}>
            <option value="" disabled>Elegí un color</option>
            {colors.data?.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </select>
        </label>}
        <details className="manual-details">
          <summary>Identificar manualmente</summary>
          <form className="manual-form" onSubmit={manual}>
          <div className="field-pair">
            <label>Código<input aria-label="Código de pieza" value={number} maxLength={64} required pattern="[a-zA-Z0-9_.:\-]+" onChange={(event) => setNumber(event.target.value)} /></label>
            <label>Nombre<input aria-label="Nombre de pieza" value={name} maxLength={180} required onChange={(event) => setName(event.target.value)} /></label>
          </div>
          <label>Color
            <select aria-label="Color de pieza" value={color} onChange={(event) => setColor(event.target.value)}>
              <option value={-1}>{number && name ? 'Elegí un color' : 'Ingresá el código y nombre primero'}</option>
              {row.part && row.part.color_id >= 0 && !colors.data?.some((color) => color.id === row.part?.color_id) &&
                <option value={row.part.color_id}>{row.part.color_name}</option>}
              {colors.data?.map((color) => <option key={color.id} value={color.id}>{color.name} · {color.id}</option>)}
              <option value="other">Otro color…</option>
            </select>
          </label>
          {color === 'other' && <div className="field-pair">
            <label>ID Rebrickable<input type="number" min={0} max={100000} value={colorId} onChange={(event) => setColorId(event.target.value)} required /></label>
            <label>Nombre del color<input value={colorName} onChange={(event) => setColorName(event.target.value)} required maxLength={180} /></label>
          </div>}
          <button className="button secondary" type="submit"><Check size={16} /> Aplicar identificación</button>
          </form>
        </details>
      </>}
      {!locked && <button className="text-button" onClick={onDiscard}><Trash2 size={15} /> {row.discard ? 'Restaurar recorte' : 'Descartar recorte'}</button>}
    </div>
  </>;
}
