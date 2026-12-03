'use client';

import { useEffect, useRef, useState } from 'react';
import RichText from './RichText';

type Source = { title: string; url: string; kind?: string; note?: string | null };

/** Potongan teks yang sedang diketik: sembunyikan sitasi yang belum lengkap ("[1") dan tutup tanda tebal/miring. */
function partial(text: string): string {
  let t = text.replace(/\[[^\]\n]*$/, '');
  if ((t.match(/\*\*/g) || []).length % 2) t += '**';
  else if ((t.replace(/\*\*/g, '').match(/\*/g) || []).length % 2) t += '*';
  return t;
}

/** Tampilkan jawaban yang SUDAH diverifikasi huruf demi huruf (±3 detik), seperti ChatGPT.
 *  Klik jawaban untuk langsung menampilkan semuanya. Pengguna dengan "kurangi gerakan" langsung melihat teks penuh. */
export function Typewriter({ text, sources, onDone }: { text: string; sources: Source[]; onDone: () => void }) {
  const [shown, setShown] = useState(0);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  useEffect(() => {
    const reduce = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduce || !text) { setShown(text.length); doneRef.current(); return; }
    const step = Math.max(2, Math.ceil(text.length / 150));
    const timer = setInterval(() => {
      setShown(current => {
        const next = Math.min(text.length, current + step);
        if (next >= text.length) { clearInterval(timer); setTimeout(() => doneRef.current(), 0); }
        return next;
      });
    }, 20);
    return () => clearInterval(timer);
  }, [text]);

  const finish = () => { if (shown < text.length) { setShown(text.length); doneRef.current(); } };
  const typing = shown < text.length;
  return <div className={`typewriter${typing ? ' is-typing' : ''}`} onClick={finish} title="Klik untuk menampilkan seluruh jawaban">
    {/* Pembaca layar hanya membacakan teks lengkap, bukan per huruf. */}
    <div aria-hidden="true"><RichText text={typing ? partial(text.slice(0, shown)) : text} sources={sources} /></div>
    <span className="sr-only">{text}</span>
  </div>;
}

const STAGES: Array<[number, string]> = [
  [0, 'Mencari di dokumen peraturan…'],
  [7, 'Memeriksa situs dan media sosial resmi KPU…'],
  [20, 'Menyusun jawaban…'],
  [32, 'Memeriksa sitasi sumber…'],
];

/** Indikator tahapan kerja agent selama menunggu jawaban (urutan langkah sebenarnya, waktu perkiraan). */
export function AgentStages() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 500);
    return () => clearInterval(timer);
  }, []);
  const label = [...STAGES].reverse().find(([at]) => seconds >= at)?.[1] ?? STAGES[0][1];
  return <div className="typing" role="status"><span /><span /><span /> {label}<small className="typing-time">{seconds} dtk</small></div>;
}
