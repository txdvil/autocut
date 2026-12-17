# Rancangan: Preview video tanpa Premiere

Status: disetujui (540p, tombol manual, cap PREVIEW). **P1 selesai (v0.9.26)**: `autocut_lib/preview.py` + `--preview`. **P2 selesai (v0.9.27)**: pemutar di aplikasi + laporan. **P3 selesai (v0.9.28)**: `preview.auto`.

## Masalah
Untuk melihat hasil AutoCut (dan setiap versi revisi), XML harus diimpor ke Premiere. Itu lambat,
apalagi saat bolak-balik revisi lewat chat ("ganti shot #1" → impor lagi → cek → chat lagi).

## Ide
AutoCut sudah punya semua bahan di `autocut_state.json`: tiap shot (file, detik masuk/keluar, posisi di
timeline, scale/crop, zoom), VO, grafis (`.mov` alpha), transisi (`.mov` alpha), dan SFX (file, waktu, volume).
FFmpeg bisa merakitnya jadi **MP4 preview resolusi rendah** yang langsung diputar di aplikasi browser.

Preview = **perkiraan**, bukan pengganti Premiere: tujuannya mengecek pilihan shot, urutan, timing grafis,
transisi, dan SFX. Warna, kualitas gambar, dan efek bawaan Premiere tetap dicek di Premiere.

## Cara kerja
1. **Per shot → potongan kecil (cache).** Tiap shot dirender ke `preview/_cache/<hash>.mp4` (540p, tanpa
   suara). Hash = file + detik masuk/keluar + crop + zoom + ukuran. Rumus scale/crop/zoom **sama** dengan
   yang dipakai XML (diambil dari `export_xml.py`, bukan ditulis ulang) supaya framing di preview = framing
   di Premiere.
2. **Gabung** semua potongan sesuai timeline (celah/MISSING = layar hitam bertuliskan "MISSING S6 …").
3. **Tumpuk** grafis dan transisi (`overlay`, alpha) di waktunya.
4. **Audio**: VO + SFX dengan volume dari status (`gain_db`), digabung (`amix`).
5. Hasil: `preview.mp4` di folder hasil (rev1) atau `revisi/revN/preview.mp4`.

**Revisi jadi cepat**: versi baru hanya merender shot yang berubah. Shot lain diambil dari cache.

## Kecepatan (diukur di PC kamu, 16-12-2026)
| Footage | 1 shot 2 dtk → 540p |
|---|---|
| Lumix 6K HEVC, decode GPU (CUDA) | 0,96 dtk |
| Lumix 6K HEVC, decode CPU | 3,2 dtk |
| DJI 4K HEVC, decode GPU | 0,34 dtk |

Perkiraan: video POCO X8 (34 shot, 80 dtk) **±40 dtk** pertama kali; video 10 menit (±250 shot) **±4–5 menit**
pertama kali; setelah revisi 1 shot **±10–20 dtk** (gabung ulang + audio).
Catatan: encoder GPU (NVENC) di PC kamu menolak dipakai (driver), jadi encode pakai CPU (`libx264 ultrafast`);
decode tetap GPU, dan otomatis pindah ke CPU kalau CUDA gagal.

## Di aplikasi
- Tombol **▶ Preview** di kotak hasil dan di jendela Revisi.
- Jendela Revisi: pemutar video di atas chat. **Klik thumbnail shot = lompat ke shot itu**; waktu pemutar
  tampil seperti rujukan chat ("detik 12.4"), dan tombol "rujuk waktu ini" memasukkannya ke kotak chat.
- Ganti versi di pilihan versi → preview versi itu (kalau belum ada: tombol "Buat preview").
- Laporan HTML: kalau `preview.mp4` ada, diputar di bagian atas laporan.

## Yang TIDAK sama persis dengan Premiere
- Kualitas 540p, warna tanpa koreksi, tanpa LUT/efek di sequence template Premiere.
- Zoom pelan: keyframe yang sama, tapi interpolasi FFmpeg bisa beda sedikit.
- Klip HP portrait dengan tanda rotasi: diputar sesuai metadata (yang belum terverifikasi di Premiere justru
  bisa terlihat di preview duluan).

## Config (default mati, sesuai aturan)
```yaml
preview:
  auto: false        # true = buat preview otomatis setiap selesai proses/revisi
  height: 540        # 360 = lebih cepat; Shorts → 540x960
  gpu_decode: true   # CUDA; gagal → CPU
```
Tanpa `auto`, preview hanya dibuat saat tombol diklik: hasil XML/laporan tidak berubah sama sekali.

## Tahap
- **P1**: modul `preview.py` + CLI `--preview` (rev terbaru atau `--preview N`): potongan shot + cache,
  gabung, grafis, transisi, VO + SFX. Tes regresi: preview dari footage sintetis (durasi = durasi
  sequence, frame di detik tertentu berasal dari klip yang benar, XML tetap identik).
- **P2**: pemutar di aplikasi (tombol, jendela Revisi, klik shot = lompat, rujuk waktu) + laporan.
- **P3** (opsional): `preview.auto`, preview otomatis setelah Terapkan revisi.

## Pertanyaan untuk kamu
1. Resolusi 540p (Shorts 540x960) cukup, atau mau 720p (lebih tajam, ±1,5× lebih lama)?
2. Preview dibuat saat tombol diklik saja, atau langsung otomatis setiap revisi diterapkan (P3)?
3. Cap "PREVIEW" kecil di pojok video perlu (supaya tidak tertukar dengan hasil final), atau tidak usah?
