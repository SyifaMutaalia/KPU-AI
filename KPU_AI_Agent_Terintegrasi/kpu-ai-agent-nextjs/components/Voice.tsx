'use client';

import { useEffect, useRef, useState } from 'react';
import { httpErrorMessage, networkErrorMessage, readJson } from '../lib/httpError';

/** Fitur suara (ElevenLabs): tombol "Dengarkan" untuk membacakan jawaban dan tombol mikrofon untuk bertanya dengan suara.
 *  Ditujukan antara lain untuk pengguna tunanetra, low vision, atau yang kesulitan mengetik. */

let currentAudio: HTMLAudioElement | null = null;
let stopCurrent: (() => void) | null = null;

export function useVoiceEnabled(): boolean {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    let active = true;
    fetch('/api/voice/config', { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : { enabled: false }))
      .then(d => { if (active) setEnabled(Boolean(d?.enabled)); })
      .catch(() => { /* fitur suara disembunyikan bila tidak tersedia */ });
    return () => { active = false; };
  }, []);
  return enabled;
}

async function errorFrom(response: Response): Promise<string> {
  try { await readJson(response); } catch (e) { return e instanceof Error ? e.message : httpErrorMessage(response.status); }
  return httpErrorMessage(response.status);
}

export function SpeakButton({ text, csrf, onError }: { text: string; csrf: () => string | null; onError: (m: string) => void }) {
  const [state, setState] = useState<'idle' | 'loading' | 'playing'>('idle');
  const urlRef = useRef<string | null>(null);

  useEffect(() => () => { if (urlRef.current) URL.revokeObjectURL(urlRef.current); }, []);

  function stop() {
    currentAudio?.pause();
    currentAudio = null;
    stopCurrent = null;
    setState('idle');
  }

  async function play() {
    if (state === 'playing') { stop(); return; }
    if (state === 'loading') return;
    stopCurrent?.();
    setState('loading');
    try {
      if (!urlRef.current) {
        const response = await fetch('/api/voice/tts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() ?? '' },
          body: JSON.stringify({ text }),
        });
        if (!response.ok) throw new Error(await errorFrom(response));
        urlRef.current = URL.createObjectURL(await response.blob());
      }
      const audio = new Audio(urlRef.current);
      currentAudio = audio;
      stopCurrent = stop;
      audio.onended = stop;
      audio.onerror = stop;
      await audio.play();
      setState('playing');
    } catch (e) {
      setState('idle');
      onError(networkErrorMessage(e, 'Jawaban tidak bisa dibacakan.'));
    }
  }

  const label = state === 'playing' ? 'Hentikan suara' : state === 'loading' ? 'Menyiapkan suara…' : 'Dengarkan jawaban';
  return <button type="button" className={`voice-play ${state}`} onClick={() => void play()} aria-label={label} aria-pressed={state === 'playing'} title={label}>
    <span aria-hidden>{state === 'playing' ? '■' : '🔊'}</span> {state === 'playing' ? 'Hentikan' : state === 'loading' ? 'Menyiapkan…' : 'Dengarkan'}
  </button>;
}

export function MicButton({ csrf, disabled, onText, onError }: {
  csrf: () => string | null; disabled: boolean; onText: (text: string) => void; onError: (m: string) => void;
}) {
  const [state, setState] = useState<'idle' | 'recording' | 'processing'>('idle');
  const recorderRef = useRef<MediaRecorder | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  async function start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      onError('Browser ini belum mendukung perekaman suara. Coba Chrome, Edge, atau Safari terbaru.');
      return;
    }
    try {
      stopCurrent?.();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find(t => MediaRecorder.isTypeSupported(t)) ?? '';
      const recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const chunks: Blob[] = [];
      recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      recorder.onstop = () => {
        stream.getTracks().forEach(t => t.stop());
        if (timerRef.current) clearTimeout(timerRef.current);
        void upload(new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }));
      };
      recorderRef.current = recorder;
      recorder.start();
      setState('recording');
      timerRef.current = setTimeout(() => recorder.state === 'recording' && recorder.stop(), 60_000); // maksimal 1 menit
    } catch {
      onError('Izin mikrofon ditolak. Izinkan akses mikrofon di pengaturan browser untuk bertanya dengan suara.');
    }
  }

  async function upload(blob: Blob) {
    setState('processing');
    try {
      const response = await fetch('/api/voice/stt', {
        method: 'POST',
        headers: { 'Content-Type': blob.type.split(';')[0] || 'audio/webm', 'X-CSRF-Token': csrf() ?? '' },
        body: blob,
      });
      if (!response.ok) throw new Error(await errorFrom(response));
      const data = await response.json();
      if (typeof data.text === 'string' && data.text.trim()) onText(data.text.trim());
    } catch (e) {
      onError(networkErrorMessage(e, 'Suara tidak bisa diubah menjadi teks.'));
    } finally { setState('idle'); }
  }

  function toggle() {
    if (state === 'recording') recorderRef.current?.stop();
    else if (state === 'idle') void start();
  }

  const label = state === 'recording' ? 'Berhenti merekam dan ubah menjadi teks' : state === 'processing' ? 'Mengubah suara menjadi teks…' : 'Tanya dengan suara';
  return <>
    <button type="button" className={`mic ${state}`} onClick={toggle} disabled={disabled || state === 'processing'} aria-label={label} aria-pressed={state === 'recording'} title={label}>
      <span aria-hidden>{state === 'recording' ? '■' : state === 'processing' ? '…' : '🎤'}</span>
    </button>
    <span className="sr-only" aria-live="assertive">{state === 'recording' ? 'Sedang merekam. Tekan tombol lagi untuk berhenti.' : state === 'processing' ? 'Mengubah suara menjadi teks.' : ''}</span>
  </>;
}
