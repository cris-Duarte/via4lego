import { Camera, CircleHelp, VideoOff } from 'lucide-react';
import { useState } from 'react';
import type { CountSurface, LiveCountFrame, LiveMatch } from './api';
import { boxStyle } from './Camera';
import { useCameraStream } from './useCameraStream';

const labels: Partial<Record<LiveMatch, string>> = {
  piece: 'Pieza distinta',
  color: 'Color distinto',
  both: 'Pieza y color distintos',
  uncertain: 'Revisá o separá',
};

export function LiveCountPanel() {
  const [surface, setSurface] = useState<CountSurface>('wood');
  const {
    camera, running, connecting, aspect, updateAspect, preview, devices, device,
    notice, previewError, start, stop, sendControl, backgroundReply,
  } = useCameraStream<LiveCountFrame>('/ws/live-count?surface=' + surface);
  const frame = preview?.surface === surface ? preview : null;
  const onWood = surface === 'wood';
  const status = previewError ? 'Reconectando al analizador'
    : !running ? 'Cámara inactiva'
    : !frame ? 'Esperando imagen'
    : 'En vivo';
  const distinct = frame?.detections.filter(({ status }) =>
    status === 'piece' || status === 'color' || status === 'both').length ?? 0;
  const uncertain = frame?.detections.filter(({ status }) => status === 'uncertain').length ?? 0;
  const registering = frame?.background === 'registering';

  return <section className="live-count-layout" aria-label="Cámara y contador">
    <div className="panel count-video">
      <div className="panel-heading">
        <div className="panel-title"><Camera size={19} /><h2>Cámara</h2></div>
        <span className={'status-chip' + (running && frame && !previewError ? ' good' : '')}>
          <i />{status}
        </span>
      </div>
      <div className="camera-stage">
        {running ? (
          <div className="camera-media" style={{ aspectRatio: aspect, maxWidth: `calc(68dvh * ${aspect})` }}>
            <video ref={camera} muted playsInline onLoadedMetadata={(event) => updateAspect(event.currentTarget)} />
            <div className="camera-overlay">
              {frame?.detections.map(({ box, status }, index) => {
                const selected = index === frame.representative;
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
          </div>
        ) : (
          <div className="camera-empty">
            <div className="scope" aria-hidden="true"><i /><i /><i /><i /><Camera size={30} strokeWidth={1.55} /></div>
            <strong>Enfocá la superficie desde arriba</strong>
          </div>
        )}
      </div>
      <div className="camera-bar count-camera-controls">
        {running ? (
          <>
            <button className="button secondary" onClick={stop}><VideoOff size={17} /> Apagar cámara</button>
            {devices.length > 1 && <select aria-label="Elegir cámara" value={device} onChange={(event) => void start(event.target.value)}>
              {devices.map((media, index) => (
                <option key={media.deviceId} value={media.deviceId}>{media.label || 'Cámara ' + (index + 1)}</option>
              ))}
            </select>}
          </>
        ) : (
          <button className="button primary" disabled={connecting} onClick={() => void start()}>
            <Camera size={17} /> {connecting ? 'Conectando…' : 'Activar cámara'}
          </button>
        )}
        <label>Superficie
          <select value={surface} onChange={(event) => setSurface(event.target.value as CountSurface)}>
            <option value="wood">Mesa de madera</option>
            <option value="mint">Tapete menta</option>
          </select>
        </label>
      </div>
      {notice && <p className="inline-notice" role="status">{notice}</p>}
    </div>
    <div className="panel live-counter">
      <h2 id="live-count-heading">Piezas del grupo más numeroso</h2>
      <output aria-labelledby="live-count-heading" className="live-counter-number" aria-live="polite">
        {frame?.count ?? '—'}
      </output>
      {frame?.thumbnail && (
        <figure className="count-sample">
          <img src={frame.thumbnail} alt="Pieza del grupo contado" />
          <figcaption>Pieza del grupo contado</figcaption>
        </figure>
      )}
      {running && (
        <>
          {frame?.status === 'tie' && <p className="count-warning" role="status">Empate entre grupos</p>}
          {frame?.warning && <p className="count-warning" role="status">{frame.warning}</p>}
          {backgroundReply?.error && <p className="count-warning" role="status">{backgroundReply.error}</p>}
          {distinct > 0 && <p className="count-differences">{distinct} {distinct === 1 ? 'distinta' : 'distintas'}</p>}
          {uncertain > 0 && <p className="count-warning">{uncertain} para revisar</p>}
          {onWood && (
            <>
              {registering ? <p role="status">Registrando la mesa…</p>
                : <p>{frame?.background === 'ready' ? 'Mesa registrada' : 'Despejá la mesa y dejá visibles los cuatro ArUco.'}</p>}
              <button className="button secondary" disabled={!frame?.calibrated || registering}
                onClick={() => sendControl({ type: 'register_background' })}>
                {frame?.background === 'ready' ? 'Volver a registrar' : 'Registrar mesa vacía'}
              </button>
            </>
          )}
        </>
      )}
      <p className="count-hint"><CircleHelp size={15} aria-hidden="true" /> Separá las piezas y mostrá la misma cara.</p>
    </div>
  </section>;
}
