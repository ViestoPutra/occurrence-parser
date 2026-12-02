# Occurrence Parser — paper taksonomi → Darwin Core 29 kolom

Aplikasi web untuk mengubah paper taksonomi menjadi tabel occurrence
**Darwin Core 29 kolom**. Parser deterministik dari `pythonOnly/` tetap menjadi
jalur utama, dan **Gemini (Google AI Studio)** tersedia sebagai opsi eksplisit
memakai API key milik pengguna sendiri.

Aplikasi dapat dipublikasikan gratis di **Vercel** (frontend + API Python) atau
**GitHub Pages** (frontend statis, mode AI-only).

## Dua jalur parsing

| Jalur | Kapan dipakai | Butuh API key | Output |
|---|---|---|---|
| **Deterministik** | Default. Adapter `hulcr`, `pfeiffer`, `proszynski`, lalu `generic` | Tidak | Baris hasil skrip asli, dengan `qc_flags` |
| **Gemini — fallback** | Hanya jika parser deterministik menghasilkan 0 baris | Ya | Baris AI, divalidasi, diberi flag `llm_unverified` |
| **Gemini — AI saja** | Saat pengguna memilih mode ini | Ya | Gemini memparsing; hasil deterministik menjadi cadangan |

Baris AI tidak pernah dianggap final. Setiap baris wajib direview, dan kolom
`qc_flags` menunjukkan field yang kosong atau tidak valid.

## Baseline regresi

| Kasus | Adapter | Baris |
|---|---|---:|
| Hulcr & Cognato 2013 — Xyleborini of New Guinea | `hulcr` | **766** |
| Pfeiffer 2011 — Formicidae of Borneo (appendix) | `pfeiffer` / `appendix` | **779** |
| Prószyński 2010 — Salticidae | `proszynski` | **61** |

Angka ini berasal dari tiga paper yang sudah diperiksa dan dipakai sebagai
kontrak regresi, bukan klaim akurasi universal.

## Mulai cepat (lokal)

Tidak ada dependensi pihak ketiga untuk menjalankan aplikasi web dan API.

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# opsional: alat pengembangan (pytest, PyMuPDF)
pip install -r requirements-dev.txt

# hasilkan web/spec.json + web/samples/ dari sumber Python
python scripts/build_web.py

# jalankan frontend + API di satu origin
python scripts/serve_web.py --port 8000
```

Buka `http://127.0.0.1:8000`.

Alternatif tanpa venv:

```powershell
py scripts\build_web.py
py scripts\serve_web.py
```

> `web/` harus dibuka lewat server, bukan `file://`, karena aplikasi memakai
> `fetch()` untuk memuat `spec.json`, contoh paper, dan API.

## Cara pakai

1. Pilih **Contoh** (tiga paper uji), **Unggah** PDF/Markdown, atau **Tempel**
   teks.
2. Pilih adapter. **Auto-detect** disarankan; Pfeiffer memakai varian
   `appendix` untuk paper lengkap.
3. Biarkan **AI · Gemini** pada mode **Mati** untuk parsing deterministik.
4. Klik **Parse paper**.
5. Periksa tab **Tabel**, **Peringatan**, **Teks sumber**, dan **Diagnostik**.
   Klik dua kali pada sel untuk mengedit; perubahan langsung dipakai saat
   ekspor.
6. Ekspor **CSV** (UTF-8 BOM, aman untuk Excel), **JSON**, **Markdown**, atau
   salin sebagai TSV.

Untuk paper contoh, badge **PASS** membandingkan jumlah baris dengan baseline
(766 / 779 / 61). Hasil AI selalu diberi label “bukan baseline”.

## Opsi AI: Gemini (Google AI Studio)

1. Ambil API key gratis di <https://aistudio.google.com/apikey>.
2. Di panel **AI · Gemini**, pilih mode:
   - **Mati** — tidak ada teks yang dikirim ke Google;
   - **Fallback** — Gemini hanya dipanggil bila parser deterministik
     menghasilkan 0 baris;
   - **AI saja** — Gemini memparsing; hasil deterministik dipakai bila AI
     gagal/kosong.
3. Tempel key, lalu **Tes koneksi** untuk melihat model yang tersedia. Pilih
   model dari dropdown, atau klik ikon muat ulang di sampingnya. Default:
   `gemini-2.5-flash`.
4. Centang **Ingat di perangkat ini** hanya jika perangkat aman. Key disimpan
   di `localStorage`; tanpa centang, key hanya ada di memori tab.

Cara kerja:

- Browser memanggil `https://generativelanguage.googleapis.com/v1beta`
  **langsung** dengan key pengguna. Server aplikasi tidak pernah menerima key.
- Teks dipecah per treatment/chunk (maksimum ±12.000 karakter) agar hemat
  kuota dan tidak melewati batas output model.
- Prompt dan `responseSchema` 29 kolom berasal dari `occurrence_parser/llm/prompt.py`
  dan diekspor ke `web/spec.json`, sehingga browser dan server memakai kontrak
  yang sama.
- Hasil AI divalidasi deterministik: nama harus binomial, koordinat harus dalam
  rentang, tanggal dikonversi ke ISO 8601, dan duplikat digabung.
- Kuota gratis Gemini dibatasi per menit; aplikasi mencoba ulang dengan
  backoff untuk error 429/5xx.

## Deploy

### Vercel (disarankan)

Vercel menjalankan frontend statis **dan** fungsi Python, sehingga parser
deterministik aktif.

1. Impor repositori di <https://vercel.com/new>.
2. Framework preset: **Other**. Build command: kosong. Output directory:
   `web` (sudah diatur di `vercel.json`).
3. Deploy. Tidak ada environment variable yang wajib.
4. Buka `https://<project>.vercel.app`.

`vercel.json` sudah mengatur:

- `outputDirectory: "web"`;
- fungsi `api/*.py` dengan `maxDuration: 60`;
- `includeFiles` untuk `occurrence_parser/**`, `pythonOnly/**`, dan
  `tests/baselines.json` (skrip legacy dipanggil sebagai subprocess);
- header `Cache-Control` untuk API dan sampel.

API key Gemini **tidak** perlu dipasang di Vercel. Jika ingin memakai jalur CLI
di server, variabel opsional `GEMINI_API_KEY` juga didukung.

### GitHub Pages

Workflow `.github/workflows/pages.yml` membangun aset web dan menerbitkannya.

1. Buka **Settings → Pages** di repositori GitHub.
2. Pada **Build and deployment → Source**, pilih **GitHub Actions**.
3. Push ke branch `main` (atau jalankan workflow manual).

Halaman Pages bersifat statis: parser Python tidak tersedia, sehingga aplikasi
otomatis masuk **mode AI-only**. Pilih mode AI dan isi API key Gemini.

Ingin tetap memakai parser Python dari Pages? Deploy API ke Vercel, lalu isi
`web/config.js`:

```js
window.OCCURRENCE_CONFIG = {
  apiBase: "https://<project>.vercel.app",
};
```

API mengirim header CORS `*`, jadi frontend Pages dapat memanggil Vercel.
`scripts/build_web.py` tidak menimpa `config.js`.

CSP di `web/index.html` sudah mengizinkan `https://*.vercel.app`. Jika memakai
domain kustom, tambahkan domain tersebut ke direktif `connect-src`.

## API

API bersifat stateless, hanya memproses teks, dan tidak menyimpan API key.
Semua respons JSON.

| Endpoint | Metode | Fungsi |
|---|---|---|
| `/api/health` | GET | Versi, 29 kolom, daftar adapter, baseline, info Gemini |
| `/api/parse` | POST | Pipeline deterministik (tanpa jaringan) |
| `/api/chunks` | POST | Pecah teks seperti CLI, untuk panggilan Gemini dari browser |
| `/api/validate` | POST | Validasi, flag, dedup, dan ID `LLM-####` |

Contoh:

```bash
curl -s https://<project>.vercel.app/api/health

curl -s -X POST https://<project>.vercel.app/api/parse \
  -H "Content-Type: application/json" \
  -d "{\"markdown\":\"## Aus bus Smith, 2020\\n\\nType: INDONESIA. Bali...\",\"adapter\":\"auto\"}"
```

Batas: body 8 MB, teks 3.000.000 karakter, 20.000 baris hasil validasi.
Vercel sendiri membatasi body sekitar 4,5 MB; untuk paper sangat besar, unggah
Markdown per bagian.

## Struktur folder

```
.
├── api/                          # entry point Vercel (thin handlers)
│   ├── health.py  parse.py  chunks.py  validate.py
├── occurrence_parser/
│   ├── webapi.py                 # logika API bersama Vercel + dev server
│   ├── pipeline.py               # prepare → detect → parse → normalize
│   ├── registry.py               # daftar adapter + auto-detect
│   ├── adapter.py                # antarmuka adapter + runner skrip legacy
│   ├── schema.py                 # 29 kolom + normalisasi record
│   ├── structural.py             # segmentasi treatment + ekstraksi field
│   ├── cleaning.py               # NFKC, de-hyphenation, header/footer
│   ├── export.py                 # CSV/Markdown + ringkasan qc_flags
│   ├── config.py                 # path, ambang, setelan Gemini
│   ├── pdf_to_md.py              # PDF → Markdown via PyMuPDF (lokal)
│   ├── marker_to_md.py           # PDF → Markdown via Marker (lokal, lambat)
│   ├── llm/
│   │   ├── gemini.py             # klien REST stdlib (tanpa dependensi)
│   │   ├── prompt.py             # prompt + responseSchema 29 kolom
│   │   ├── chunker.py            # potong Markdown per treatment
│   │   ├── validate.py           # binomial, koordinat, tanggal, jumlah
│   │   ├── postprocess.py        # dedup + ID LLM-####
│   │   ├── cache.py              # cache lokal + audit.jsonl
│   │   └── fallback.py           # orkestrasi Gemini
│   └── adapters/                 # hulcr, pfeiffer, proszynski, generic, manual
├── pythonOnly/                   # TIDAK diubah; dipanggil sebagai subprocess
├── web/                          # frontend statis (HTML/CSS/JS)
│   ├── index.html  style.css  app.js  config.js
│   ├── spec.json                 # DIHASILKAN oleh scripts/build_web.py
│   └── samples/                  # tiga paper + index.json (dihasilkan)
├── scripts/
│   ├── build_web.py              # regenerasi spec.json + samples
│   ├── serve_web.py              # server lokal (frontend + API)
│   └── smoke_pipeline.py         # uji baseline tanpa server
├── tests/                        # pytest + baselines.json
├── vercel.json
└── requirements.txt              # kosong: runtime hanya stdlib
```

`web/spec.json` dan `web/samples/` **dihasilkan**. Jangan mengeditnya manual;
ubah sumber Python lalu jalankan:

```powershell
python scripts/build_web.py
```

## Memakai dari Python

```python
from pathlib import Path
from occurrence_parser.pipeline import run_pipeline
from occurrence_parser.export import records_to_csv_bytes

markdown = Path("pythonOnly/proszynki/paper.md").read_text(encoding="utf-8-sig")
result = run_pipeline(markdown, source_name="proszynki.md", adapter_id="auto")

print(result.adapter_id, len(result.records))
Path("occurrences.csv").write_bytes(records_to_csv_bytes(result.records))
```

Dengan Gemini (butuh key):

```python
result = run_pipeline(
    markdown,
    llm_only=True,             # atau llm_fallback=True
    llm_api_key="AIza...",
    llm_model="gemini-2.5-flash",
)
```

## Konversi PDF

- **Di browser:** PDF diekstrak dengan pdf.js 4.10.38 dari jsDelivr. Hasilnya
  teks per baris, tanpa OCR.
- **Di lokal:** `occurrence_parser/pdf_to_md.py` (PyMuPDF) atau
  `marker_to_md.py` (Marker, lebih rapi tetapi sangat lambat).
- **Disarankan:** unggah Markdown hasil konversi yang sudah diperiksa. Tiga
  paper uji memakai Markdown tersebut.

Perbandingan PDF vs Markdown untuk paper uji:

| Paper | Baris dari PDF | Baris dari Markdown | Catatan |
|---|---:|---:|---|
| Pfeiffer 2011 (appendix) | 779 | 779 | tabel berhasil direkonstruksi |
| Hulcr & Cognato 2013 | 642 | 766 | checklist multi-halaman sebagian hilang |
| Prószyński 2010 | 31 | 61 | font PDF rusak; perlu OCR/Markdown |

Angka PDF dapat berubah antarversi pustaka. Baseline regresi selalu memakai
Markdown.

## Tes

```powershell
pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\smoke_pipeline.py
```

`smoke_pipeline.py` menjalankan tiga paper tanpa server dan mencetak:

```
hulcr              rows=766   expected=766   adapter=hulcr       top=hulcr        ok
pfeiffer_appendix  rows=779   expected=779   adapter=pfeiffer    top=pfeiffer     ok
proszynski         rows=61    expected=61    adapter=proszynski  top=proszynski   ok
```

Tes juga menjaga agar `web/spec.json` tetap sama dengan kontrak Python dan agar
tidak ada sisa referensi ke gateway lama.

## Konfigurasi

Semua opsional, lewat environment variable:

| Variabel | Default | Fungsi |
|---|---|---|
| `OCCURRENCE_LEGACY_DIR` | `./pythonOnly` | lokasi skrip lama |
| `OCCURRENCE_SAMPLE_DIR` | `./data/hasil convert md` | lokasi Markdown contoh |
| `OCCURRENCE_DETECTION_THRESHOLD` | `0.20` | ambang auto-detect |
| `OCCURRENCE_DETECTION_MARGIN` | `0.05` | selisih minimum dua skor teratas |
| `OCCURRENCE_PARSE_TIMEOUT` | `300` | batas waktu parser legacy (detik) |
| `OCCURRENCE_GENERIC_FALLBACK` | `1` | coba adapter generik bila tidak ada yang spesifik |
| `OCCURRENCE_PDF_BACKEND` | `auto` | `auto`, `marker`, atau `pymupdf` |
| `OCCURRENCE_MARKER_BINARY` | dicari otomatis | path `marker_single` |
| `OCCURRENCE_MARKER_MODE` | `fast` | mode Marker (`fast`/`balanced`) |
| `OCCURRENCE_MARKER_TIMEOUT` | `7200` | batas waktu konversi Marker |
| `OCCURRENCE_MARKER_PAGE_RANGE` | kosong | batasi halaman, mis. `0-2` |
| `GEMINI_API_KEY` / `OCCURRENCE_GEMINI_API_KEY` | kosong | key untuk pemakaian CLI/server |
| `GEMINI_MODEL` / `OCCURRENCE_GEMINI_MODEL` | `gemini-2.5-flash` | model default |
| `OCCURRENCE_GEMINI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | endpoint API |
| `OCCURRENCE_LLM_TIMEOUT` | `120` | timeout per permintaan Gemini (detik) |

## Keamanan dan privasi

- API key Gemini dikirim **dari browser langsung ke Google**. Server aplikasi
  tidak menerima, menyimpan, atau mencatat key.
- Key hanya disimpan di `localStorage` jika pengguna mencentang
  “Ingat di perangkat ini”.
- Mode **Mati** tidak mengirim teks apa pun ke Google.
- Konten paper dikirim ke Google hanya pada mode AI, per chunk, bukan sebagai
  file utuh.
- Tidak ada telemetri atau analitik pihak ketiga.
- Konten halaman memakai CSP yang membatasi skrip ke origin sendiri + jsDelivr
  (pdf.js) dan koneksi ke Gemini + jsDelivr.

## Batasan yang disengaja

- **Bukan parser universal.** Tiga adapter dioptimalkan untuk paper uji;
  format baru bisa menghasilkan baris parsial. Adapter `generic` memberi
  kandidat ber-flag `generic_adapter` / `unverified_format`, bukan hasil final.
- **Kolom kosong diperbolehkan.** Baris parsial tidak dibuang; lihat
  `qc_flags` dan `completeness:n/28`.
- **Hasil AI tidak terverifikasi.** Flag `llm_fallback`, `llm_unverified`, dan
  flag field kosong wajib diperiksa.
- **Ekstraksi PDF di browser tidak memakai OCR.** Untuk PDF hasil pindai,
  gunakan OCR/Marker lalu unggah Markdown.
- **Kuota gratis Gemini terbatas.** Paper besar dipecah menjadi banyak chunk;
  gunakan mode Fallback bila parser deterministik sudah memadai.
