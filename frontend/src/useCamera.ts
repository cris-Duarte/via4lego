import { useEffect, useRef, useState } from 'react';

export function frameBlob(video: HTMLVideoElement, canvas: HTMLCanvasElement, limit: number, quality: number) {
  const scale = Math.min(1, limit / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext('2d', { alpha: false, colorSpace: 'srgb' })?.drawImage(
    video, 0, 0, canvas.width, canvas.height,
  );
  return new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
}

export function useCamera({ allowUpload = false, frameRate = 60 } = {}) {
  const camera = useRef<HTMLVideoElement>(null);
  const source = useRef<MediaStream | null>(null);
  const lifecycle = useRef(0);
  const [running, setRunning] = useState(false);
  const [ready, setReady] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [aspect, setAspect] = useState(16 / 10);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [device, setDevice] = useState('');
  const [notice, setNotice] = useState('');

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
          setReady(false);
          setNotice('La cámara se desconectó.');
        }
      };
    });
    video.srcObject = live;
    void video.play().catch(() => setNotice('El navegador no pudo iniciar la cámara.'));
    return () => { video.srcObject = null; };
  }, [running, device]);

  function stop() {
    lifecycle.current += 1;
    source.current?.getTracks().forEach((track) => track.stop());
    source.current = null;
    setRunning(false);
    setConnecting(false);
    setReady(false);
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
          width: { ideal: 2560 }, height: { ideal: 1440 }, frameRate: { ideal: frameRate },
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
        const denied = error instanceof DOMException && error.name === 'NotAllowedError';
        const message = denied
          ? 'Habilitá el permiso de cámara en el navegador.'
          : 'No se encontró una cámara disponible.';
        setNotice(message + (allowUpload ? ' Podés cargar una foto.' : ''));
      }
    } finally {
      if (lifecycle.current === attempt) setConnecting(false);
    }
  }

  function updateAspect(video: HTMLVideoElement) {
    if (video.videoHeight) setAspect(video.videoWidth / video.videoHeight);
  }

  function markReady(video: HTMLVideoElement) {
    updateAspect(video);
    setReady(true);
  }

  return { camera, running, ready, connecting, aspect, updateAspect, markReady, devices, device, notice, start, stop };
}
