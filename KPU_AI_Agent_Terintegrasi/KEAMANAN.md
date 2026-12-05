# Keamanan AI Agent KPU Kabupaten Subang

Ringkasan kontrol keamanan yang aktif dan langkah perawatan yang dilakukan pengelola.

## Kontrol yang aktif

| Area | Kontrol |
| --- | --- |
| Halusinasi | Jawaban wajib bersitasi; tanpa sumber valid, agent tidak menjawab. Pertanyaan di luar kewenangan KPU ditolak. |
| Prompt injection | Isi dokumen/web diperlakukan sebagai data, bukan instruksi. Pembaca halaman hanya membuka domain resmi (allowlist) dan redirect di domain yang sama. |
| Akses API | Bila `BFF_SHARED_SECRET` diisi, FastAPI hanya menerima permintaan dari server Next.js (BFF). Pengecualian: `/health`, callback n8n (`/api/v1/admin/ingestion/callback`, `/api/v1/admin/ingestion/error`) yang punya secret sendiri. |
| Biaya / penyalahgunaan | Per sesi 12 pertanyaan/menit; per IP 30/menit dan 400/hari (chat & e-PPID), 20/menit dan 300/hari (suara); kuota global 2.000 chat dan 600 suara per hari. Semua bisa diubah lewat environment variable. |
| Sesi warga | Cookie `HttpOnly`, `Secure`, ID tersimpan ter-hash; token CSRF HMAC; pemeriksaan Origin. |
| Admin | Sandi scrypt; wajib ganti sandi awal; batas login per IP 8/menit; **maks. 10 login gagal per akun per 15 menit** (dari IP mana pun); reset via email dengan kode 6 digit, **maks. 10 kode salah per akun per 15 menit**. |
| Header browser | CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` (mikrofon hanya untuk situs ini), HSTS (Vercel). |
| Data pribadi | NIK/No. KK, nomor telepon, dan email ditolak di chat dan e-PPID (termasuk format berspasi/bertitik, `+62`, `[at]`); ringkasan di Log Chat disamarkan dan dihapus otomatis setelah 30 hari. |
| Secret | Tidak ada kunci di repo; semua di environment variable Vercel / credential n8n. Swagger dimatikan di produksi. |

## Perawatan berkala oleh pengelola

1. **Rotasi password Neon** (setelah password pernah dibagikan/terlihat):
   Neon Console → project → **Roles** → pilih role database → **Reset password** → salin `DATABASE_URL` baru →
   Vercel `ai-agent-kpu-api` → Settings → Environment Variables → ubah `DATABASE_URL` → **Redeploy**.
   Bila n8n memakai credential Postgres ke Neon, perbarui juga credential tersebut di n8n.
2. **Rotasi API key Pinecone**: Pinecone Console → **API Keys** → *Create API key* → ganti `PINECONE_API_KEY`
   di Vercel (backend) dan credential Pinecone di n8n → Redeploy dan uji satu pertanyaan → hapus key lama.
3. **Hapus token Vercel yang tidak dipakai**: Vercel → Account Settings → **Tokens** → hapus token lama.
4. **Batas pemakaian OpenAI**: platform.openai.com → Settings → Limits/Billing → atur batas bulanan dan email peringatan.
5. **n8n**: gunakan sandi kuat, jangan menambah workflow Form/Webhook tanpa autentikasi, dan perbarui ke versi
   terbaru secara terjadwal (versi yang dipakai: 1.119.1; beberapa advisory keamanan sudah terbit sesudahnya).
6. **Pantau** Dashboard → Errors dan Log Chat; lonjakan kode 429 menandakan ada yang mencoba menyalahgunakan layanan.
