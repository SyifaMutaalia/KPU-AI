# Workflow n8n KPU dan integrasinya dengan halaman admin

Folder ini berisi export dua workflow yang berjalan di n8n:

| File | Workflow | Hubungan ke halaman admin |
| --- | --- | --- |
| `WF1 - Ingestion PDF KPU per Pasal.json` | Ingestion PDF JDIH → Pinecone | Setelah Pinecone menerima upsert, node **Kirim Status Sukses ke Admin** memanggil `POST /api/v1/admin/ingestion/callback` → muncul di **Dashboard → Documents**. Webhook-nya juga menjadi target tombol **Retry** di **Dashboard → Errors**. |
| `WF2- Error Handler dan Monitoring KPU (execution log).json` | Error Trigger | Node **Kirim Error ke Admin** memanggil `POST /api/v1/admin/ingestion/error` → muncul di **Dashboard → Errors** dengan status `failed` (bisa di-Retry). |

Halaman **Dashboard → Workflows** membaca daftar workflow dan 100 eksekusi terbaru langsung dari n8n REST API (`N8N_API_URL` + `N8N_API_KEY`).

Export tidak berisi secret. Setelah impor, pilih credential pada node yang disebut di bawah.

## Alur data

```
Jadwal 06.00 ─► JDIH ─► cek ingestion.documents ─┐
Webhook (manual / Retry admin) ─► respon {accepted, execution_id} ─┤
                                                   ▼
          Siapkan Dokumen ─► Download PDF ─► Hitung Hash File ─┬► Kirim Status Processing ke Admin
                                                               └► Extract PDF ─► Pinecone (insert)
          ─► Rangkum Hasil Upsert ─► Kirim Status Sukses ke Admin  (status=success, pinecone_confirmed=true)

Error apa pun di WF1 ─► WF2 Error Trigger ─► Kirim Error ke Admin
```

Index (`kpu-subang-rag`), namespace (`kpu_jdih`), dan text splitter tidak diubah.

**Sumber dokumen:** (1) PKPU di JDIH KPU RI: node *02a - Halaman Daftar PKPU* membuka halaman daftar `jdih.kpu.go.id/peraturan-kpu` 1-17 (urut terbaru, mencakup semua PKPU sejak 2017); *ambil URL dan metadata PDF* membaca judul, tahun, dan tautan PDF tiap kartu; *Daftar PKPU Sukses* + *Saring PKPU Baru* melewati PKPU yang sudah `success` sebelum halaman detailnya dibuka, sehingga JDIH tidak dibuka ratusan kali per hari. Halaman daftar yang gagal dilewati tanpa menghentikan halaman lain. (2) Keputusan KPU Kabupaten Subang di koleksi Kab/Kota JDIH (node *03 - Buka Koleksi KPU Subang* membuka koleksi Kabupaten Subang lalu membaca halaman daftar 1-5). Produk hukum Pemkab Subang (mis. Peraturan Bupati tentang Pilkades e-voting) dari `jdih.subang.go.id` dimasukkan lewat **Ingest PDF ini** di dashboard admin, sebaiknya dengan judul dokumen.

**OCR dengan LLM (tanpa Tesseract):** setelah *Extract PDF*, node *Cek Teks PDF* menilai apakah PDF hasil scan (teks kurang dari 150 karakter per halaman, watermark JDIH tidak dihitung). PDF scan diunggah sebagai file ke OpenAI (*Upload PDF ke OpenAI*, Files API), lalu ditranskripsi lewat Responses API memakai `file_id` (*Transkripsi PDF Scan (LLM)*, credential **OpenAI account**); file dihapus kembali dari OpenAI setelahnya (*Hapus File di OpenAI*). Isi PDF tidak pernah disimpan sebagai base64 di data eksekusi n8n, sehingga memori server tetap kecil. ditranskripsi apa adanya ke Markdown dengan penanda `<!-- PAGE: N -->`. PDF digital tetap memakai teks aslinya. Kedua jalur lalu dipotong per Pasal/diktum (*Potong per Pasal/Diktum*) sebelum embedding, dan metadata `legal_reference` serta `text_source` (`llm_markdown` / `pdf_text`) ikut disimpan.

**Pembersihan teks & vektor lama:** sebelum dipotong, footer JDIH (`jdih.kpu.go.id`, watermark `jdih.kpu.go.id/jabar/subang`) dan nomor halaman (`- 3 -`) dibuang. Setiap vektor baru diberi metadata `ingest_run` (ID eksekusi). Setelah upsert Pinecone terkonfirmasi, node *Cari Vektor Lama* → *Pilih ID Lama* → *Hapus Vektor Lama* menghapus vektor dengan `source_url` sama yang berasal dari eksekusi lain, sehingga proses ulang mengganti isi lama tanpa duplikat. Bila langkah ini gagal, ingestion tetap sukses (paling buruk ada vektor dobel sementara).

**Status dokumen di dashboard admin:** *pending* (antre) dikirim node *Kirim Status Antre ke Admin* untuk dokumen yang akan diproses pada eksekusi ini; *processing* dikirim tepat setelah PDF diunduh (node *Kirim Status Processing ke Admin*, di jalur utama sebelum OCR); *success* setelah Pinecone mengonfirmasi upsert; *failed* bila langkah mana pun gagal (via WF2). Status *pending* tidak menimpa dokumen yang sudah *success*.

**Cadangan bila JDIH down:** JDIH BPK (`peraturan.bpk.go.id`) dilindungi tantangan anti-bot Cloudflare sehingga tidak bisa diambil oleh workflow otomatis; bila JDIH KPU tidak bisa diakses, permintaan diulang (retry) dan dokumen yang belum terambil diproses pada jadwal berikutnya. Isi Pinecone tidak terpengaruh saat JDIH down.

**Ingest PDF manual (tombol *Ingest PDF ini*):** node *Cek Status di JDIH* membaca nomor dan tahun dari nama file (mis. `2026kpt3213003.pdf`, `2024pkpu002.pdf`), mencari dokumen itu di daftar JDIH (maks. 5–6 halaman), lalu membaca "Keterangan Status" di halaman detailnya. Dokumen **Berlaku** tercatat `berlaku` beserta judul resminya; dokumen **Tidak Berlaku/Dicabut** tidak diproses (tercatat di Error log); bila JDIH tidak bisa dihubungi, ingestion tetap berjalan dengan status `belum_diverifikasi`. Antar-permintaan ingestion dari dashboard berjeda 2 menit; dashboard menampilkan hitung mundurnya.

**Aturan seleksi dokumen** (node *Periksa Link Download* dan *periksa dokumen yang sudah diproses*):

1. Hanya dokumen dengan status **Berlaku** di halaman detail JDIH. Dokumen *Tidak Berlaku*, *Dicabut*, atau yang statusnya tidak terbaca tidak diproses.
2. Tahun terbit (dibaca dari judul "Nomor … Tahun YYYY", atau dari nama file seperti `2025pkpu001.pdf`): **PKPU sejak 2017** (PKPU dan Keputusan lama yang masih Berlaku sudah dimasukkan sekali lewat backfill, lihat di bawah; jadwal harian cukup menangkap dokumen baru) dan **Keputusan KPU Kabupaten Subang sejak 2024**. Batas atas mengikuti tahun berjalan + 1.

**Backfill sekali jalan (Desember 2026):** dokumen Berlaku di luar rentang jadwal harian dimasukkan dengan salinan sementara WF1 (pemicu webhook + daftar dokumen hasil inventarisasi JDIH, diproses per 5 dokumen/80 halaman, lalu workflow sementara dihapus): semua PKPU Berlaku (termasuk 2008–2016), Keputusan KPU Kabupaten Subang Berlaku semua tahun, Keputusan KPU Provinsi Jawa Barat Berlaku (`document_type` = `Keputusan KPU Provinsi Jawa Barat`), serta UU Pemilu dan UU Pilkada yang berlaku (`document_type` = `Undang-Undang`: UU 7/2017, UU 7/2023, UU 1/2015, UU 8/2015, UU 10/2016, UU 6/2020). Status keberlakuan dibaca dari halaman detail JDIH; halaman detail UU tidak mencantumkan status, sehingga UU dipilih manual (UU yang sudah dicabut, misalnya UU 8/2012 dan UU 15/2011, tidak dimasukkan). JDIH hanya menyediakan UU 7/2017 bagian batang tubuh halaman 1–150.
4. Paling banyak **10 dokumen baru per eksekusi** (node *Batasi 5 Dokumen per Jalan*), diproses **satu per satu** (node *Proses Satu per Satu*: unduh → OCR/ekstrak → Pinecone → callback, baru dokumen berikutnya) agar memori server n8n tidak habis. Sisa dokumen diproses pada jadwal berikutnya.
3. Dokumen yang `source_url`-nya sudah berstatus `success` di `ingestion.documents` tidak diproses ulang, baik dari jadwal harian, tombol **Pindai JDIH**, maupun webhook dengan `pdf_url`.

**Yang di-embed adalah teks asli hasil ekstraksi PDF**, bukan hasil tulis ulang AI. Node "Normalisasi ke Markdown / JSON" dihapus: menulis ulang seluruh peraturan dengan LLM berisiko memotong atau mengubah isi pasal, sehingga chatbot bisa mengutip teks yang tidak ada di dokumen aslinya.

Setiap chunk di Pinecone membawa metadata yang dibutuhkan chatbot untuk menampilkan sumber dan menerapkan guardrail: `source_url`, `document_id`, `title`, `document_type`, `document_number`, `year`, `legal_status`, `file_hash`. `title` dan `legal_status` dibaca dari halaman detail JDIH. Jika status tidak terbaca, nilainya `belum_diverifikasi` dan jawaban chatbot diberi catatan. Dokumen `tidak_berlaku` tidak pernah dipakai sebagai bukti.

Vektor lama yang dimasukkan sebelum perubahan ini tidak punya metadata tersebut, sehingga diabaikan chatbot. Sebaiknya kosongkan namespace `kpu_jdih` di konsol Pinecone, lalu jalankan **Pindai JDIH sekarang** dari halaman admin Dokumen.

## Langkah pemasangan

1. **Backend** — pastikan `.env` server (folder `infra`) berisi nilai acak privat untuk:
   - `INGESTION_CALLBACK_SECRET`
   - `ADMIN_RETRY_WEBHOOK_SECRET`
   - `ADMIN_RETRY_WEBHOOK_URL=http://n8n:5678/webhook/kpu-ingest-pdf`
   - `N8N_API_KEY` (buat di n8n: **Settings → n8n API**), `N8N_API_URL=http://n8n:5678`

   Lalu bangun ulang dan jalankan backend: `docker compose build kpu-backend && docker compose up -d kpu-backend`.
2. **Credential n8n** (buat di n8n, jangan di Git):
   - **KPU Ingestion Callback Header** — tipe *Header Auth*, name `X-Ingestion-Key`, value = `INGESTION_CALLBACK_SECRET`.
   - **KPU - Webhook Ingestion Auth** (sudah ada, dipakai node *Webhook Ingestion*) — ubah name header menjadi `X-Admin-Retry-Secret`, value = `ADMIN_RETRY_WEBHOOK_SECRET`.
   - **Postgres account** di node *periksa dokumen yang sudah diproses* harus mengarah ke **database aplikasi di Neon** (host, database, user, dan password dari `DATABASE_URL` backend; aktifkan SSL), bukan database internal n8n. Tanpa ini WF1 tidak tahu dokumen mana yang sudah diproses.
3. **Impor WF2** — buka WF2 di editor → menu `…` → *Import from File* → pilih file WF2. Pada node **Kirim Error ke Admin** pilih credential *KPU Ingestion Callback Header*. Simpan dan pastikan aktif.
4. **Impor WF1** dengan cara yang sama. Pilih credential *KPU Ingestion Callback Header* pada node **Kirim Status Sukses ke Admin**. Buka **Settings → Error Workflow** dan pastikan terpilih WF2 (export sudah berisi ID `mESA9ldYO9uzhHzA`; jika ID WF2 Anda berbeda, pilih ulang). Simpan dan aktifkan.

Impor ke workflow yang sudah ada (bukan membuat workflow baru) supaya ID workflow dan URL webhook tetap sama.

## Kontrol dari halaman admin

Halaman **Dashboard → Dokumen** punya panel **Kontrol ingestion**:

- **Pindai JDIH sekarang**: menjalankan WF1 seperti jadwal harian (dokumen yang sudah `success` dilewati).
- **Ingest PDF ini**: memproses satu URL PDF resmi (host harus ada di `RAG_ALLOWED_HOSTS`, mis. `jdih.kpu.go.id`).

Tabel dokumen otomatis diperbarui setiap 15 detik selama ada dokumen `processing`. Jika WF2 mencatat error, banner merah muncul di semua halaman admin dan menu Error log menampilkan jumlahnya.

Backend memerlukan `PINECONE_NAMESPACE=kpu_jdih` (default baru) dan `PINECONE_INDEX_NAME=kpu-subang-rag` agar chatbot membaca vektor dari WF1.

## Memanggil WF1 lewat webhook

```bash
curl -X POST https://<N8N_HOST>/webhook/kpu-ingest-pdf \
  -H "X-Admin-Retry-Secret: <ADMIN_RETRY_WEBHOOK_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"pdf_url": "https://jdih.kpu.go.id/data/data_pkpu/....pdf", "title": "PKPU ..."}'
```

- Dengan `pdf_url`: hanya PDF itu yang diproses. URL yang sudah berstatus `success` di `ingestion.documents` dilewati (tidak diproses ulang).
- Tanpa `pdf_url` (dipakai tombol **Retry** admin, body berisi `error_id`): menjalankan pemindaian JDIH yang sama seperti jadwal harian; dokumen yang sudah `success` dilewati. Setiap dokumen yang berhasil dikirim dengan `retry_error_id`, sehingga error asal berubah menjadi `retry_succeeded`. Jika eksekusi retry gagal, WF2 menandai error asal `retry_failed`.
- Webhook segera membalas `{"accepted": true, "execution_id": "..."}`; itu berarti eksekusi diterima, **bukan** ingestion selesai.

## Batasan yang perlu diketahui

- Error Trigger n8n tidak berjalan untuk eksekusi manual dari editor. Uji dengan jadwal atau webhook.
- Jika Retry tidak menemukan dokumen baru (semua sudah `success`), tidak ada callback, sehingga status error tetap `retry_requested`.
- `pasal_count` dihitung dari jumlah nomor `Pasal N` unik pada chunk yang di-upsert.
- Node HTTP memanggil backend publik `https://ai-agent-kpu-api.vercel.app`. Jika backend dipindah, ganti URL pada node **Kirim Status Processing ke Admin**, **Kirim Status Sukses ke Admin**, dan **Kirim Error ke Admin**.
