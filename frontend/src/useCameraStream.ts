import { useEffect, useState } from 'react';
import { frameBlob, useCamera } from './useCamera';

export function useCameraStream<T>(endpoint: string, allowUpload = false) {
  const source = useCamera({ allowUpload });
  const { camera, running, device } = source;
  const [preview, setPreview] = useState<T | null>(null);
  const [fps, setFps] = useState<number | null>(null);
  const [previewError, setPreviewError] = useState(false);

  useEffect(() => {
    const video = camera.current;
    setPreview(null);
    setFps(null);
    setPreviewError(false);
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
    let freshness: number | undefined;
    let socket: WebSocket;
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';

    function connect() {
      socket = new WebSocket(scheme + '//' + location.host + endpoint);
      socket.onopen = () => {
        pending = false;
        frames = 0;
        windowStart = performance.now();
        setPreviewError(false);
        sendFrame();
      };
      socket.onmessage = ({ data }) => {
        if (!active) return;
        const result = JSON.parse(String(data)) as T & { error?: string };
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
      socket.close();
    };
  }, [running, device, endpoint]);

  return { ...source, preview, fps, previewError };
}
