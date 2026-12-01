import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Archive, ArrowDownToLine, Blocks, Box as BoxIcon, Camera, CheckCircle2, ChevronRight, Hash,
  ClipboardList, Crosshair, FileDown, History, Layers3, Plus, ScanLine, Search, X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api, errorText, json, thumb } from './api';
import type { Batch, Count, Inventory, Kit } from './api';
import { CameraPanel } from './Camera';
import { PhotoCountPanel } from './LiveCount';
import { ReviewPanel } from './Review';
import { useWorkspace } from './workspace';

const formatNumber = new Intl.NumberFormat('es-PY', { maximumFractionDigits: 1 });
const formatDate = new Intl.DateTimeFormat('es-PY', { dateStyle: 'short', timeStyle: 'short' });

export function App() {
  const client = useQueryClient();
  const { kitId, view, batchId, openKit, show, openBatch } = useWorkspace();
  const [newKit, setNewKit] = useState(false);
  const [success, setSuccess] = useState('');
  const [showHistory, setShowHistory] = useState(false);
  const health = useQuery({
    queryKey: ['health'], queryFn: () => api<{ ready: boolean; brickognize: boolean }>('/api/health'),
    refetchInterval: 15_000,
  });
  const kits = useQuery({ queryKey: ['kits'], queryFn: () => api<Kit[]>('/api/kits') });
  const current = kitId && kits.data?.some((kit) => kit.id === kitId) ? kitId : null;
  const inventory = useQuery({
    queryKey: ['kit', current], enabled: !!current,
    queryFn: () => api<Inventory>('/api/kits/' + current),
  });
  const batch = useQuery({
    queryKey: ['batch', batchId], enabled: !!batchId,
    queryFn: () => api<Batch>('/api/batches/' + batchId),
  });
  const capture = useMutation({
    mutationFn: async ({ photo, kit }: { photo: Blob; kit: string }) => {
      const form = new FormData();
      form.append('photo', photo, photo instanceof File ? photo.name : 'captura.jpg');
      return api<Batch>('/api/kits/' + kit + '/batches', { method: 'POST', body: form });
    },
    onSuccess: (created) => {
      client.setQueryData(['batch', created.id], created);
      void client.invalidateQueries({ queryKey: ['kit', created.kit_id] });
      if (useWorkspace.getState().kitId === created.kit_id) openBatch(created.id);
    },
  });
  const kit = inventory.data ?? kits.data?.find((item) => item.id === current);
  const error = kits.error || inventory.error || batch.error || capture.error;
  const history = inventory.data?.batches ?? [];
  const counting = view === 'live-count';

  return <>
    <header className="topbar">
      <div className="brand"><span className="brand-mark"><Blocks size={23} strokeWidth={2} /></span><span>via4lego<small>INVENTARIO VISUAL</small></span></div>
      <span className={'connection' + (health.data?.ready && !health.isError ? ' online' : '')}><i /> {health.data?.ready && !health.isError ? 'Servicio local activo' : health.isPending ? 'Conectando' : 'Servicio local no disponible'}</span>
    </header>
    <div className={'workspace' + (counting ? ' counting-workspace' : '')}>
      {!counting && <aside className="sidebar" aria-label="Cajas de inventario">
        <div className="side-inner">
          <div className="side-heading"><h2>Tus cajas</h2><span>{kits.data?.length ?? 0}</span></div>
          <button className="button new-kit" onClick={() => setNewKit(true)}><Plus size={17} /> Nueva caja</button>
          <div className="kit-list">
            {kits.isPending && <p>Cargando cajas…</p>}
            {kits.data?.length === 0 && <p>Todavía no hay cajas.</p>}
            {kits.data?.map((item) =>
              <button key={item.id} className={'kit-button' + (current === item.id ? ' current' : '')}
                aria-current={current === item.id ? 'true' : undefined} onClick={() => {
                  capture.reset();
                  openKit(item.id);
                  setSuccess('');
                  setShowHistory(false);
                }}>
                <span className="kit-icon"><BoxIcon size={17} /></span>
                <span><strong>{item.name}</strong><small>{item.set_code ?? 'Caja libre'}</small></span>
                {current === item.id && <ChevronRight size={15} />}
              </button>)}
          </div>
        </div>
        <a className="sidebar-link" href="/api/markers.pdf"><FileDown size={17} /> Marcadores ArUco <ArrowDownToLine size={14} /></a>
      </aside>}
      <main>
        {counting ? <div className="main-header"><h1>Conteo por foto</h1></div> : <div className="main-header">
          <div className="breadcrumb"><Archive size={15} /> Cajas <ChevronRight size={13} /> {kit?.name ?? 'Inventario visual'}</div>
          <h1>{kit?.name ?? 'Inventario visual'}</h1>
          <p>{kit ? kit.set_code ? 'Set ' + kit.set_code + ' · ' + (kit.set_name ?? 'Inventario oficial') : 'Caja libre · Inventario por pieza y color' : 'Escaneá y verificá las piezas de tus kits de robótica LEGO.'}</p>
        </div>}
        <nav className="tabs" aria-label="Secciones de via4lego">
          <button aria-current={view === 'scan' ? 'page' : undefined} onClick={() => { show('scan'); setSuccess(''); }}><ScanLine size={17} /> Escaneo</button>
          <button disabled={!current} aria-current={view === 'inventory' ? 'page' : undefined} onClick={() => show('inventory')}><ClipboardList size={17} /> Inventario</button>
          <button aria-current={counting ? 'page' : undefined} onClick={() => show('live-count')}><Hash size={17} /> Conteo por foto</button>
        </nav>
        {!counting && error && <p className="error-strip global-alert" role="alert">{errorText(error)}</p>}
        {!counting && success && <p className="success-strip global-alert" role="status"><CheckCircle2 size={18} /> {success}</p>}
        {counting ? <PhotoCountPanel /> : view === 'inventory' && current ? (
          inventory.data ? <InventoryPanel key={current} inventory={inventory.data} onScan={() => { show('scan'); openBatch(null); setSuccess(''); }} />
            : <div className="panel card-empty"><p>Cargando inventario…</p></div>
        ) : batchId && batch.data && current === batch.data.kit_id ? (
          <ReviewPanel key={batch.data.id} kitId={current} batch={batch.data} onBack={() => openBatch(null)}
            onConfirmed={(amount) => {
              openBatch(null);
              show('inventory');
              setSuccess(amount ? amount + (amount === 1 ? ' pieza sumada al inventario.' : ' piezas sumadas al inventario.') : 'Lote cerrado.');
            }} />
        ) : batchId && batch.isLoading ? (
          <div className="panel card-empty"><p>Cargando lote…</p></div>
        ) : (
          <div className="scan-layout">
            <div className="scan-main">
              <CameraPanel key={current ?? 'empty'} enabled={!!current} busy={capture.isPending}
                brickognize={health.data?.brickognize ?? false} onPhoto={(photo) => {
                  if (current && !capture.isPending) capture.mutate({ photo, kit: current });
                }} />
            </div>
            <div className="scan-aside">
              <div className="panel guide">
                <div className="panel-heading"><div className="panel-title"><Crosshair size={18} /><h2>Preparar el tapete</h2></div></div>
                <ul>
                  <li><span><Layers3 size={17} /></span><div><strong>Separá las piezas</strong><p>Dejá espacio entre ellas sobre un fondo menta mate.</p></div></li>
                  <li><span><Crosshair size={17} /></span><div><strong>Mostrá los cuatro marcadores</strong><p>Colocalos en las esquinas para medir las piezas.</p></div></li>
                  <li><span><Camera size={17} /></span><div><strong>Enfocá desde arriba</strong><p>Elegí el iPhone como cámara en el Mac.</p></div></li>
                </ul>
                <a href="/api/markers.pdf" className="guide-link">Descargar marcadores <ArrowDownToLine size={15} /></a>
              </div>
              <div className="panel recent">
                <div className="panel-heading"><div className="panel-title"><History size={19} /><h2>Lotes recientes</h2></div></div>
                {history.length ? history.slice(0, showHistory ? undefined : 8).map((item) =>
                  <button className="recent-row" key={item.id} onClick={() => openBatch(item.id)}>
                    <span><strong>{formatDate.format(new Date(item.created_at))}</strong><small>{item.confirmed_at ? item.accepted + ' piezas confirmadas' : item.accepted ? item.accepted + ' en inventario · Pendiente' : 'Borrador para revisar'}</small></span>
                    <ChevronRight size={15} />
                  </button>) : <p className="empty-list">Los lotes que captures en esta caja aparecerán acá.</p>}
                {history.length > 8 && <button className="guide-link history-toggle" onClick={() => setShowHistory(!showHistory)} aria-expanded={showHistory}>
                  {showHistory ? 'Ver recientes' : 'Ver todos los lotes'}
                </button>}
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
    {newKit && <CreateKit onClose={() => setNewKit(false)} onCreate={(created) => {
      client.setQueryData<Kit[]>(['kits'], (existing) => [created, ...(existing ?? [])]);
      void client.invalidateQueries({ queryKey: ['kits'] });
      capture.reset();
      setSuccess('');
      openKit(created.id);
      setNewKit(false);
    }} />}
  </>;
}

function CreateKit({ onClose, onCreate }: { onClose: () => void; onCreate: (kit: Kit) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<'free' | 'guided'>('free');
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const create = useMutation({
    mutationFn: () => api<Kit>('/api/kits', json('POST', { name, set_code: mode === 'guided' ? code : null })),
    onSuccess: onCreate,
  });
  useEffect(() => { dialog.current?.showModal(); }, []);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!create.isPending) create.mutate();
  }

  return <dialog ref={dialog} className="create-dialog" onCancel={(event) => {
    event.preventDefault();
    if (!create.isPending) onClose();
  }}>
    <form onSubmit={submit}>
      <div className="dialog-header"><div><span className="dialog-icon"><BoxIcon size={22} /></span><h2>Nueva caja</h2></div>
        <button className="button icon" type="button" onClick={onClose} disabled={create.isPending} aria-label="Cerrar"><X size={19} /></button>
      </div>
      <label>Nombre de la caja<input autoFocus required maxLength={180} value={name} onChange={(event) => setName(event.target.value)} placeholder="Ej. Robótica · Aula 1" /></label>
      <fieldset>
        <legend>Modo de inventario</legend>
        <label className={mode === 'free' ? 'checked' : ''}><input type="radio" name="mode" checked={mode === 'free'} onChange={() => setMode('free')} /><span><strong>Caja libre</strong><small>Para repuestos o piezas mezcladas.</small></span></label>
        <label className={mode === 'guided' ? 'checked' : ''}><input type="radio" name="mode" checked={mode === 'guided'} onChange={() => setMode('guided')} /><span><strong>Set oficial</strong><small>Compará el conteo con la lista del set.</small></span></label>
      </fieldset>
      {mode === 'guided' && <label>Código del set<input placeholder="Ej. 45678-1" required pattern="[0-9]{3,10}-[0-9]{1,3}" maxLength={14} value={code} onChange={(event) => setCode(event.target.value)} /></label>}
      {create.error && <p className="error-strip" role="alert">{errorText(create.error)}</p>}
      <div className="dialog-actions"><button className="button secondary" type="button" onClick={onClose} disabled={create.isPending}>Cancelar</button>
        <button className="button primary" disabled={create.isPending}><Plus size={17} /> {create.isPending ? 'Creando…' : 'Crear caja'}</button>
      </div>
    </form>
  </dialog>;
}

function CountName({ row }: { row: Count }) {
  const [failed, setFailed] = useState(false);
  return <div className="count-name">
    <span className="count-thumb">{row.part.thumbnail && !failed ? (
      <img src={thumb(row.part.thumbnail)} alt="" loading="lazy" onError={() => setFailed(true)} />
    ) : <BoxIcon size={18} />}</span>
    <span><strong>{row.part.name}</strong><small>{row.part.number} · {row.part.family}</small></span>
  </div>;
}

function EvidenceLinks({ crops }: { crops: string[] }) {
  if (!crops.length) return '—';
  if (crops.length === 1) {
    return <a href={'/api/' + crops[0]} target="_blank" rel="noreferrer">1 foto</a>;
  }
  return <details className="evidence-links">
    <summary>{crops.length} fotos</summary>
    <div>{crops.map((path, index) => <a key={path} href={'/api/' + path} target="_blank" rel="noreferrer">
      <img src={'/api/' + path} alt={'Recorte ' + (index + 1)} loading="lazy" />
    </a>)}</div>
  </details>;
}

function InventoryPanel({ inventory, onScan }: { inventory: Inventory; onScan: () => void }) {
  const [query, setQuery] = useState('');
  const [missing, setMissing] = useState(false);
  const [xmlDetails, setXmlDetails] = useState(false);
  const report = '/api/kits/' + inventory.id + '/reports/';
  const rows = inventory.rows.filter((row) => (!missing || row.missing > 0) &&
    [row.part.number, row.part.name, row.part.color_name, row.part.family].some((value) => value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())));
  const guided = inventory.completeness !== null;
  return <section className="inventory-view">
    <div className="metrics">
      <div className="panel metric"><span><BoxIcon size={17} /> Piezas confirmadas</span><strong>{formatNumber.format(inventory.total)}</strong></div>
      <div className="panel metric"><span><Layers3 size={17} /> Referencias {guided ? 'en inventario' : 'confirmadas'}</span><strong>{formatNumber.format(inventory.rows.length)}</strong></div>
      {guided && <div className="panel metric"><span><ClipboardList size={17} /> Completitud</span><strong>{formatNumber.format(inventory.completeness ?? 0)} %</strong><small>{inventory.missing} piezas faltantes de {inventory.expected}</small></div>}
    </div>
    <div className="panel inventory-table">
      <div className="panel-heading">
        <div className="panel-title"><ClipboardList size={19} /><h2>Piezas y evidencias</h2></div>
        <div className="export-actions">
          {guided && <><a className="button secondary" href={report + 'csv'}>CSV</a><a className="button secondary" href={report + 'xml'}>XML</a></>}
          <a className="button primary" href={report + 'pdf'}><FileDown size={16} /> Catálogo PDF</a>
        </div>
      </div>
      {inventory.xml_unmapped.length > 0 && <div className="xml-warning">
        <button className="text-button" onClick={() => setXmlDetails(!xmlDetails)} aria-expanded={xmlDetails}>
          {inventory.xml_unmapped.length} referencias sin equivalencia BrickLink. Ver detalle
        </button>
        {xmlDetails && <ul>{inventory.xml_unmapped.map((row) => <li key={row.number + ' ' + row.color_name}>{row.number} · {row.color_name}</li>)}</ul>}
      </div>}
      <div className="table-toolbar">
        <div className="filter-input"><Search size={17} /><input aria-label="Filtrar piezas" placeholder="Buscar por código, pieza o color" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
        {guided && <label className="checkbox"><input type="checkbox" checked={missing} onChange={(event) => setMissing(event.target.checked)} /> Solo faltantes</label>}
      </div>
      {rows.length === 0 ? <div className="card-empty inventory-empty">
        <BoxIcon size={26} /><h3>{inventory.rows.length ? 'No hay piezas que coincidan' : 'Todavía no hay piezas confirmadas'}</h3>
        {!inventory.rows.length && <button className="button secondary" onClick={onScan}><ScanLine size={17} /> Escanear un lote</button>}
      </div> : <div className="table-scroll"><table>
        <thead><tr><th>Pieza</th><th>Color</th><th>Contadas</th>{guided && <><th>Esperadas</th><th>Faltantes</th></>}<th>Evidencia</th></tr></thead>
        <tbody>{rows.map((row) => <tr key={row.part.number + ':' + row.part.color_id}>
          <td><CountName row={row} /></td>
          <td><span className="color-cell"><i style={{ background: row.part.rgb ? '#' + row.part.rgb : undefined }} /> {row.part.color_name}</span></td>
          <td>{row.counted}</td>{guided && <><td>{row.expected ?? '—'}</td><td><span className={row.missing ? 'missing' : ''}>{row.missing}</span></td></>}
          <td><EvidenceLinks crops={row.crops} /></td>
        </tr>)}</tbody>
      </table></div>}
    </div>
  </section>;
}
