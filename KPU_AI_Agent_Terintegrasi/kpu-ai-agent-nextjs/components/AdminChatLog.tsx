'use client';

import { useCallback, useEffect, useState } from 'react';
import AdminShell from '@/components/AdminShell';
import { httpErrorMessage } from '@/lib/httpError';

type IssueRow = {
  id: string; trace_id: string; occurred_at: string; kind: 'error' | 'abstain' | string;
  reason: string; http_status: number; duration_ms: number; question_excerpt: string | null;
};
type PageData = { items: IssueRow[]; page: number; page_size: number; total: number; counts: Record<string, number> };

const KIND_LABEL: Record<string, string> = { error: 'Error', abstain: 'Belum dapat memastikan' };

/** Log Chat: pertanyaan warga yang tidak bisa dijawab, dicari lewat trace ID. Ringkasan pertanyaan terhapus otomatis setelah 30 hari. */
export default function AdminChatLog() {
  const [data, setData] = useState<PageData | null>(null);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [kind, setKind] = useState('');
  const [trace, setTrace] = useState('');
  const [traceInput, setTraceInput] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const params = new URLSearchParams({ page: String(page), page_size: '25' });
      if (kind) params.set('kind', kind);
      if (trace) params.set('trace_id', trace);
      if (dateFrom) params.set('date_from', dateFrom);
      if (dateTo) params.set('date_to', dateTo);
      const response = await fetch(`/api/admin/dashboard/chat-issues?${params}`, { cache: 'no-store' });
      const result = await response.json();
      if (!response.ok) throw new Error(httpErrorMessage(response.status, result));
      setData(result);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Gagal memuat log chat.'); }
    finally { setLoading(false); }
  }, [page, kind, trace, dateFrom, dateTo]);
  useEffect(() => { void load(); }, [load]);
  const filtered = Boolean(kind || trace || dateFrom || dateTo);

  return <AdminShell><div className="admin-content">
    <header className="admin-heading"><div><p className="eyebrow">KUALITAS JAWABAN</p><h1>Log Chat</h1>
      <p>Pertanyaan warga yang berakhir error atau &quot;belum dapat memastikan&quot;. Cari dengan ID yang disebutkan warga. Ringkasan pertanyaan dihapus otomatis setelah 30 hari; data teknis tetap untuk evaluasi.</p></div></header>
    {data && <div className="chatlog-stats" role="status">
      <span><b>{data.counts.error ?? 0}</b> error</span>
      <span><b>{data.counts.abstain ?? 0}</b> belum dapat memastikan</span>
    </div>}
    <form className="admin-filters" onSubmit={(event) => { event.preventDefault(); setTrace(traceInput.trim()); setPage(1); }}>
      <label>Trace ID<input value={traceInput} maxLength={32} placeholder="mis. a3f9c2e1" onChange={(event) => setTraceInput(event.target.value)} /></label>
      <label>Jenis<select value={kind} onChange={(event) => { setKind(event.target.value); setPage(1); }}>
        <option value="">Semua</option><option value="error">Error</option><option value="abstain">Belum dapat memastikan</option>
      </select></label>
      <label>Dari tanggal<input type="date" value={dateFrom} max={dateTo || undefined} onChange={(event) => { setDateFrom(event.target.value); setPage(1); }} /></label>
      <label>Sampai tanggal<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(event) => { setDateTo(event.target.value); setPage(1); }} /></label>
      <button className="button primary" type="submit">Cari</button>
      {filtered && <button className="button secondary" type="button" onClick={() => { setKind(''); setTrace(''); setTraceInput(''); setDateFrom(''); setDateTo(''); setPage(1); }}>Reset</button>}
    </form>
    {loading && <p className="admin-state" role="status">Memuat log chat...</p>}
    {error && <div className="error-box" role="alert">{error}<button onClick={() => void load()}>Coba lagi</button></div>}
    {!loading && !error && data && data.items.length === 0 && <p className="admin-empty">{filtered ? 'Tidak ada kejadian pada filter ini.' : 'Belum ada pertanyaan yang gagal dijawab.'}</p>}
    {!loading && !error && data && data.items.length > 0 && <>
      <div className="admin-table-wrap"><table className="admin-table"><thead><tr><th>Waktu</th><th>Trace ID</th><th>Jenis</th><th>Ringkasan pertanyaan</th><th>Penyebab teknis</th><th>Durasi</th></tr></thead>
        <tbody>{data.items.map((item) => <tr key={item.id}>
          <td>{new Date(item.occurred_at).toLocaleString('id-ID')}</td>
          <td><code>{item.trace_id}</code></td>
          <td><span className={`status-pill ${item.kind === 'error' ? 'status-failed' : 'status-pending'}`}>{KIND_LABEL[item.kind] ?? item.kind}</span>{item.kind === 'error' && <small>HTTP {item.http_status}</small>}</td>
          <td>{item.question_excerpt ?? <small>(dihapus setelah 30 hari)</small>}</td>
          <td>{item.reason || '—'}</td>
          <td>{(item.duration_ms / 1000).toFixed(1)} dtk</td>
        </tr>)}</tbody>
      </table></div>
      <div className="pagination"><span>{data.total} kejadian · Halaman {data.page}</span><div><button className="button secondary" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Sebelumnya</button><button className="button secondary" disabled={page * data.page_size >= data.total} onClick={() => setPage((value) => value + 1)}>Berikutnya</button></div></div>
    </>}
  </div></AdminShell>;
}
