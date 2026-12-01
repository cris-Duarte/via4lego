import { Camera, CircleHelp, ScanLine, Upload, VideoOff } from 'lucide-react';
import { useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import type { Box, PreviewBox } from './api';
import { frameBlob } from './useCamera';
import { useCameraStream } from './useCameraStream';

type Preview = { calibrated: boolean; engine: string; detections: PreviewBox[] };

export function boxStyle(box: Box): CSSProperties {
  return { left: box.x * 100 + '%', top: box.y * 100 + '%', width: box.w * 100 + '%', height: box.h * 100 + '%' };
}

export function CameraPanel({
  enabled, busy, onPhoto, brickognize,
}: {
  enabled: boolean; busy: boolean; onPhoto: (photo: Blob) => void; brickognize: boolean;
}) {
  const { camera, running, connecting, aspect, updateAspect, preview, fps, devices, device,
    notice, previewError, start, stop } = useCameraStream<Preview>('/ws/stream', true);
  const file = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  async function takePhoto() {
    if (!camera.current?.videoWidth) return;
    const photo = await frameBlob(camera.current, document.createElement('canvas'), 2048, 0.94);
    if (photo) onPhoto(photo);
  }

  return (
    <>
      <div className="panel scan-panel">
        <div className="panel-heading">
          <div className="panel-title"><ScanLine size={19} /><h2>Vista de escaneo</h2></div>
          <span className={'status-chip' + (running ? ' good' : '')}><i />{running ? 'En vivo' : 'Cámara inactiva'}</span>
        </div>
        <div className={'camera-stage' + (dragging ? ' dragging' : '')} onDragOver={(event) => {
          if (enabled && !busy) { event.preventDefault(); setDragging(true); }
        }} onDragLeave={() => setDragging(false)} onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const photo = event.dataTransfer.files[0];
          if (enabled && !busy && photo) onPhoto(photo);
        }}>
          {running ? (
            <div className="camera-media" style={{ aspectRatio: aspect }}>
              <video ref={camera} muted playsInline onLoadedMetadata={(event) => updateAspect(event.currentTarget)} />
              <div className="camera-overlay" aria-hidden="true">
                {preview?.detections.map((region, index) =>
                  <i key={index} className={'live-box' + (region.collision ? ' collision' : '')} style={boxStyle(region.box)} />)}
              </div>
            </div>
          ) : (
            <div className="camera-empty">
              <div className="scope" aria-hidden="true"><i /><i /><i /><i /><Camera size={30} strokeWidth={1.55} /></div>
              <strong>Tu tapete, listo para escanear</strong>
              <span>{enabled ? 'Activá la cámara o arrastrá una foto del lote.' : 'Creá una caja para empezar a contar piezas.'}</span>
            </div>
          )}
          {busy && <div className="stage-busy" role="status"><span className="spinner" /> Analizando el lote…</div>}
        </div>
        <div className="camera-bar">
          <input ref={file} type="file" hidden accept="image/jpeg,image/png,image/webp" onChange={(event) => {
            const pick = event.currentTarget.files?.[0];
            if (pick) onPhoto(pick);
            event.currentTarget.value = '';
          }} />
          {running ? <>
            <button className="button primary" disabled={busy} onClick={() => void takePhoto()}><Camera size={17} /> Capturar lote</button>
            <button className="button icon" aria-label="Apagar cámara" title="Apagar cámara" onClick={stop}><VideoOff size={17} /></button>
            {devices.length > 1 && <select aria-label="Elegir cámara" value={device} disabled={busy} onChange={(event) => void start(event.target.value)}>
              {devices.map((media, index) => <option key={media.deviceId} value={media.deviceId}>{media.label || 'Cámara ' + (index + 1)}</option>)}
            </select>}
          </> : <button className="button primary" disabled={!enabled || busy || connecting} onClick={() => void start()}>
            <Camera size={17} /> {connecting ? 'Conectando…' : 'Activar cámara'}
          </button>}
          <button className="button secondary" disabled={!enabled || busy} onClick={() => file.current?.click()}><Upload size={16} /> Cargar foto</button>
        </div>
        {notice && <p className="inline-notice" role="status">{notice}</p>}
        {running && <div className="preview-legend">
          <span><i className="legend-dot green" /> {preview?.detections.length ?? 0} regiones</span>
          <span><i className="legend-dot amber" /> Posible colisión</span>
          <span>{previewError ? 'Analizador reconectando' : preview?.calibrated ? 'Tapete calibrado' : 'Buscando marcadores'}</span>
          {preview && <span>{preview.engine === 'yolo-mps' ? 'YOLO26 · MPS' : 'OpenCV'}</span>}
          {fps !== null && <span>{fps} FPS de detección</span>}
        </div>}
      </div>
      {enabled && brickognize && <p className="privacy-note"><CircleHelp size={15} /> Al capturar se envían los recortes aislados a Brickognize para sugerir piezas.</p>}
    </>
  );
}
