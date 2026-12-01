import { Camera, CircleHelp, VideoOff } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { api, errorText } from './api';
import type { CountMatch, CountSurface, PhotoCountResult } from './api';
import { boxStyle } from './Camera';
import { frameBlob, useCamera } from './useCamera';

const labels: Partial<Record<CountMatch, string>> = {
  piece: 'Pieza distinta',
  color: 'Color distinto',
  both: 'Pieza y color distintos',
  uncertain: 'Revisá o separá',
};

export function PhotoCountPanel() {
  const [surface, setSurface] = useState<CountSurface>('wood');
  const [background, setBackground] = useState<Blob | null>(null);
  const [still, setStill] = useState<{ url: string; aspect: number } | null>(null);
  const [result, setResult] = useState<PhotoCountResult | null>(null);
  const [pending, setPending] = useState<'register' | 'count' | null>(null);
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  const {
    camera, running, ready, connecting, aspect, updateAspect, markReady,
    devices, device, notice, start, stop,
  } = useCamera({ frameRate: 30 });

  const stillUrl = still?.url;
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => () => {
    if (stillUrl) URL.revokeObjectURL(stillUrl);
  }, [stillUrl]);

  const onWood = surface === 'wood';
  const busy = pending !== null;
  const distinct = result?.detections.filter(({ status }) =>
    status === 'piece' || status === 'color' || status === 'both').length ?? 0;
  const uncertain = result?.detections.filter(({ status }) => status === 'uncertain').length ?? 0;
  const stageAspect = still?.aspect ?? aspect;

  function clearPhoto() {
    setStill(null);
    setResult(null);
    setError('');
  }

  function resetCamera() {
    clearPhoto();
    setBackground(null);
  }

  async function takePhoto(action: 'register' | 'count') {
    const video = camera.current;
    if (!video?.videoWidth || request.current || (action === 'count' && onWood && !background)) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(action);
    setError('');
    try {
      const canvas = document.createElement('canvas');
      const photo = await frameBlob(video, canvas, 2048, 0.94);
      if (controller.signal.aborted) return;
      if (!photo) throw new Error('No se pudo tomar la foto. Volvé a intentar.');
      const form = new FormData();
      form.append('photo', photo, 'captura.jpg');
      const options = { method: 'POST', body: form, signal: controller.signal };
      if (action === 'register') {
        await api('/api/photo-count/background', options);
        if (!controller.signal.aborted) setBackground(photo);
      } else {
        if (onWood && background) form.append('background', background, 'mesa-vacia.jpg');
        setStill({ url: URL.createObjectURL(photo), aspect: canvas.width / canvas.height });
        const counted = await api<PhotoCountResult>('/api/photo-count?surface=' + surface, options);
        if (!controller.signal.aborted) setResult(counted);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorText(failure));
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setPending(null);
      }
    }
  }

  return <section className="live-count-layout" aria-label="Cámara y contador">
    <div className="panel count-video">
      <div className="panel-heading">
        <div className="panel-title"><Camera size={19} /><h2>{still ? 'Foto capturada' : 'Cámara'}</h2></div>
        {!still && <span className={'status-chip' + (ready ? ' good' : '')}>
          <i />{running ? 'Vista previa' : 'Cámara inactiva'}
        </span>}
      </div>
      <div className="camera-stage">
        {(running || still) ? (
          <div className="camera-media" style={{ aspectRatio: stageAspect, maxWidth: `calc(68dvh * ${stageAspect})` }}>
            {running && <video ref={camera} muted playsInline
              onLoadedData={(event) => markReady(event.currentTarget)}
              onResize={(event) => updateAspect(event.currentTarget)} />}
            {still && <>
              <img className="count-photo" src={still.url} alt="Foto de la mesa para el conteo" />
              <div className="camera-overlay">
                {result?.detections.map(({ box, status }, index) => {
                  const selected = index === result.representative;
                  const label = selected ? 'Pieza del grupo contado' : labels[status];
                  const position = (box.x + box.w / 2 > 0.65 ? ' label-left' : '') +
                    (box.y < 0.06 ? ' label-below' : '');
                  return label && (
                    <div key={index} className={`count-mark ${selected ? 'representative' : status}${position}`}
                      style={boxStyle(box)}>
                      <span>{label}</span>
                    </div>
                  );
                })}
              </div>
            </>}
          </div>
        ) : (
          <div className="camera-empty">
            <div className="scope" aria-hidden="true"><i /><i /><i /><i /><Camera size={30} strokeWidth={1.55} /></div>
            <strong>Enfocá la superficie desde arriba</strong>
          </div>
        )}
        {busy && <div className="stage-busy" role="status"><span className="spinner" />
          {pending === 'count' ? 'Analizando la foto…' : 'Registrando la mesa…'}
        </div>}
      </div>
      <div className="camera-bar count-camera-controls">
        {running ? (
          <>
            {still ? <button className="button primary" disabled={busy} onClick={clearPhoto}>Volver a la cámara</button>
              : onWood && !background ? <button className="button primary" disabled={!ready || busy}
                onClick={() => void takePhoto('register')}><Camera size={17} /> Registrar mesa vacía</button>
                : <button className="button primary" disabled={!ready || busy} onClick={() => void takePhoto('count')}>
                  <Camera size={17} /> Tomar foto y contar
                </button>}
            <button className="button icon" disabled={busy} aria-label="Apagar cámara" title="Apagar cámara"
              onClick={() => { resetCamera(); stop(); }}><VideoOff size={17} /></button>
            {devices.length > 1 && <select aria-label="Elegir cámara" value={device} disabled={busy} onChange={(event) => {
              resetCamera();
              void start(event.target.value);
            }}>
              {devices.map((media, index) => (
                <option key={media.deviceId} value={media.deviceId}>{media.label || 'Cámara ' + (index + 1)}</option>
              ))}
            </select>}
          </>
        ) : (
          <button className="button primary" disabled={connecting || busy} onClick={() => { resetCamera(); void start(); }}>
            <Camera size={17} /> {connecting ? 'Conectando…' : 'Activar cámara'}
          </button>
        )}
        <label>Superficie
          <select value={surface} disabled={busy} onChange={(event) => {
            clearPhoto();
            setSurface(event.target.value as CountSurface);
          }}>
            <option value="wood">Mesa de madera</option>
            <option value="mint">Tapete menta</option>
          </select>
        </label>
        {onWood && running && !still && background &&
          <button className="button secondary" disabled={!ready || busy} onClick={() => void takePhoto('register')}>
            Volver a registrar la mesa
          </button>}
      </div>
      {notice && <p className="inline-notice" role="status">{notice}</p>}
      {error && <p className="inline-notice count-warning" role="alert">{error}</p>}
      {onWood && running && !still &&
        <p className="inline-notice" role="status">{background
          ? 'Mesa registrada. Colocá las piezas dentro de los marcadores.'
          : 'Despejá la mesa y dejá visibles los cuatro ArUco.'}</p>}
    </div>
    <div className="panel live-counter">
      <h2 id="live-count-heading">Piezas del grupo más numeroso</h2>
      <output aria-labelledby="live-count-heading" className="live-counter-number" aria-live="polite">
        {result?.count ?? '—'}
      </output>
      {result?.thumbnail && (
        <figure className="count-sample">
          <img src={result.thumbnail} alt="Pieza del grupo contado" />
          <figcaption>Pieza del grupo contado</figcaption>
        </figure>
      )}
      {result?.status === 'tie' && <p className="count-warning" role="status">Empate entre grupos</p>}
      {result?.warning && <p className="count-warning" role="status">{result.warning}</p>}
      {distinct > 0 && <p className="count-differences">{distinct} {distinct === 1 ? 'distinta' : 'distintas'}</p>}
      {uncertain > 0 && <p className="count-warning">{uncertain} para revisar</p>}
      <p className="count-hint"><CircleHelp size={15} aria-hidden="true" /> Separá las piezas y mostrá la misma cara.</p>
    </div>
  </section>;
}
