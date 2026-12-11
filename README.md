# AutoCut VO → Premiere Pro (Tahap 1)

Tool ini menyusun **rough cut B-roll otomatis** dari voice over:
VO ditranskrip → dipecah per kalimat/shot → footage dianalisis AI → tiap kalimat dicocokkan ke B-roll yang paling pas → hasilnya file **XML** yang tinggal di-import ke Premiere.

## Install (sekali saja)

1. Install **Python 3.10+** dari python.org. Saat install, **centang "Add python.exe to PATH"**.
2. Ekstrak folder `autocut` ini, misalnya ke `D:\Tools\autocut`.
3. Double-click **`install.bat`**. Script ini menginstall paket Python dan FFmpeg (lewat winget).
   - Kalau FFmpeg gagal terinstall: download dari gyan.dev, lalu taruh `ffmpeg.exe` dan `ffprobe.exe` di `autocut\bin\`.
4. Buat API key untuk AI yang dipakai (default: Claude):
   - Claude: console.anthropic.com → API Keys
   - OpenAI: platform.openai.com → API keys
   - Gemini: aistudio.google.com → Get API key

## Pemakaian (aplikasi)

Double-click **`AutoCut.vbs`**. Browser akan terbuka dengan halaman AutoCut (alamatnya http://127.0.0.1:8765),
tanpa jendela hitam. Isi form-nya (tombol **Pilih…** untuk memilih file/folder), pilih format horizontal/vertikal
dan resolusi, lalu klik **Buat Sequence**.

- Keluar: tombol **⏻ Keluar** di kanan atas. Kalau lupa, server mati sendiri ±15 menit setelah semua tab AutoCut
  ditutup (tidak pernah saat proses masih berjalan).
- Klik AutoCut.vbs lagi saat AutoCut sudah berjalan = hanya membuka tab baru. Kalau yang berjalan versi lama
  (setelah update), versi lama ditutup otomatis lalu versi baru dijalankan.
- Pesan & error tersimpan di `autocut_app.log`. Kalau AutoCut tidak mau terbuka, jalankan **`AutoCut.bat`**
  (cara lama, dengan jendela hitam) untuk melihat pesan errornya.
- Shortcut di Desktop: klik kanan AutoCut.vbs → Send to → Desktop (create shortcut).

## Pemakaian lewat config.yaml (cara lama, masih bisa)

1. Buka **`config.yaml`** dengan Notepad, lalu isi:
   - `vo`: file VO dari ElevenLabs (mp3/wav)
   - `script`: naskah .txt (opsional, tapi **disarankan**; 1 baris = 1 bagian, jadi kamu bisa mengatur sendiri titik cut-nya)
   - `footage_dir`: folder B-roll
   - `api_keys`: tempel API key
2. Double-click **`run.bat`**.
3. Setelah selesai, buka `laporan.html` di folder output. Isinya daftar tiap shot: teks VO, thumbnail, dan klip yang dipilih.
4. Di Premiere: **File → Import →** pilih file `.xml` di folder output. Sequence baru muncul di Project panel:
   - V1: B-roll yang sudah dipotong sesuai VO
   - A1: VO
   - Marker: teks VO di tiap titik cut

Kalau Premiere menampilkan dialog "Link Media", arahkan ke folder footage.

### Tips

- **Footage yang sudah pernah dianalisis tidak dianalisis ulang** (disimpan di `footage\_autocut_index`). Kalau kamu menambah klip baru, cuma klip baru itu yang dikirim ke AI.
- Nama file footage yang deskriptif (`closeup_kamera.mp4`) ikut membantu AI.
- Shot terlalu cepat atau terlalu lama? Atur `min_shot` / `max_shot`.
- Mau mengganti AI tanpa menganalisis ulang semua footage? Ubah `ai.planner` saja.
- Paksa analisis ulang semua footage: `run.bat config.yaml --reindex`
- Proyek lain: salin `config.yaml` menjadi `proyekB.yaml`, lalu drag file itu ke `run.bat`.
- Uji coba gratis tanpa AI: set kedua provider ke `mock` (hasilnya acak, cuma untuk mengecek alurnya).

### AI lokal (gratis) dengan Ollama

1. Install Ollama (ollama.com), lalu jalankan di cmd: `ollama pull qwen2.5vl:7b`
2. Di config: `caption: {provider: ollama, model: qwen2.5vl:7b}`
3. Perlu GPU NVIDIA dengan VRAM 8 GB atau lebih supaya cukup cepat. Planner sebaiknya tetap pakai AI cloud (Claude/GPT) karena model lokal kurang pintar untuk tugas memilih shot.

## File output

| File | Isi |
|---|---|
| `<nama sequence>.xml` | Timeline untuk di-import ke Premiere |
| `laporan.html` | Review visual tiap shot |
| `transcript.json` | Transkrip VO per kata |
| `beats.json` | Pembagian shot |
| `plan.json` | Detail klip dan in/out tiap shot |


## Efek zoom pelan — v0.9.3

Bagian **Sequence → Efek zoom pelan**: centang **Aktif**, pilih berapa banyak klip (±20/30/50%/semua),
besarnya (5/8/12%) dan arah (acak, in saja, out saja). Klip dipilih acak (sebisa mungkin tidak berurutan,
potongan < 1 dtk dilewati); acakannya tetap sama untuk nama sequence yang sama (ganti `zoom.seed` di config
untuk acakan lain). Di XML jadi keyframe Scale linear di awal dan akhir potongan (Effect Controls → Motion),
mulai dari ukuran isi-penuh ke atas, jadi tidak ada garis hitam. Di mode Shorts, Center ikut di-keyframe
supaya subjek tetap di posisi crop. Laporan menandai shot dengan "zoom in pelan" / "zoom out pelan".
Opsi ini mati secara default.

## Router pihak ketiga (mis. Classai) — v0.9.2

Di aplikasi, bagian **5. API key**: isi key router di kolom **Anthropic (Claude)** dan
**Base URL Claude** = `https://router.classai.id` (atau klik preset AI **Classai Router**, model
`claude-haiku-5.5` + `claude-sonnet-5.5`). Kosongkan Base URL untuk kembali ke API Anthropic resmi.
Tersedia juga **Base URL OpenAI** untuk router berformat OpenAI.

Klik **🔌 Tes koneksi AI** (atau jalankan `Tes AI.bat`) sebelum dipakai. Tes ini:
1. mengirim soal hitung ke AI pemilih shot (teks),
2. mengirim gambar uji dua warna acak ke AI analisis footage; jawaban warnanya harus benar,
   kalau tidak berarti router/model tidak benar-benar menerima gambar dan TIDAK boleh dipakai untuk analisis footage,
3. meminta deskripsi 1 frame footage asli (cek dengan mata sendiri).

Mau campur (analisis footage ke API resmi, pemilih shot ke router)? Di config.yaml tambahkan `base_url`
dan `api_key` per AI, contoh:
`planner: {provider: anthropic, model: claude-sonnet-5.5, base_url: "https://router.classai.id", api_key: "sk_live_…"}`

Batas Classai: 60 request/menit per key. Kalau kena limit (429), AutoCut menunggu sesuai `Retry-After`
lalu mencoba lagi otomatis; kalau sering terjadi, turunkan "Analisis paralel" ke 2.

## Mode Shorts (storyboard) — v0.9.0

Isi **Storyboard (Shorts)** di bagian Proyek (atau taruh `storyboard*.json` di folder proyek, terdeteksi otomatis
lewat "Isi otomatis"/"Video baru"). Tanpa storyboard, AutoCut berjalan seperti mode video panjang biasa.
Lewat command line: `python autocut.py -c config.yaml --storyboard storyboard.json`.

Format `storyboard.json`:
```json
{
  "format": "short_vertical",
  "sequence": {"width": 1080, "height": 1920},
  "rules": {"shot_change_sec": [2, 3], "hook_sec": 2},
  "storyboard": [
    {"id": "S1", "vo_anchor": "HP dua jutaan", "shot": "…", "must_have": true, "onscreen_text": "HP Rp2 JUTA"}
  ]
}
```

- `vo_anchor` dicocokkan ke transkrip (huruf besar/kecil & tanda baca diabaikan, angka kata = digit:
  "dua jutaan" = "2 jutaan", "A tiga ratus plus" = "A300+", "seratus watt" = "100W"). Anchor yang tidak ketemu
  -> proses berhenti dan menampilkan potongan transkrip yang paling mirip. Urutan anchor harus sesuai VO.
- Klip dipilih berdasarkan `shot` storyboard. Hook (detik 0–hook_sec) wajib bergerak / layar menyala.
- `must_have: true` tanpa footage yang cocok -> dibiarkan kosong + masuk daftar "Footage yang belum ada"
  (tidak diganti klip mirip, dan klip dari baris storyboard lain tidak boleh dipakai).
- **Pembagian klip global (v0.9.2):** sebelum memilih per beat, tiap klip dinilai kecocokannya ke SEMUA baris
  (urutan kandidat AI + "clip_rows" dari AI + kata kunci shot). Tiap baris dapat klip yang paling cocok
  untuknya dulu; baris tanpa klip seperti itu mengambil sisa (must_have dengan pilihan paling sedikit duluan)
  dan hanya boleh meminjam klip utama baris lain kalau baris itu masih punya cadangan sendiri.
  Contoh: klip lagu diputar + cover album tetap untuk baris musik walaupun bisa dipakai untuk hook.
  Log & laporan menampilkan skor pembagian ("Pembagian klip: …") dan, di daftar footage yang belum ada,
  klip mana yang sebenarnya cocok tapi dipakai baris lain.
- Baris lebih panjang dari 3 dtk: angle lain -> perpanjang shot s/d 4 dtk -> bagian lain klip yang sama
  (tidak tumpang tindih) -> klip cadangan baris lain yang tidak terpakai -> baru kosong ("1 angle lain").
- XML: sequence 1080x1920, klip di-scale isi penuh dan digeser ke posisi subjek (dihitung AI hanya untuk
  shot terpilih, di-cache). Marker: teks layar per baris storyboard + marker "MISSING" di bagian kosong.
- Di mode storyboard: tempo video lama, contoh gaya & template dimatikan; kelayakan footage & pengutamaan
  footage vertikal tetap dipakai.

## Ide versi berikutnya
- Daftar "klip jangan dipakai" (blacklist klip/rentang) yang ikut dipakai di semua mode.
- Panel AutoCut di dalam Premiere: MOGRT lower third, light leak, watermark dari template sendiri.
