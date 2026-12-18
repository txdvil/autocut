# AutoCut — konteks proyek untuk Claude Code

Baca file ini dulu setiap sesi. Bahasa kerja: **Indonesia**.

## Apa ini
Tool milik Thommy (YouTube **GwiGwi** / gwigwicom: review gadget, VO ElevenLabs + B-roll, edit di Premiere).
AutoCut menyusun rough cut B-roll otomatis dari VO → file **XML FCP7 (xmeml v4)** yang di-import ke Premiere.

Alur: VO ditranskrip per kata (`transcript.json`, Whisper lokal) → dipecah jadi beat (`beats.json`) →
footage dianalisis AI vision per frame tiap 2 dtk (cache `<folder footage>/_autocut_index/`) →
AI memilih momen klip per beat (`plan.json`) → XML + `laporan.html`.

## Lingkungan user
- Windows, **Adobe Premiere 2027 (v27.0.0, UXP 9.4)**, Python **3.12** (3.15 juga terpasang tapi TIDAK didukung
  onnxruntime; `findpy.bat` mencari 3.12/3.13/3.11/3.10), GPU NVIDIA (`install-gpu.bat` untuk cuBLAS/cuDNN).
- Dipakai lewat **aplikasi browser**: `AutoCut.vbs` (tanpa jendela, sejak v0.9.4) atau `AutoCut.bat` (dengan
  jendela hitam, untuk melihat error) → server lokal http://127.0.0.1:8765. Log mode tanpa jendela: `autocut_app.log`.
- AI: **Classai Router** (`https://router.classai.id`, format Anthropic Messages, key `sk_live_…`) dengan
  `claude-haiku-5.5` (analisis footage, vision, thinking dimatikan) + `claude-sonnet-5.5` (pemilih shot).
  Tes koneksi (teks + gambar) sudah LOLOS di PC user. Provider lain: Anthropic resmi, OpenAI, Gemini, Ollama, mock.
- Footage: Lumix 6K (5952x3968, 3:2) dan 4K, DJI Osmo. Folder proyek contoh `D:\Video 2026\Okt\Itel 300\...`,
  template `D:\Video 2026\1 Template Utama Full Review\`, project contoh `full_review_poco_f9_pro_1.prproj`.

## Struktur kode
| File | Isi |
|---|---|
| `autocut.py` | CLI/pipeline: `--step index\|transcribe\|learn\|learn_edit\|test_ai`, `--storyboard`, `--prproj`, `--reindex`, `--retranscribe` |
| `app.py`, `web/index.html` | Aplikasi browser: proyek, template, gaya editing, log live, tombol Keluar, `/api/ping`, `/api/quit`, mode `--hidden` |
| `autocut_lib/config.py` | default config + resolve path (relatif ke file config) |
| `media.py` | ffprobe/ffmpeg, rotasi, deteksi cut (`_NO_WINDOW` untuk subprocess di Windows) |
| `providers.py` | Anthropic/OpenAI/Gemini/Ollama/Mock via HTTP; Base URL (`api_keys.anthropic_url`/`openai_url`, atau `base_url`/`api_key` per AI); retry 429 + Retry-After; hitung token & biaya |
| `aitest.py` | Tes koneksi AI (teks + gambar warna acak + 1 frame footage) |
| `transcribe.py` | Whisper lokal (audio via FFmpeg), fallback CPU, hook DLL CUDA; engine `json` untuk tes |
| `beats.py` | pecah VO jadi beat; `merge_number_tokens`, `no_cut_after` (angka\|satuan, Rp\|angka, "240 x 296") |
| `indexer.py` | analisis footage + sinyal teknis (goyang/blur) per 0,5 dtk; multi-folder; orientasi |
| `signals.py` | ukur goyang/pan/blur/kecerahan (numpy), model kelayakan (logistic regression) |
| `planner.py` | pemilih shot mode video panjang (**perilakunya tidak boleh berubah**) |
| `export_xml.py` | XML Premiere; scale isi-penuh per klip; `crop_offset`; marker; **efek zoom pelan** (`pick_zoom`, `zoom_keys`) |
| `report.py` | laporan HTML (mode panjang & Shorts) |
| `learn.py` | belajar gaya dari YouTube (yt-dlp), video final, project .prproj, dan koreksi editan; profil gaya; tempo |
| `prproj.py` | parser .prproj (gzip XML; tick 254016000000/dtk) |
| `templates.py` | 12 template jenis video (full, intro, unboxing, …, shorts) |
| `storyboard.py` | Mode Shorts: validasi storyboard.json, pengurai angka Indonesia, cocokkan anchor, beat per baris |
| `shorts_planner.py` | pemilih klip mode Shorts (terpisah agar mode panjang tak tersentuh), **pembagian klip global** |
| `padanan.py` | padanan kata Shorts (notifikasi ≈ panggilan masuk ≈ pesan masuk, lagu ≈ musik, …) + grup tambahan `padanan:` di config; dipakai di prompt & skor kata kunci `shorts_planner.py` |
| `grafis.py` | skema `graphic` storyboard (SPEC-grafis bagian 1 & 3): `TYPES` per fase, `validate`, `from_onscreen_text` (angka → `big_number`, lain → `pop_text`), `marker_text`, `apply_to_storyboard` (hanya kalau `graphics.enabled`), `schedule` (waktu + aturan bagian 2 → `graphics_plan.json`) |
| `motion.py`, `grafik/*.html` | render grafis fase 1 (langkah 4): Chrome/Edge headless lewat DevTools (stdlib) → ProRes 4444 alpha `graphics/G01_<tipe>.mov` + PNG frame ke-6; area aman Shorts/panjang; frame diam diulang FFmpeg `loop`, animasi keluar (`exit`) dirender di akhir; demo `python -m autocut_lib.motion --demo <dir> --size 1080x1920` |
| `usulan.py` | usulan grafis AI (langkah 6, `graphics.ai_suggest`): pola VO dicari kode (`detect`), AI memilih + label/teks + `confidence`, angka & tipe dicek kode (`build`) → `storyboard.suggested.json` + bagian usulan di laporan (centang → unduh `storyboard.disetujui.json`); tidak dirender |
| `shottype.py` | jenis shot per klip (`index.shot_type`, default mati): 10 tipe spesifikasi bagian 7 + `lainnya`, 1 panggilan vision per klip dari 3 thumbnail → `shot_type` di index.json; `wanted(teks shot)` mengenali nama tipe + kata Indonesia (mis. "luar ruangan" → outdoor) |
| `transisi.py` | transisi video dari folder aset user (`transitions`, default mati): profil tutupan alpha per file (cache `_autocut_transisi.json` di folder aset), titik (Shorts: batas baris; panjang: akhir kalimat/jeda VO), jenis per aturan `categories`, file deterministik (bukan acak) |
| `sfx.py` | sound effect dari folder aset (`sfx`, default mati): hanya subfolder yang dipetakan (`sfx.transitions`), profil bunyi (onset/puncak/akhir/peak dB, cache `_autocut_sfx.json`, file > 8 dtk dilewati), pilihan deterministik, puncak di titik potong, Audio Levels di XML |
| `revisi.py` | chatbot revisi R1 (`docs/RANCANGAN-chatbot-revisi.md`): `autocut_state.json` di akhir proses (= rev1), kalimat → AI TASK:REVISE → operasi JSON tetap → kode menerapkan → `<output>/revisi/revN/<seq> revN.xml` + laporan; `--revise "..."` (usulan → `revisi/pending.json`), `--revise-apply`, `--yes`; riwayat `revisi/chat.json` |
| `preview.py` | preview MP4 tanpa Premiere (`docs/RANCANGAN-preview.md`): dari `autocut_state.json` rev1/revN; potongan per shot di `<output>/_preview_cache/` (kunci = file+stamp+frame+framing+ukuran), celah/MISSING hitam + teks, concat tanpa encode, lalu grafis/transisi overlay + VO/SFX `amix` + cap PREVIEW; framing = rumus `export_xml` (clip_scale, crop_offset lewat ekspresi overlay, zoom linear `scale eval=frame`); `--preview [N]` |
| `captions.py`, `grafik/caption.html` | K1 subtitle per kata Shorts (`docs/RANCANGAN-kinetik.md`): kata Whisper → token (angka kata → digit, angka+satuan digabung, 5.000, `replace` ejaan) → tampil sampai kata berikutnya (jeda > 0,4 dtk → hilang), disembunyikan saat grafis tampil, kata di hook lebih besar; klip `captions/S01.mov` per rentang (render hanya frame yang berubah), track di atas grafis, `<seq>.srt`, `captions_plan.json`, ikut di state/revisi/preview |
| `kwplace.py`, `grafik/keyword.html` | K2 judul kata kunci: `keyword` (pop/zoom_blur/slide_cross, accent/danger, angle); `graphics.onscreen_style: keyword` mengonversi `onscreen_text`; `graphics.keyword_auto_place` = vision memilih area kosong + sudut per judul (cache `keyword_layout.json`) |
| `subject.py` | posisi subjek 0–1 untuk shot terpilih (vision, cache `subjects.json`) |
| `tests/regresi.py` | tes regresi (lihat di bawah) |

Data user TIDAK masuk git: `config.yaml` (berisi API key), `projects/`, `style_library/`, `autocut_app.log`,
cache `_autocut_index/` di folder footage.

## Cara kerja yang diminta user (WAJIB)
- Kerjakan **bertahap**, **berhenti dan lapor** setelah tiap tahap. Jangan lanjut ke pekerjaan berikutnya tanpa diminta.
- Setiap perubahan kode: jalankan **`python tests/regresi.py`** (membandingkan kode sekarang vs commit terakhir
  dengan provider `mock` + footage sintetis). Mode panjang harus **IDENTIK** (`transcript.json`, `beats.json`,
  `plan.json`, XML tanpa `<uuid>`); mode Shorts juga, kecuali perbaikan yang disengaja (sebutkan bedanya).
- File `.bat`/`.vbs` harus **CRLF** (sudah diatur di `.gitattributes`).
- Naikkan versi di `autocut_lib/__init__.py` untuk tiap rilis, commit, lalu `git tag vX.Y.Z` dan push.
- Premiere tidak bisa dijalankan otomatis: hasil impor XML dicek user, jadi sebutkan apa yang perlu dicek.
- Opsi baru default **mati** supaya hasil lama tidak berubah.

## Riwayat versi
v0.1–0.2 pipeline + aplikasi browser · v0.3 multi-folder & orientasi · v0.4–0.5 belajar dari YouTube & .prproj ·
v0.6 kelayakan footage · v0.7 belajar dari koreksi editan · v0.8 proyek & template · v0.9.0 Mode Shorts ·
v0.9.1 rumus crop · **v0.9.2** pembagian klip global Shorts + Base URL (Classai) + Tes koneksi AI ·
**v0.9.3** efek zoom in/out pelan acak · **v0.9.4** jalan tanpa jendela hitam (AutoCut.vbs, tombol Keluar, auto-mati
±15 menit tanpa tab, versi lama ditutup otomatis saat versi baru dibuka) · **v0.9.5** padanan kata di prompt &
skor kata kunci Shorts (langkah 1 SPEC-grafis) · **v0.9.6** config `graphics` + skema `graphic` + konversi
`onscreen_text` (langkah 2; belum ada render) · **v0.9.7** jadwal grafis: waktu dari `trigger_word` + aturan durasi,
kepadatan, tabrakan → `graphics_plan.json` (langkah 3) · **v0.9.8** render grafis fase 1 (big_number, counter,
from_to, box, pop_text) + klip di V2 XML + cek angka grafis = angka VO (langkah 4) · **v0.9.9** bagian "Grafis"
di laporan.html: tabel jadwal + pratinjau PNG (langkah 5) · **v0.9.10** usulan grafis oleh AI (langkah 6) · **v0.9.11** `tests.json` + `data_ref` (langkah 7) · **v0.9.12** fase 2 bagian 1: `chapter` + `title_card`,
`spec_card` (langkah 8a) · **v0.9.13** fase 2 lengkap: `compare_labels`, `bar_chart`, `highlight`,
`source_card` (langkah 8b) · **v0.9.14** fase 3: `battery_hud` + `line_chart` · **v0.9.15** `shot_type` di katalog (langkah 9, opsi) · **v0.9.16** transisi video dari aset Envato (tahap 1) · **v0.9.17** SFX transisi (tahap 2) · **v0.9.18** SFX grafis + nada & energi VO (tahap 3). · **v0.9.19** subfolder SFX gabungan (`popclicktick` = pop + click + tick). · **v0.9.20** frekuensi transisi (`transitions.frequency`, `max_ratio`) + opsi grafis/transisi/SFX di aplikasi browser. · **v0.9.21** chatbot revisi tahap R1 (CLI `--revise`). · **v0.9.22** panel chat Revisi di aplikasi (R2). · **v0.9.23** revisi grafis + jawaban lebih kaya (R3). · **v0.9.24** larangan klip permanen + belajar dari revisi (R4). · **v0.9.25** chat revisi memilih shot pengganti dengan melihat thumbnail. · **v0.9.26** preview MP4 tanpa Premiere (P1, CLI `--preview`). · **v0.9.27** pemutar preview di aplikasi & laporan (P2). · **v0.9.28** preview otomatis (P3, `preview.auto`). · **v0.9.29** subtitle per kata Shorts (K1, `captions`). · **v0.9.30** judul kata kunci `keyword` (K2) + posisi/sudut dari B-roll + SFX per animasi. · **v0.9.31** animasi `scramble` ("A -> B") & `stack` ("A / B / C", SFX per kartu). · **v0.9.32** K4a: tipe `cta` (tombol Follow + kursor klik) + gema judul merah. · **v0.9.33** K4b: tipe `label` ("A vs B" → nama di atas tiap objek, posisi dari vision). · **v0.9.34** K4c: `photo_cards` (kartu foto bertumpuk) + `window` (gambar dalam bingkai jendela).

## Keputusan yang sudah disepakati
### Mode Shorts (storyboard)
- Aktif kalau ada storyboard (isian "Storyboard (Shorts)", auto-deteksi `storyboard*.json`, atau `--storyboard`).
  Tanpa itu: mode panjang persis seperti sebelumnya.
- Format: `format`, `sequence{width,height}`, `rules{shot_change_sec:[2,3], hook_sec:2}`,
  `storyboard[{id, vo_anchor, shot, must_have, onscreen_text}]`.
- Anchor: fuzzy match berurutan (threshold 0.78), angka kata=digit; anchor gagal → berhenti + tampilkan transkrip termirip.
- Beat 2–3 dtk tidak menyeberang baris; hook ≤ hook_sec, wajib momen [gerak]/[layar-nyala].
- "Ikuti tempo", contoh gaya & template mati di mode storyboard.
- must_have tanpa footage cocok → kosong + masuk `missing` (tanpa cadangan). 1 klip = 1 baris storyboard.
- **Pembagian klip global (v0.9.2):** skor tiap klip ke semua baris = urutan kandidat AI (1.0/0.8/0.6) +
  0.5 kalau `clip_rows` AI menunjuk baris itu + 0.5 × kecocokan kata kunci shot. Tahap 1: tiap baris dapat klip
  yang paling cocok untuknya ("home"). Tahap 2: baris tanpa klip ambil sisa (must_have, pilihan paling sedikit
  duluan); boleh pinjam klip utama baris lain HANYA kalau baris itu masih punya cadangan home. Prompt minta
  3 kandidat dari klip berbeda + `clip_rows`.
- Beat lanjutan: (1) angle lain → (2) perpanjang s/d 4 dtk (bukan hook) → (3) bagian lain klip sama (jeda ≥0,5 dtk)
  → (4) klip cadangan baris lain yang tidak terpakai → (5) kosong.
- XML: sequence 1080x1920, scale isi-penuh per klip, geser horizontal ke subjek. Marker: teks layar per baris + MISSING.
- **Rumus crop (v0.9.1):** `center.horiz = (0.5 − subject_x) × scale`, dibatasi agar tak ada garis hitam.
- Laporan: kotak "Footage yang belum ada" paling atas (+ catatan klip yang dipakai baris lain).

### Efek zoom pelan (v0.9.3)
- Config `zoom: {enabled, ratio, amount, direction, min_sec, seed}`; default mati. Klip dipilih acak (seed dari
  nama sequence, sebisa mungkin tidak berurutan). Keyframe Scale linear di awal & akhir potongan, `<when>` dalam
  **frame sumber** (in..out-1, seperti ekspor Premiere). Tidak pernah di bawah skala isi-penuh. Di Shorts Center
  ikut di-keyframe supaya subjek tetap di posisi crop.

## Belum terverifikasi di Premiere (tanya user)
- Crop B4 (P1081026.MOV 4K, subject_x 0,6) sejak v0.9.1.
- Klip HP portrait dengan tanda rotasi.
- Keyframe zoom: harus bergerak sepanjang potongan (kalau diam/lompat → posisi `<when>` perlu relatif ke in-point).

## Pekerjaan berikutnya
- **Fitur grafis = `docs/autocut-spec/SPEC-grafis-autocut.md`, ikuti urutan bagian 10.** Langkah 1 selesai (v0.9.5).
  Langkah 2 selesai (v0.9.6): config `graphics: {enabled, track, font_display, font_text, accent, ai_suggest}`
  (nama ikut spesifikasi), `graphic` divalidasi (error skema → berhenti), baris tanpa `graphic` dikonversi dari
  `onscreen_text`; `graphic` disimpan di beat pertama barisnya (beats.json) dan marker jadi `[tipe] teks`.
  Grafis mati → `graphic` diabaikan + warn, hasil identik.
  Langkah 3 selesai (v0.9.7): `trigger_word` dicari di token baris itu saja (normalisasi = anchor), mulai = kata
  pemicu − 2 frame, tidak ketemu → awal vo_anchor + warn. Aturan: Shorts (sequence vertikal) 2 dtk [1,5–3], maks 1
  grafis per 2 beat; panjang 4 dtk [3–5], 1 per 3 beat, `chapter`/`battery_hud` menetap. **Keputusan sendiri
  (spesifikasi tidak mengatur): graphic eksplisit menang atas hasil konversi `onscreen_text`, lalu yang lebih awal.**
  Tabrakan → geser ke akhir grafis lain; kalau mulai + durasi minimum melewati akhir baris → dibatalkan. Semua
  frame-aligned (`start_frame`/`end_frame`). Hasil di `graphics_plan.json` (juga yang dibatalkan + alasannya).
  Fixture itel: 4 dari 7 grafis lolos (kepadatan).
  Langkah 4 selesai (v0.9.8): **render pakai Chrome headless, bukan cairo** (pycairo tak terpasang); mesin dari
  prototipe branch lokal `wip/grafik-tahap-a` (kini tak dipakai lagi). from_to mulai 0,3 dtk sebelum kata pemicu
  (`to` tepat di kata pemicu). Pratinjau counter = angka akhir, from_to = frame ke-6 setelah `to`. Gagal render
  (tanpa Chrome) → warn, XML tetap dengan marker. `graphics_plan.json` punya `clip`, `file`, `png`, `angka_vo`.
  Teks panjang pindah baris dulu sebelum dikecilkan. Font Anton & Inter **sudah terpasang** di PC user.
  **Terverifikasi di Premiere (Shorts itel uji): klip grafis V2 transparan dan posisinya pas.**
  Langkah 5 selesai (v0.9.9): bagian "Grafis (n dari m dipakai)" di laporan Shorts, di atas tabel beat: pratinjau
  frame ke-6, baris, tipe/teks, waktu + frame, kata pemicu (+ saat diucapkan), status + catatan + cek angka VO.
  Langkah 6 selesai (v0.9.10): `graphics.ai_suggest` (default mati) → AI (`ai.planner`) mengusulkan graphic untuk
  baris TANPA `graphic` eksplisit. Kode menentukan kandidat dari pola VO (angka+satuan → big_number/counter di
  hook untuk jam/menit/persen, 2 angka satuan sama → from_to, kekurangannya/minusnya/sayangnya → box); AI hanya
  memilih dari kandidat + label/teks/kata pemicu/confidence (< 0,3 dibuang). **Angka selalu dari VO** (format
  Indonesia), label AI dibuang angkanya, kata pemicu AI dipakai hanya kalau ada di VO baris itu. Hanya tipe fase 1
  (compare_labels/bar_chart/chapter/source_card menyusul bersama render fase 2). Usulan tidak dirender:
  `storyboard.suggested.json` (field `_usulan` diabaikan validasi) + tabel di laporan dengan centang dan tombol
  unduh `storyboard.disetujui.json`. Mock provider: kandidat pertama, confidence 0,6.
  Langkah 7 selesai (v0.9.11): `data_ref: "tests.json#jalur.titik"` dicari di folder storyboard lalu folder VO
  (`grafis.lookup_ref`, `ref_dirs`), contoh `tests.example.json`. Nilai → `data` per tipe (`ref_to_data`): objek
  digabung, daftar → bars/lines/items, "37:16" → counter duration (jam desimal) / big_number "37:16" jam, angka →
  format Indonesia (10.000, 25,8). Field `data` di storyboard selalu menang. Setelah diresolusi divalidasi seperti
  data biasa; file/jalur tidak ada → error skema (berhenti). Laporan mencatat "data dari …".
  Langkah 8 dipecah. 8a selesai (v0.9.12): `chapter` = pil kiri bawah "Nama 4/7" (index/total otomatis dari
  urutan chapter), geser masuk 0,2 dtk, fade keluar 0,2 dtk; `title_card` = satu kata besar 1,5 dtk di atas
  gelap 40%, lalu pil masuk. Di sequence horizontal chapter MENETAP sampai chapter berikutnya/akhir VO, di track
  `graphics.track + 1` (V3). `spec_card` = panel hitam 60%, judul kecil abu + maks 2 baris Anton, fade 0,15 dtk,
  default posisi bawah di video panjang. Template boleh punya `place()` sendiri (`_base.html`).
  Tes regresi `phase2_check`: storyboard itel diubah ke 1920x1080. **Terverifikasi di Premiere: chapter V3 + spec_card.**
  8b selesai (v0.9.13): `compare_labels` (nilai Anton di x tiap item, zona atas, highlight oranye, dikecilkan
  sampai tak bertumpuk), `bar_chart` (panel 70%, batang tumbuh 0,4 dtk berselang 0,05, oranye vs #7A7A7A,
  `higher_is_better: false` → "lebih kecil lebih baik", data_ref daftar → bars), `highlight` (seluruh frame:
  gelap di luar lingkaran, lingkaran 4 px tergambar 0,25 dtk, r relatif sisi pendek, label di bawah/atas),
  `source_card` (gambar dicari di folder storyboard/VO → `image_path`, zoom 1→1,08 sepanjang durasi = semua
  frame dirender, stabilo 35%, stamp). Validasi data tiap tipe. Template bisa `window.__ready_p` (tunggu gambar).
  `fit()` juga mengukur scrollWidth. Tes `phase2b_check` (render langsung). Belum dicek di Premiere: 8b.
  Usulan AI untuk tipe fase 2 belum ada.
  Fase 3 selesai (v0.9.14): `battery_hud` (bar atas: ikon, aktivitas, timer kumulatif, meter hijau/kuning/merah
  + persen) dan `line_chart` (grafik drain, sumbu X = aktivitas, satu garis per perangkat, warna aksen dulu).
  Keduanya wajib `log` (`data.log` atau `data_ref` daftar, mis. `tests.json#battery.log`): `[{activity,
  elapsed_sec, at_sec?, percent: angka | {perangkat: angka}}]`, divalidasi (naik berurutan, 0–100, perangkat
  konsisten); `at_sec` = kapan entri tampil relatif awal klip HUD; `data.device` memilih perangkat HUD. HUD
  render hanya frame yang berubah (`changes` dari `setup()`). Video panjang: `battery_hud` menetap sampai akhir
  barisnya di track sendiri — chapter V3, battery_hud V4 (V3 kalau tak ada chapter). Kode template & tes unit
  (`tests/test_battery_hud.py`, `tests/test_line_chart.py`) dibuat di luar sesi utama, dirapikan + `phase3_check`.
  Belum dicek di Premiere: 8b & fase 3.
  Langkah 9 selesai (v0.9.15): `index.shot_type` (default mati). Klip tanpa `shot_type` diklasifikasi saat index
  (klip lama tidak di-caption ulang). Hanya mode Shorts yang memakai: katalog `# C1 | … | tipe: x`, skor
  pembagian klip +0,5 kalau tipe klip ada di `wanted(shot)`, MISSING menambah "jenis shot belum ada di katalog"
  + field `shot_type`. planner.py tidak disentuh. Tes `shot_type_check` (on vs off).
  **Seluruh urutan SPEC-grafis bagian 10 selesai.** Sisa: usulan AI tipe fase 2/3, opsi grafis & shot_type di UI
  aplikasi browser, sumber grafis mode panjang (`grafik.json`, menunggu keputusan user).
  - Catatan: file uji regresi memakai VO senyap (anullsrc) + footage sintetis; sinkron suara dicek di proyek asli.
  - Usulan ke user (menunggu keputusan): mode panjang pakai `grafik.json` (spesifikasi hanya punya storyboard);
    `shot_type` (bagian 7) di balik opsi default mati.
  - Selera user: lebih suka **typography** daripada diagram. Paket pertama: spec besar (`big_number`/`counter`),
    judul bagian (`chapter` + `title_card`), kata kunci (`pop_text`); lalu subtitle kinetik untuk Shorts
    (tipe baru, belum ada di spesifikasi).
  - Fixture Short #3 (Redmi charging) belum ada di `tests/fixtures/`, minta storyboard + transkrip ke user.
- **Transisi + SFX (permintaan user setelah SPEC-grafis), 3 tahap.** Aset user:
  `D:\Video 2026\1 Template Utama Full Review\Aset\transisi\{glitch 33, shape 20, light_leaks 15, film_burn 9,
  fluid_liquid 6, futuristic_leak 5}` (semua ber-alpha: ProRes 4444 / qtrle / PNG; film_burn tidak pernah menutup
  penuh = aksen) dan `Aset\sfx\` (whoosh 3 + pack meme "230 mixed sound effcts" = berisiko Content ID, JANGAN
  dipakai otomatis; usulan subfolder glitch/riser/impact/pop/click/tick/shutter, user belum mengisi).
  User minta pilihan **tidak acak**: cocok dengan animasi + ekspresi/nada VO.
  Tahap 1 selesai (v0.9.16): `transitions: {enabled, folder, min_gap (Shorts 4 / panjang 12), pause_sec 0.35,
  target_sec (1,0 / 1,5), categories{hook, section, contrast, tech, default}}`. Titik potong = tengah rentang
  tutupan ≥97% (atau puncak). Shorts: batas baris storyboard, baris setelah hook → glitch, field `transition`
  di storyboard (jenis / nama file / false) menang. Panjang: cut di akhir kalimat atau jeda VO. Tidak di jendela
  grafis yang tampil, tidak bertumpuk. Kategori sama tidak berurutan; file: muat jendela, paling jarang dipakai,
  durasi dekat target, nama. XML: track baru paling atas, scale isi-penuh. `transitions_plan.json` + bagian
  "Transisi" di laporan. Dicoba dengan 88 aset asli (pratinjau komposit: layar tertutup tepat di potongan).
  **Belum dicek di Premiere: transisi (qtrle/PNG alpha, scale), review dengan footage asli diminta user.**
  Tahap 2 selesai (v0.9.17): `sfx: {enabled, folder, level_db -12, transitions{jenis transisi: [subfolder SFX]}}`
  (glitch→glitch/whoosh, shape→impact/whoosh, light_leaks & futuristic→riser/whoosh, film_burn→shutter/whoosh,
  "*"→whoosh). File: jenis sesuai urutan peta, bentuk cocok jendela transisi (sebelum puncak ≈ bagian transisi
  sebelum potongan), paling jarang dipakai, nama. Puncak SFX = titik potong. Volume = puncak file → level_db.
  XML: track audio setelah VO (A2.., tanpa tumpang tindih), Audio Levels. Laporan: kolom SFX.
  Dengan aset asli sekarang hanya whoosh (3 file). **Belum dicek di Premiere: Audio Levels dari XML.**
  Tahap 3 selesai (v0.9.18): `sfx.graphics{tipe grafis: [subfolder]}` (pop_text→pop/click, big_number→pop/impact,
  counter→tick/pop, from_to→swipe/whoosh/pop, box/spec_card/compare→click/pop, bar_chart & line_chart→riser/click,
  highlight→draw/ding/click, chapter→impact/whoosh, source_card→shutter/click, battery_hud tanpa bunyi), puncak di
  momen kunci animasi (`sfx.KEY`, mis. pop +0,1, highlight +0,25, bar_chart +0,4 dtk), `level_db_graphics` -15.
  Nada VO: 1 panggilan AI teks (`ai.planner`, TASK:VO_TONE, `sfx.tone` default true saat sfx menyala) untuk
  semua titik (transisi: VO −2..+3 dtk, grafis: baris storyboardnya) → antusias/kagum/netral/serius/kecewa/lucu;
  `sfx.tone_folders` (kecewa→`kecewa\`, lucu→`lucu\`, kagum→`kagum\`) didahulukan kalau folder ada; volume
  `TONE_DB` (antusias +2 … netral −2). Energi VO: RMS VO ±0,5 dtk vs median (−3..+2 dB). `sfx_plan.json` +
  bagian "Sound effect" di laporan. Grafis hanya ada di mode Shorts (storyboard). Aset asli user: baru whoosh,
  user lalu menambah `sfx\popclicktick\` (8 Bubble_button 0,2–0,3 dtk + 2 rangkaian pop/click): v0.9.19 membuat
  subfolder yang NAMANYA MENGANDUNG nama jenis ikut melayani jenis itu (`sfx.kinds_of`).
  **Dicek di Premiere (file uji `projects/uji_premiere/out/Tes short.xml`): grafis V2, transisi V3, SFX A2 muncul
  semua, volume SFX (Audio Levels) terbaca, transisi transparan & menutup penuh (scale Shorts), bunyi sinkron.**
  Belum dicoba di proyek asli (footage + VO asli, nada VO dari Classai).
  v0.9.20: `transitions.frequency` jarang | sedang (default = perilaku lama) | sering | setiap_cut (`transisi.FREQ`:
  min_gap Shorts 8/4/2,5/0, panjang 30/12/6/0; target durasi makin pendek). sering/setiap_cut juga memakai cut DI
  DALAM baris Shorts / di tengah kalimat (batas baris & akhir kalimat didahulukan; aturan hook/chapter/`transition`
  storyboard hanya di batas baris; alasan "…, cut dalam baris"). `max_ratio` (0–1) = batas jumlah transisi terhadap
  jumlah cut (transisi eksplisit storyboard tetap dipasang). `min_gap`/`target_sec` di config menang atas preset.
  Aplikasi browser (bagian 3): centang Grafis, Transisi (frekuensi + batas %) + folder, Sound effect + folder.
  Tes `frequency_check` (uji: short 2/3/5/5, panjang 1/2/4/14 dari 14 cut).
- **Chatbot revisi** (permintaan user, rancangan `docs/RANCANGAN-chatbot-revisi.md`, disetujui dengan semua saran:
  rujukan waktu + klik thumbnail, selalu konfirmasi, model = `ai.planner` (Sonnet), versi di `out/revisi/revN/`).
  R1 selesai (v0.9.21): proses biasa menulis `autocut_state.json` (shot + zoom/crop, klip, beat, grafis+SFX,
  transisi+aset+SFX, config tanpa API key, kunci, larangan klip). Revisi TIDAK index/transkrip/pilih shot ulang;
  `rebuild` dari status tanpa perubahan = XML IDENTIK (dites Shorts & panjang). Operasi: replace_shot (kode cari di
  katalog index cache: kata kunci + padanan + shot_type + kelayakan, klip terpakai −0,4), shift_shot, ban_clip,
  lock_shot, zoom, remove/add/change_transition (cut terdekat ±1,5 dtk, harus muat tanpa bertumpuk, `locked`),
  transition_frequency (lebih_jarang/lebih_sering relatif; yang locked dipertahankan), sfx_gain/remove_sfx/change_sfx,
  answer, cannot. Grafis/teks layar → R3. Shot baru di Shorts: posisi subjek dihitung ulang (vision, cache).
  `export(..., zooms=)` & `write_report(..., note=)` (default = perilaku lama). Mock TASK:REVISE = aturan kata kunci.
  R2 selesai (v0.9.22): tombol "💬 Revisi" (kartu Jalankan + kotak hasil) membuka jendela Revisi: strip shot
  (thumbnail lewat `/api/thumb`, hanya jpg/png di `_autocut_index` atau folder hasil; chip baris/klip/grafis/
  transisi diklik → rujukan masuk ke kotak chat), chat dari `revisi/chat.json`, usulan menunggu + Terapkan/Batal,
  pilihan versi + "Pakai versi ini lagi" (`--revert N` = versi baru berisi revN), Laporan/Folder. API:
  `GET /api/revisi` (`revisi.info`), `POST /api/revisi/{propose,apply,revert,cancel}`; propose/apply/revert jalan
  lewat JOB yang sama (log + Stop). Proses AutoCut biasa memindahkan `revisi/` lama ke `revisi_lama_<waktu>`.
  R3 selesai (v0.9.23): operasi grafis (Shorts saja): `edit_graphic {row, type?, data}` (data digabung kalau tipe
  sama, divalidasi `grafis.validate`, `text` lama hasil konversi onscreen_text dibuang saat big_number/counter
  diubah; angka dicek ke VO baris → peringatan, tetap diterapkan), `remove_graphic`, `add_graphic` (tanpa data =
  tampilkan lagi yang dibatalkan, waktu asli / trigger_word / at), `move_graphic {trigger_word|at|by_sec, dur}`.
  Waktu: tidak boleh menabrak grafis lain yang tampil (error, bukan geser); aturan kepadatan TIDAK berlaku untuk
  permintaan user. Hanya grafis yang isinya/panjangnya berubah dirender ulang ke `revN/graphics/<baris>_<tipe>.mov`;
  geser saja = file sama, SFX grafis dihitung ulang. Konteks AI kini memuat alasan/kelayakan shot, MISSING, status
  + catatan + data semua grafis (termasuk yang tidak tampil), alasan & nada transisi. Panel: chip grafis yang tidak
  tampil dicoret (title = alasan).
  R4 selesai (v0.9.24): `ban_clip {scope: "selamanya"}` (hanya kalau user bilang selamanya / di semua video) →
  `style_library/clip_blocklist.json` (kunci = path ternormalisasi); `filter_blocked` membuang klip itu dari index
  tiap proses AutoCut (daftar kosong = tidak ada perubahan) dan dari katalog revisi; dikelola di panel ("hapus
  larangan"). Config `revisi.learn` (default mati, centang "🧠 Ingat revisi" di panel): klip yang diganti lewat chat
  → koreksi `learned.json` `corrections["revisi:<sequence>"]` (format sama dengan koreksi editan; dipakai planner
  video panjang lewat StyleGuide, planner.py tidak diubah; Shorts tidak memakai koreksi), volume SFX "all" &
  frekuensi transisi → `revisi_prefs.json`; pola ≥2× arah sama → saran di chat "Ya, jadikan default" (menulis
  `sfx.level_db/level_db_graphics` atau `transitions.frequency` ke config) / "Abaikan" (pola dihapus). Efek samping
  (larangan, belajar) hanya saat Terapkan, bukan saat usulan. Tes `learn_check` + revisi_check memakai
  style_library terpisah. **Seluruh tahap chatbot revisi (R1–R4) selesai.**
  v0.9.25 (keluhan user: "#1 dus hitam" malah dapat klip aplikasi kamera/gaming): replace_shot tanpa klip →
  `resolve_picks` saat usulan: kode menyaring ±16 kandidat (`_scored` dengan bobot IDF kata dari katalog,
  penalti klip terpakai 0,15, maks 8 klip × 3 momen berjauhan ≥6 dtk, TERMASUK bagian lain klip yang sedang
  dipakai), lalu AI `ai.planner` (TASK:PICK_SHOT) melihat thumbnail → pick/0 + why + confidence (<0,35 = tidak
  ditemukan → tanpa versi baru). Op jadi tetap (`clip`, `at_t`, `why`, `thumb`) supaya Terapkan = usulan.
  Momen yang diganti dicatat per shot `rejected: [[klip, detik]]` (dikecualikan ±durasi+2 dtk, bukan seluruh
  klip). 5 riwayat chat terakhir masuk prompt TASK:REVISE; `want` konkret + sinonim, `avoid`. Panel: thumbnail
  klip pengganti di chat. `revisi.vision: false` = cara lama (kata kunci). Render ulang grafis: Chrome dicoba 2×,
  gagal → marker + peringatan (tidak crash). Dicek di proyek POCO X8: C1 detik 100.3 (dus hitam, conf 0,99).
  **Belum dicek di Premiere: XML revisi (nama sequence `<seq> revN`).**
- **Preview tanpa Premiere** (rancangan `docs/RANCANGAN-preview.md`, disetujui: 540p, tombol manual, cap
  "PREVIEW revN"). P1 selesai (v0.9.26): `autocut_lib/preview.py` + `--preview` (terbaru) / `--preview N`.
  Hasil `<output>/preview.mp4` (rev1) atau `revisi/revN/preview.mp4`; XML/laporan tidak berubah. Config
  `preview: {height 540, gpu_decode true, label true}` (tanpa efek kalau tidak dipanggil). NVENC di PC user
  menolak (driver) → encode libx264 ultrafast, decode CUDA (fallback CPU). Diukur di POCO X8 (34 shot 6K, 80 dtk):
  45 dtk pertama, 2 dtk dari cache. Tes `preview_check`.
  P2 selesai (v0.9.27): `POST /api/preview {rev}` (JOB `--preview N`), `GET /api/video?p=` (HANYA file bernama
  preview.mp4 di dalam folder hasil, dukungan Range/206 untuk seek), `versions[].preview` di `/api/revisi`.
  Jendela Revisi: tombol "▶ Preview"/"▶ Buat preview" (versi terpilih), pemutar di atas chat (Shorts lebih tinggi),
  klik thumbnail shot = lompat + putar, shot yang sedang diputar ditandai di strip, "📍 Rujuk waktu ini" →
  "detik 12.4" di kotak chat, ↻ buat ulang, Sembunyikan; tombol "▶ Preview revN" di balasan chat; tombol
  "▶ Preview" di kotak hasil. `laporan.html` di folder yang sama mendapat `<video src="preview.mp4">` di bawah
  judul (penanda `<!--autocut-preview-->`, ditulis ulang, tidak dobel).
  P3 selesai (v0.9.28): `preview.auto` (default mati; centang "Preview otomatis" di jendela Revisi →
  `POST /api/preview/auto`) → `preview.auto_after` setelah proses AutoCut biasa (rev1), Terapkan revisi, dan
  `--revert`; gagal = peringatan saja. Log "Preview : …". Panel: setelah JOB selesai dengan versi BARU, pemutar
  langsung memuat versi terbaru (pertanyaan/usulan tanpa versi baru tidak membuka pemutar).
  **Seluruh tahap preview (P1–P3) selesai.**
- **Motion graphic gaya Shorts referensi** (rancangan `docs/RANCANGAN-kinetik.md`: hasil analisis video contoh,
  subtitle per kata + judul kata kunci kuning beranimasi + SFX pendek di frame muncul). Pertanyaan font/warna
  belum dijawab user → default: font_text (Inter 900) putih + outline gelap, aksen graphics untuk angka di hook.
  K1 selesai (v0.9.29): `captions: {enabled, style word|phrase, y 0.56, size 0.032, font, color, hook,
  hide_during_graphics, replace, srt}` (default mati), hanya Mode Shorts; centang "Subtitle per kata" di aplikasi.
  Revisi grafis TIDAK menghitung ulang subtitle (subtitle dari proses awal dipakai apa adanya).
  **Belum dicek di Premiere: track subtitle.**
  K2 selesai (v0.9.30): lihat `docs/RANCANGAN-kinetik.md` bagian "Dikerjakan". Config `graphics.onscreen_style`
  (classic | keyword), `keyword_auto_place`, `font_keyword` (Archivo Black, fallback Arial Black), `keyword_color`
  #FFE81A, `danger_color` #E8262B — semua default = perilaku lama. Subtitle tetap tampil hanya saat judul di atas.
  SFX: `keyword` / `keyword:<anim>` / `keyword:danger` di `sfx.graphics`, `sfx.key_offset()` dipakai juga di revisi.
  Kepadatan Shorts (1 per 2 beat) belum diubah.
  v0.9.31: anim `scramble` (`from`) & `stack` (`items`, `step`), SFX stack 1 per kartu lewat `sfx.repeat`/`expand`.
  v0.9.32 (K4a): tipe `cta` + `graphics.cta_handle`, gema `graphics.danger_echo` (default mati), UI aplikasi.
  v0.9.33 (K4b): tipe `label` + `kwplace.place_labels` (cache `label_layout.json`, ikut centang posisi ikut B-roll).
  v0.9.34 (K4c): `photo_cards` (images/folder, `card_step`, SFX per kartu) + `window` (image + title).
  **Seluruh rancangan kinetik K1–K4 selesai.** Belum dicek di Premiere: semua grafis K1–K4.
- Teks layar otomatis: render video transparan (ProRes 4444/PNG alpha) di track atas + ekspor SRT; usulan field
  `text_style`: "pop" (oranye #FF8A3D, outline gelap, font Anton, membesar 0,2 dtk) | "counter" | "box".
  **Diperluas jadi fitur grafis: lihat `docs/autocut-spec/SPEC-grafis-autocut.md`** (field `graphic`, tipe grafis,
  aturan gaya, urutan kerja di bagian 10, gambar referensi di `docs/autocut-spec/refs/`).
- Daftar "klip jangan dipakai": selesai lewat chat revisi (v0.9.24, larangan permanen).
- **Tahap 2 = panel UXP di Premiere** (API Premiere 27: clone sequence/track item, insert MOGRT, set teks MOGRT,
  transisi, keyframe) untuk lower third, light leak, watermark dari sequence template user. Pola project user:
  V2 lower third "1-Line Basic Title 1 - Up", V3/V4 graphic flash 0,1–0,7 dtk di cut intro, V5/V7 "Generated Light
  Leak" 1–5 di pergantian bagian, V6 watermark @gwigwicom; tanpa transisi video bawaan. Pertanyaan terbuka:
  .prproj template, teks lower third ditulis AI atau kosong, zoom punch-in statis atau beranimasi.

## Bahan tes Shorts
`tests/fixtures/storyboard-itel-a300plus-layar-belakang.json` + transkrip VO itel (dibuat oleh `tests/regresi.py`;
Whisper menulis "itel" jadi "Airtel", anchor tetap cocok). Footage sintetis: tanpa shot S6 (outdoor) → S6 harus MISSING.
