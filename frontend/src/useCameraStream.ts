import { useEffect, useRef, useState } from 'react';
import type { BackgroundReply, BackgroundCommand } from './api';

export function frameBlob(video: HTMLVideoElement, canvas: HTMLCanvasElement, limit: number, quality: number) {
  const scale = Math.min(1, limit / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext('2d', { alpha: false, colorSpace: 'srgb' })?.drawImage(
    video, 0, 0, canvas.width, canvas.height,
  );
  return new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
}

export function useCameraStream<T>(endpoint: string, allowUpload = false) {
  const camera = useRef<HTMLVideoElement>(null);
  const source = useRef<MediaStream | null>(null);
  const lifecycle = useRef(0);
  const socketRef = useRef<WebSocket | null>(null);
  const [backgroundReply, setBackgroundReply] = useState<BackgroundReply | null>(null);
  const [running, setRunning] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [aspect, setAspect] = useState(16 / 10);
  const [preview, setPreview] = useState<T | null>(null);
  const [fps, setFps] = useState<number | null>(null);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [device, setDevice] = useState('');
  const [notice, setNotice] = useState('');
  const [previewError, setPreviewError] = useState(false);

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
          setPreview(null);
          setFps(null);
          setBackgroundReply(null);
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
    setPreview(null);
    setBackgroundReply(null);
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
    let freshness: number | undefined;
    let socket: WebSocket;
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';

    function connect() {
      socket = new WebSocket(scheme + '//' + location.host + endpoint);
      socketRef.current = socket;
      socket.onopen = () => {
        pending = false;
        frames = 0;
        windowStart = performance.now();
        setPreviewError(false);
        sendFrame();
      };
      socket.onmessage = ({ data }) => {
        if (!active) return;
        const result = JSON.parse(String(data)) as (T & { type?: 'frame'; error?: string }) | BackgroundReply;
        if (result.type === 'background') {
          setBackgroundReply(result);
          if (!result.error) setPreview(null);
          return;
        }
        window.clearTimeout(timeout);
        pending = false;
        if (result.error) {
          setPreviewError(true);
          setPreview(null);
        } else {
          setPreviewError(false);
          setPreview(result);
          window.clearTimeout(freshness);
          freshness = window.setTimeout(() => {
            setPreview(null);
            setFps(null);
          }, 1000);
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
        window.clearTimeout(freshness);
        pending = false;
        setPreview(null);
        setFps(null);
        setBackgroundReply(null);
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
      window.clearTimeout(freshness);
      socketRef.current = null;
      socket.close();
    };
  }, [running, endpoint]);

  function stop() {
    lifecycle.current += 1;
    source.current?.getTracks().forEach((track) => track.stop());
    source.current = null;
    setRunning(false);
    setConnecting(false);
    setPreview(null);
    setFps(null);
    setBackgroundReply(null);
    setPreviewError(false);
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

  function sendControl(message: BackgroundCommand) {
    const socket = socketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) return false;
    setBackgroundReply(null);
    socket.send(JSON.stringify(message));
    return true;
  }

  return {
    camera, running, connecting, aspect, updateAspect, preview, fps, devices, device,
    notice, previewError, start, stop, sendControl, backgroundReply,
  };
}
