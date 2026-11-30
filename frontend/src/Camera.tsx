import { Camera, CircleHelp, ScanLine, Upload, VideoOff } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import type { Box, PreviewBox } from './api';

type Preview = { calibrated: boolean; engine: string; detections: PreviewBox[] };

export function boxStyle(box: Box): CSSProperties {
  return { left: box.x * 100 + '%', top: box.y * 100 + '%', width: box.w * 100 + '%', height: box.h * 100 + '%' };
}

function frameBlob(video: HTMLVideoElement, canvas: HTMLCanvasElement, limit: number, quality: number) {
  const scale = Math.min(1, limit / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext('2d', { alpha: false, colorSpace: 'srgb' })?.drawImage(
    video, 0, 0, canvas.width, canvas.height,
  );
  return new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
}

export function CameraPanel({
  enabled, busy, onPhoto, brickognize,
}: {
  enabled: boolean; busy: boolean; onPhoto: (photo: Blob) => void; brickognize: boolean;
}) {
  const camera = useRef<HTMLVideoElement>(null);
  const source = useRef<MediaStream | null>(null);
  const lifecycle = useRef(0);
  const file = useRef<HTMLInputElement>(null);
  const [running, setRunning] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [aspect, setAspect] = useState(16 / 10);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [fps, setFps] = useState<number | null>(null);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [device, setDevice] = useState('');
  const [notice, setNotice] = useState('');
  const [previewError, setPreviewError] = useState(false);
  const [dragging, setDragging] = useState(false);

  useEffect(() => () => {
    lifecycle.current += 1;
    source.current?.getTracks().forEach((track) => track.stop());
  }, []);

  useEffect(() => {
    if (!running || !camera.current || !source.current) return;
    const video = camera.current;
    const live = source.current;
    live.getVideoTracks().forEach((track) => {
      track.onended = () => {
        if (source.current === live) {
          setRunning(false);
          setNotice('La cámara se desconectó.');
        }
      };
    });
    video.srcObject = live;
    void video.play().catch(() => setNotice('El navegador no pudo iniciar la cámara.'));
    return () => { video.srcObject = null; };
  }, [running, device]);

  useEffect(() => {
    const video = camera.current;
    if (!running || !video) return;
    const canvas = document.createElement('canvas');
    let active = true;
    let pending = false;
    let currentFrame = 0;
    let sentFrame = 0;
    let currentTime = -1;
    let nextFrame = 0;
    let frames = 0;
    let windowStart = performance.now();
    let reconnect: number | undefined;
    let timeout: number | undefined;
    let socket: WebSocket;
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';

    function connect() {
      socket = new WebSocket(scheme + '//' + location.host + '/ws/stream');
      socket.onopen = () => {
        pending = false;
        frames = 0;
        windowStart = performance.now();
        setPreviewError(false);
        sendFrame();
      };
      socket.onmessage = ({ data }) => {
        if (!active) return;
        window.clearTimeout(timeout);
        pending = false;
        const result = JSON.parse(String(data)) as Preview & { error?: string };
        if (result.error) {
          setPreviewError(true);
          setPreview(null);
        } else {
          setPreviewError(false);
          setPreview(result);
          frames += 1;
          const now = performance.now();
          if (now - windowStart >= 1000) {
            setFps(Math.round(frames * 1000 / (now - windowStart)));
            frames = 0;
            windowStart = now;
          }
        }
        sendFrame();
      };
      socket.onclose = () => {
        if (!active) return;
        window.clearTimeout(timeout);
        pending = false;
        setPreview(null);
        setFps(null);
        setPreviewError(true);
        reconnect = window.setTimeout(connect, 1600);
      };
      socket.onerror = () => socket.close();
    }
    function sendFrame() {
      if (!active || !video?.videoWidth || sentFrame === currentFrame || pending ||
          socket.readyState !== WebSocket.OPEN) return;
      pending = true;
      sentFrame = currentFrame;
      const current = socket;
      void frameBlob(video, canvas, 960, 0.67).then((blob) => {
        if (!active || current !== socket) return;
        if (!blob || current.readyState !== WebSocket.OPEN) {
          pending = false;
          return;
        }
        current.send(blob);
        timeout = window.setTimeout(() => current.close(), 4000);
      }).catch(() => { pending = false; });
    }

    function requestFrame() {
      if (!active || !video) return;
      if (typeof video.requestVideoFrameCallback === 'function') {
        nextFrame = video.requestVideoFrameCallback(() => {
          currentFrame += 1;
          sendFrame();
          requestFrame();
        });
      } else {
        nextFrame = requestAnimationFrame(() => {
          if (video.currentTime !== currentTime && video.videoWidth) {
            currentTime = video.currentTime;
            currentFrame += 1;
            sendFrame();
          }
          requestFrame();
        });
      }
    }

    connect();
    requestFrame();
    return () => {
      active = false;
      if (typeof video.cancelVideoFrameCallback === 'function') video.cancelVideoFrameCallback(nextFrame);
      else cancelAnimationFrame(nextFrame);
      window.clearTimeout(reconnect);
      window.clearTimeout(timeout);
      socket.close();
    };
  }, [running]);

  function stop() {
    lifecycle.current += 1;
    source.current?.getTracks().forEach((track) => track.stop());
    source.current = null;
    setRunning(false);
    setConnecting(false);
    setPreview(null);
    setFps(null);
  }

  async function start(id?: string) {
    stop();
    const attempt = lifecycle.current;
    setNotice('');
    setConnecting(true);
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('Cámara no disponible.');
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          width: { ideal: 2560 }, height: { ideal: 1440 }, frameRate: { ideal: 60 },
          ...(id ? { deviceId: { exact: id } } : { facingMode: { ideal: 'environment' } }),
        },
      });
      if (lifecycle.current !== attempt) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      source.current = stream;
      setDevice(stream.getVideoTracks()[0].getSettings().deviceId ?? '');
      setRunning(true);
      const list = await navigator.mediaDevices.enumerateDevices();
      if (lifecycle.current === attempt) setDevices(list.filter((media) => media.kind === 'videoinput'));
    } catch (error) {
      if (lifecycle.current === attempt) {
        setNotice(error instanceof DOMException && error.name === 'NotAllowedError'
          ? 'Habilitá el permiso de cámara en el navegador o cargá una foto.'
          : 'No se encontró una cámara disponible. Podés cargar una foto.');
      }
    } finally {
      if (lifecycle.current === attempt) setConnecting(false);
    }
  }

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
              <video ref={camera} muted playsInline onLoadedMetadata={(event) => {
                const video = event.currentTarget;
                if (video.videoHeight) setAspect(video.videoWidth / video.videoHeight);
              }} />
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
