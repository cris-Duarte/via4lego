import { Camera, CircleHelp, Crosshair, VideoOff } from 'lucide-react';
import { useState } from 'react';
import type { LiveCountFrame, LiveMatch } from './api';
import { boxStyle } from './Camera';
import { useCameraStream } from './useCameraStream';

const labels: Partial<Record<LiveMatch, string>> = {
  piece: 'Pieza distinta',
  color: 'Color distinto',
  both: 'Pieza y color distintos',
  uncertain: 'Revisá o separá',
};

export function LiveCountPanel() {
  const {
    camera, running, connecting, aspect, updateAspect, preview, devices, device,
    notice, previewError, start, stop, sendControl, referenceReply,
  } = useCameraStream<LiveCountFrame>('/ws/live-count');
  const [changing, setChanging] = useState(false);
  const referenceActive = preview?.reference_active ?? false;
  const changingReference = changing || !!referenceReply?.error;
  const choosing = !referenceActive || changingReference || !!preview?.warning;
  const visibleCount = changingReference ? null : preview?.count ?? null;
  const distinct = preview?.detections.filter(({ status }) =>
    status === 'piece' || status === 'color' || status === 'both').length ?? 0;
  const uncertain = preview?.detections.filter(({ status }) => status === 'uncertain').length ?? 0;
  const status = previewError ? 'Reconectando al analizador'
    : !running ? 'Cámara inactiva'
    : !preview ? 'Esperando imagen'
    : 'En vivo';

  function select(index: number) {
    if (preview && sendControl({ type: 'select_reference', frame_id: preview.frame_id, index })) {
      setChanging(false);
    }
  }

  return <section className="live-count-layout" aria-label="Cámara y contador">
    <div className="panel count-video">
      <div className="panel-heading">
        <div className="panel-title"><Camera size={19} /><h2>Cámara</h2></div>
        <span className={'status-chip' + (running && preview && !previewError ? ' good' : '')}>
          <i />{status}
        </span>
      </div>
      <div className="camera-stage">
        {running ? (
          <div className="camera-media" style={{ aspectRatio: aspect, maxWidth: `calc(68dvh * ${aspect})` }}>
            <video ref={camera} muted playsInline onLoadedMetadata={(event) => updateAspect(event.currentTarget)} />
            <div className="camera-overlay">
              {preview?.detections.map(({ box, status }, index) => {
                if (choosing && status !== 'uncertain') {
                  return <button type="button" key={index} className="count-target" style={boxStyle(box)}
                    aria-label={`Elegir pieza ${index + 1} como referencia`} onClick={() => select(index)}>
                    <Crosshair size={14} aria-hidden="true" />
                  </button>;
                }
                const label = labels[status];
                const atRight = box.x + box.w / 2 > 0.65;
                const atTop = box.y < 0.06;
                return label && (!choosing || status === 'uncertain') ? (
                  <div key={index} className={`count-mark ${status}${atRight ? ' label-left' : ''}${atTop ? ' label-below' : ''}`} style={boxStyle(box)}>
                    <span>{label}</span>
                  </div>
                ) : null;
              })}
            </div>
          </div>
        ) : (
          <div className="camera-empty">
            <div className="scope" aria-hidden="true"><i /><i /><i /><i /><Camera size={30} strokeWidth={1.55} /></div>
            <strong>Enfocá el tapete desde arriba</strong>
          </div>
        )}
      </div>
      <div className="camera-bar">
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
      </div>
      {notice && <p className="inline-notice" role="status">{notice}</p>}
    </div>
    <div className="panel live-counter">
      <h2 id="live-count-heading">Piezas que coinciden</h2>
      <output aria-labelledby="live-count-heading" className="live-counter-number" aria-live="polite">
        {visibleCount ?? '—'}
      </output>
      {running && (
        <>
          {choosing && preview && <p>Elegí una pieza en el video como referencia.</p>}
          {referenceActive && !choosing && <p>Referencia activa</p>}
          {preview?.warning && <p className="count-warning">{preview.warning}</p>}
          {referenceReply?.error && <p className="count-warning" role="status">{referenceReply.error}</p>}
          {!choosing && distinct > 0 && <p className="count-differences">{distinct} {distinct === 1 ? 'distinta' : 'distintas'}</p>}
          {uncertain > 0 && <p className="count-warning">{uncertain} para revisar</p>}
          {referenceActive && !changingReference && (
            <button className="button secondary" onClick={() => setChanging(true)}>
              <Crosshair size={16} /> Cambiar referencia
            </button>
          )}
        </>
      )}
      <p className="count-hint"><CircleHelp size={15} aria-hidden="true" /> Separá las piezas y mostrá la misma cara.</p>
    </div>
  </section>;
}
