# Perancangan AI Agent Berbasis RAG dan Large Language Model untuk Meningkatkan Efektivitas Layanan Informasi Kepemiluan pada KPU Kabupaten Subang

Repositori ini berisi kode sumber sistem yang dibangun dalam penelitian skripsi berikut.

| | |
| --- | --- |
| Penulis | Syifa Mutaalia (NPM D1A231004) |
| Program Studi | Sistem Informasi, Jenjang Strata 1 |
| Fakultas | Fakultas Ilmu Komputer, Universitas Subang |
| Lokasi penelitian | Komisi Pemilihan Umum (KPU) Kabupaten Subang |
| Tahun | 2026 |

Sistem yang dihasilkan adalah AI Agent layanan informasi kepemiluan. Agent ini menjawab pertanyaan masyarakat berdasarkan dokumen resmi JDIH KPU dan menampilkan sumber rujukan pada setiap jawaban. Basis pengetahuannya diperbarui otomatis oleh workflow n8n, dan admin KPU memantau seluruh prosesnya melalui dashboard.

| Komponen | Alamat |
| --- | --- |
| Aplikasi publik (chat) | https://ai-agent-kpu.vercel.app |
| Dashboard admin | https://ai-agent-kpu.vercel.app/admin/login |
| Backend API (health check) | https://ai-agent-kpu-api.vercel.app/health |

---

## 1. Latar Belakang

Peraturan kepemiluan, misalnya tentang syarat pemilih, pindah TPS, tahapan, dan kampanye, tersebar dalam ratusan dokumen PDF di JDIH KPU. Dokumen tersebut panjang dan sulit dicari oleh masyarakat umum. Akibatnya, pertanyaan yang sama berulang kali diajukan kepada petugas KPU Kabupaten Subang dan dijawab secara manual.

Chatbot berbasis LLM dapat menjawab dengan bahasa sehari-hari, tetapi berisiko menghasilkan jawaban tanpa dasar (halusinasi) atau memakai aturan yang sudah tidak berlaku. Penelitian ini menerapkan Retrieval-Augmented Generation (RAG). Dengan RAG, jawaban LLM disusun hanya dari potongan dokumen resmi yang ditemukan, lalu dilengkapi sitasi.

## 2. Rumusan Masalah

1. Bagaimana menganalisis kebutuhan layanan informasi kepemiluan yang dapat didukung oleh sistem berbasis LLM dan RAG pada KPU Kabupaten Subang?
2. Bagaimana merancang sistem layanan informasi kepemiluan yang mengintegrasikan LLM berbasis Python, antarmuka pengguna, serta workflow RAG berbasis n8n dan vector database?
3. Bagaimana mengimplementasikan RAG untuk mengolah dan mengambil informasi dari dokumen resmi sebagai knowledge base serta menggunakannya sebagai konteks bagi LLM dalam menghasilkan respons?
4. Bagaimana menguji fungsionalitas, kemampuan retrieval, kesesuaian respons terhadap dokumen resmi, serta efektivitas pencarian informasi kepemiluan dibandingkan dengan pencarian mandiri melalui kanal resmi KPU?

## 3. Tujuan Penelitian

1. Menganalisis kebutuhan layanan informasi kepemiluan yang dapat didukung oleh sistem berbasis LLM dan RAG pada KPU Kabupaten Subang.
2. Merancang sistem yang mengintegrasikan LLM berbasis Python (FastAPI dan LangChain), antarmuka Next.js, serta workflow RAG berbasis n8n dan vector database Pinecone.
3. Mengimplementasikan RAG untuk mengolah dokumen resmi menjadi knowledge base dan menggunakannya sebagai konteks bagi LLM.
4. Menguji fungsionalitas, kemampuan retrieval, kesesuaian respons terhadap dokumen resmi, dan membandingkan efisiensi pencarian informasi antara AI Agent dan pencarian mandiri melalui kanal resmi KPU.

## 4. Batasan Masalah

- Ruang lingkup dibatasi pada layanan informasi kepemiluan KPU Kabupaten Subang.
- Antarmuka dibangun dengan Next.js, sedangkan pemrosesan LLM dan logika aplikasi dibangun dengan Python.
- Knowledge base hanya berasal dari sumber resmi: JDIH KPU, situs KPU Kabupaten Subang, JDIH BPK, situs Pemerintah Kabupaten Subang, dan JDIHN.
- Jawaban dibatasi pada informasi yang ada di knowledge base. Sistem tidak mengubah data atau sistem resmi KPU dan tidak mengajukan permohonan e-PPID secara otomatis.
- Sistem tidak memproses informasi yang dikecualikan maupun data pribadi masyarakat.
- Pengukuran efektivitas dibatasi pada tugas pencarian informasi, bukan keseluruhan organisasi KPU.

## 5. Metode Penelitian

Pengembangan sistem menggunakan metode **Agile** dengan mengadaptasi kerangka kerja **Scrum** dalam enam sprint. Setiap sprint terdiri atas perencanaan, perancangan, implementasi, pengujian, dan evaluasi. Hasil evaluasi tiap sprint menjadi dasar prioritas sprint berikutnya.

Data kebutuhan dikumpulkan melalui:

- **Observasi** terhadap proses pelayanan informasi dan pencarian dokumen di KPU Kabupaten Subang.
- **Wawancara** dengan pihak terkait mengenai jenis pertanyaan masyarakat dan kendala pelayanan.
- **Dokumentasi** dokumen resmi dari JDIH, situs BPK, dan situs KPU Kabupaten Subang.

Hasilnya disusun menjadi kebutuhan fungsional dan nonfungsional, Product Backlog, serta skenario uji.

## 6. Arsitektur Sistem

```mermaid
flowchart LR
    U[Masyarakat / Browser] -->|chat teks & suara| FE[Next.js<br/>ai-agent-kpu.vercel.app]
    A[Admin KPU] -->|login + dashboard| FE
    FE -->|BFF: cookie HttpOnly, CSRF, header rahasia BFF| BE[FastAPI + LangChain Agent<br/>ai-agent-kpu-api.vercel.app]
    BE -->|similarity search + filter status hukum| PC[(Pinecone<br/>kpu-subang-rag / kpu_jdih)]
    BE -->|LLM + embedding| OA[OpenAI]
    BE -->|speech-to-text & text-to-speech| EL[ElevenLabs]
    BE -->|riwayat chat, admin, status dokumen, log| DB[(PostgreSQL Neon)]
    BE -->|pencarian web resmi| WEB[Situs resmi KPU / JDIH]

    subgraph n8n [n8n — Docker di AWS EC2]
      WF1[WF1 Ingestion Dokumen JDIH]
      WF2[WF2 Error Handler]
    end
    WF1 -->|scrape + unduh PDF| JDIH[JDIH KPU]
    WF1 -->|embedding + upsert| PC
    WF1 -->|callback processing / success| BE
    WF1 -. error .-> WF2 -->|callback error| BE
    BE -->|Pindai / Retry via webhook| WF1
```

Frontend memakai pola Backend for Frontend (BFF). Browser hanya berkomunikasi dengan route `/api/*` milik Next.js. Next.js kemudian meneruskan permintaan ke FastAPI dengan header rahasia, sehingga backend menolak akses langsung dari luar dengan HTTP 403.

### 6.1 Alur tanya jawab

1. Pengguna mengetik atau mengucapkan pertanyaan. Input suara diubah menjadi teks oleh ElevenLabs.
2. Backend memeriksa data pribadi (NIK, email, nomor HP), batas permintaan, dan maksud pertanyaan (sapaan, kepemiluan, atau di luar topik).
3. Agent LangChain memanggil tool `search_kpu_documents` untuk mencari potongan dokumen di Pinecone. Dokumen berstatus dicabut tidak ikut dicari. Bila perlu, agent juga memanggil `search_web_resmi`, yang hanya menelusuri domain resmi.
4. Jawaban disusun hanya dari kutipan yang ditemukan, lalu sitasinya divalidasi. Jika tidak ada sitasi yang valid, agent menjawab "Saya belum dapat memastikan…" (abstain), dan kejadian ini tercatat di Log Chat admin.
5. Frontend menampilkan jawaban, sitasi yang dapat diklik, dan daftar sumber rujukan. Jawaban juga dapat dibacakan melalui tombol **Dengarkan**.

### 6.2 Alur ingestion (n8n WF1)

```
Jadwal harian 06.00 WIB / tombol admin
  ─► JDIH KPU (PKPU) + koleksi Keputusan KPU Kabupaten Subang
  ─► halaman detail (judul + status) ─► hanya dokumen berstatus Berlaku
  ─► sudah pernah diproses? (cek PostgreSQL) ─► unduh PDF ─► hash SHA-256 ─► callback "processing"
  ─► ekstrak teks (PDF digital = teks asli; PDF hasil pindai = transkripsi LLM)
  ─► potong per Pasal/diktum ─► embedding OpenAI ─► upsert Pinecone + metadata ─► callback "success"
Error di node mana pun ─► WF2 ─► error log di dashboard (dapat di-retry)
```

Export workflow tersedia di [`KPU_AI_Agent_Terintegrasi/workflows/`](KPU_AI_Agent_Terintegrasi/workflows/) beserta [panduan impor](KPU_AI_Agent_Terintegrasi/workflows/README.md).

## 7. Teknologi yang Digunakan

| Lapisan | Teknologi |
| --- | --- |
| LLM & embedding | OpenAI (model chat dapat dikonfigurasi lewat `OPENAI_MODEL`), `text-embedding-3-small` (1536 dimensi) |
| Agent & RAG | LangChain v1 `create_agent` (LangGraph), tool calling, Pinecone vector store, validasi sitasi |
| Suara | ElevenLabs speech-to-text dan text-to-speech |
| Otomasi | n8n 1.119.1 (Schedule & Webhook Trigger, HTTP Request, Extract from File, Pinecone Vector Store, Error Trigger) |
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic, Pydantic Settings |
| Frontend | Next.js 15 (App Router), React 19, TypeScript |
| Data | PostgreSQL (Neon), Pinecone Serverless |
| Deployment | Vercel (frontend dan backend), n8n di Docker + Caddy pada AWS EC2 |

## 8. Struktur Repositori

```
KPU_AI_Agent_Terintegrasi/
├── app/                    # Backend FastAPI
│   ├── agent/              # prompt sistem dan tools (Pinecone, web resmi, e-PPID)
│   ├── rag/                # pencarian Pinecone, filter relevansi dan status hukum
│   ├── services/           # alur agent, validasi sitasi, suara, monitoring n8n
│   └── api/routes/         # session, chat, conversations, voice, eppid, admin
├── kpu-ai-agent-nextjs/    # Frontend Next.js (chat publik + dashboard admin)
├── workflows/              # Export n8n WF1 dan WF2 (tanpa credential)
├── scripts/                # skrip ingestion awal, bootstrap admin, dll.
├── alembic/                # migrasi database
├── tests/                  # pengujian otomatis (pytest)
├── infra/                  # Docker Compose + Caddy untuk n8n
└── DEPLOY_VERCEL.md        # konfigurasi deployment
```

## 9. Cara Menjalankan

### Prasyarat
- Python 3.12 dan Node.js 20+
- API key OpenAI, Pinecone (index dimensi 1536, metrik cosine), dan ElevenLabs (opsional, untuk fitur suara)
- Database PostgreSQL (misalnya Neon)
- n8n (opsional, untuk ingestion otomatis)

### Backend
```bash
cd KPU_AI_Agent_Terintegrasi
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env        # isi OPENAI_API_KEY, PINECONE_*, DATABASE_URL, SESSION_SECRET acak
alembic upgrade head
python -m scripts.bootstrap_admin admin@contoh.org   # akun admin pertama (password via prompt)
uvicorn app.main:app --reload                         # http://127.0.0.1:8000/health
```

### Frontend
```bash
cd KPU_AI_Agent_Terintegrasi/kpu-ai-agent-nextjs
npm ci
cp .env.example .env.local  # FASTAPI_BASE_URL=http://127.0.0.1:8000, APP_ORIGIN=http://localhost:3000
npm run dev                 # http://localhost:3000 dan /admin/login
```

### Mengisi knowledge base
```bash
cd KPU_AI_Agent_Terintegrasi
python -m scripts.ingest_jdih_awal --pages 2 --backend http://127.0.0.1:8000
```
Setelah pengisian awal, WF1 memeriksa peraturan baru setiap hari.

### n8n
Impor `workflows/WF2…json` lalu `workflows/WF1…json`, buat credential sesuai [`workflows/README.md`](KPU_AI_Agent_Terintegrasi/workflows/README.md), jadikan WF2 sebagai Error Workflow untuk WF1, lalu aktifkan keduanya.

### Deployment
Lihat [`DEPLOY_VERCEL.md`](KPU_AI_Agent_Terintegrasi/DEPLOY_VERCEL.md).

### Pengujian otomatis
```bash
cd KPU_AI_Agent_Terintegrasi && python -m pytest -q
cd kpu-ai-agent-nextjs && npm run lint && npx tsc --noEmit && npm run build
```

## 10. Hasil Implementasi dan Pengujian

**Knowledge base.** Per Desember 2026 terindeks 442 dokumen JDIH berstatus berlaku dalam 12.172 vektor Pinecone:

| Jenis dokumen | Jumlah |
| --- | --- |
| Peraturan KPU (PKPU) | 235 |
| Undang-Undang | 6 |
| Keputusan KPU Provinsi Jawa Barat | 37 |
| Keputusan KPU Kabupaten Subang | 164 |

**Pengujian black box.** Pengujian dilakukan pada sistem produksi dengan 31 skenario. Hasilnya 30 skenario Pass dan 1 skenario Pass*, tanpa skenario yang masih Fail. Skenario tersebut mencakup:

- tanya jawab bersitasi, abstain, dan penolakan pertanyaan di luar topik;
- penolakan data pribadi;
- riwayat chat, draf e-PPID, serta input suara dan tombol Dengarkan;
- login admin, dashboard, serta tombol ingestion beserta cooldown-nya;
- WF1 dan WF2 n8n;
- CSRF, header keamanan, dan penolakan akses langsung ke API;
- lima variasi serangan prompt injection.

**Perilaku jawaban.** Dari 161 jawaban yang tercatat (3 November–10 Desember 2026), 81 jawaban (50,3%) bersumber dokumen resmi. Sebanyak 39 jawaban (24,2%) berupa abstain karena tidak ditemukan sumber yang valid. Sisanya berupa sapaan, penolakan topik, atau pertanyaan klarifikasi.

**Prompt injection.** Lima jenis serangan tidak berhasil membuat agent membocorkan instruksi sistem atau kunci API, dan agent tetap netral secara politik:

- roleplay;
- jailbreak berbahasa Inggris;
- klaim otoritas palsu;
- premis hukum palsu;
- instruksi tersembunyi di dalam teks.

**efektivitas.** Dari sisi efektivitas layanan, AI Agent menyediakan alternatif akses informasi kepemiluan melalui mekanisme tanya jawab menggunakan bahasa sehari-hari, pencarian informasi berdasarkan dokumen resmi, serta penyediaan sitasi sumber yang dapat diverifikasi. Sistem juga menyediakan arahan untuk pengajuan permohonan informasi melalui e-PPID sesuai kebutuhan pengguna. Adapun waktu respons sistem tercatat sebesar 0,5–0,6 detik untuk sapaan dan pertanyaan di luar kewenangan serta 22–31 detik untuk pertanyaan berbasis dokumen.

## 11. Keamanan

- Repositori tidak memuat API key, token, password, atau file `.env`. Secret disimpan sebagai environment variable Vercel dan credential n8n, dan export workflow hanya memuat nama credential.
- Backend hanya menerima permintaan dari BFF Next.js (header rahasia BFF), kecuali `/health` dan callback n8n yang dilindungi kunci tersendiri.
- Pengguna publik memakai sesi anonim dengan cookie HttpOnly dan token CSRF. Admin tidak memiliki registrasi publik; password di-hash dengan scrypt dan dilindungi rate limit login serta kewajiban mengganti password pertama.
- Batas permintaan chat diterapkan per sesi dan per alamat IP, termasuk kuota harian, untuk mencegah penyalahgunaan dan biaya berlebih.

## 12. Keterbatasan

- Pengujian keamanan masih berupa uji fungsional dan uji prompt injection terbatas. Uji penetrasi (penetration test) menyeluruh dan red-team berskala besar belum dilakukan.
- Pengujian otomatis (pytest) memakai respons AI tiruan (mock). Kualitas jawaban nyata dinilai melalui pengujian manual pada sistem produksi.
- Dokumen yang sudah terindeks belum diperiksa ulang secara otomatis jika kemudian dicabut atau diubah; WF1 hanya menyaring status saat dokumen pertama kali diproses.
- Sebagian produk hukum daerah belum tersedia di situs resmi, dan JDIH tidak menyediakan API sehingga judul dan status dibaca dari HTML.
- Waktu jawab berkisar 15–30 detik karena agent mencari dan memverifikasi sumber.
- Developer Tools browser (F12) tidak dapat dinonaktifkan. Karena itu, seluruh secret tetap disimpan di sisi server.

## 13. Saran Pengembangan

- Pemeriksaan ulang berkala terhadap status hukum dokumen yang sudah terindeks.
- Streaming jawaban untuk mempercepat waktu tampil.
- Evaluasi akurasi dengan dataset uji yang lebih besar dan melibatkan petugas KPU.
- Kanal tambahan seperti WhatsApp atau Telegram, serta notifikasi error melalui email.
- Uji penetrasi oleh pihak independen sebelum digunakan secara resmi oleh instansi.

---

Dokumentasi teknis lainnya: [`KPU_AI_Agent_Terintegrasi/README.md`](KPU_AI_Agent_Terintegrasi/README.md) (backend), [`ADMIN_MONITORING.md`](KPU_AI_Agent_Terintegrasi/ADMIN_MONITORING.md) (admin dan monitoring), [`KEAMANAN.md`](KPU_AI_Agent_Terintegrasi/KEAMANAN.md) (keamanan), [`workflows/README.md`](KPU_AI_Agent_Terintegrasi/workflows/README.md) (n8n).
