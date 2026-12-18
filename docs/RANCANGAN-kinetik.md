# Rancangan: subtitle kinetik + judul kata kunci beranimasi + SFX (Shorts)

Status: **K1 selesai (v0.9.29)**; K2–K4 belum. Referensi: Short gaya review HP (55 dtk, 720x1280, 30 fps), dianalisis
frame per frame + audio (tidak disimpan di repo). Tujuannya meniru *jenis* gayanya, bukan desain channel itu.

## 1. Hasil analisis video contoh

### Dua lapis teks
| Lapis | Isi | Posisi | Gaya | Animasi |
|---|---|---|---|---|
| **A. Subtitle per kata** | SETIAP kata VO, 1 kata tampil | tetap, ±56% tinggi (sedikit di bawah tengah) | putih, kapital, sans tebal lebar, kecil (±4% tinggi), bayangan tipis | ganti kata tanpa animasi, tepat di awal kata (Whisper per kata cukup) |
| **B. Judul kata kunci** | 1–3 kata penting (spek/angka/emosi): "HP 3 JUTAAN TERLARIS", "SPEK KEBANTING", "HELIO G99", "90HZ", "50MP / SONY LYTIA 700C", "MIMPI BURUK", "AMAN?" | di area kosong B-roll (paling sering atas), **ikut miring/sejajar produk** ("90HZ", "144HZ" diputar 90°, "50MP STANDART" diagonal) | kuning #F2F20A, garis tepi/bayangan gelap tipis, font display sangat tebal & lebar; 2 baris = baris besar + baris kecil | lihat daftar animasi |

Hook (2 dtk pertama): subtitle per kata lebih besar + berwarna ("SAMSUNG" putih bergaris biru, "17" kuning).

### Animasi judul kata kunci yang terlihat
1. **Geser silang** (TERLARIS): baris 1 masuk dari kanan, baris 2 dari kiri, ±12 frame, ease-out.
2. **Zoom dari kecil + motion blur/jejak** (SPEK KEBANTING): ±5 frame, ada bayangan jejak.
3. **Muncul langsung + miring sejajar objek** (90HZ, 144HZ, 50MP STANDART), kadang dengan **kilau cahaya** lewat layar.
4. **Baris kedua menyusul** (50MP → 0,5 dtk → SONY LYTIA 700C).
5. **Acak huruf / morph** ke kata baru (3JUTAAN → AMAN?, ±6 frame).
6. **Merah + teks raksasa buram di belakang** + overlay petir (MIMPI BURUK = momen dramatis/negatif).
7. **Label kecil di atas tiap objek** (SAMSUNG A17 / TECNO CAMON 50, muncul bergantian).
8. **Tumpukan kartu foto** (sampel kamera dengan bar EXIF, kartu baru meluncur tiap ±0,6 dtk).
9. **Bingkai jendela HP** (bingkai putih membulat + 3 titik) sebagai transisi zoom-out.
10. **CTA Follow** (tombol + kursor klik) di akhir.

Durasi tampil judul: 1–2,2 dtk (biasanya sampai cut berikutnya). Hilang = langsung di cut.

### SFX (diukur dari audio)
- **Tiap judul kata kunci muncul → bunyi pendek terang** (60–100 ms, ±7–8 kHz, "pop/swish/click"), tepat di frame
  muncul (selisih −0,07…+0,07 dtk): SPEK, HELIO G99, 90HZ, flash, kartu foto, dll.
- **Sebelum transisi besar → whoosh naik** (0,2–0,3 dtk, puncak tepat di cut): HP FLAGSHIP, bingkai jendela (9,6 dtk).
- **Kartu foto → swish per kartu** (40,3 / 40,9 / 41,5 / 42,1 / 42,7 dtk).
- **Momen dramatis → impact/petir** (MIMPI BURUK, retakan petir 27,75 dtk).
- **CTA → klik mouse.**
- Musik latar terus sepanjang video; subtitle per kata TIDAK diberi bunyi.

## 2. Yang sudah ada di AutoCut
- Waktu per kata (`transcript.json`), baris storyboard, mesin render Chrome → ProRes 4444 alpha, `pop_text`,
  `big_number`, `from_to`, `compare_labels`, `source_card`, jadwal & aturan kepadatan, SFX grafis
  (`sfx.graphics` + `sfx.KEY` = puncak bunyi di momen kunci animasi), posisi subjek (`subject.py`), transisi aset.

## 3. Usulan (semua default mati, hanya mode Shorts dulu)

### K1 — Subtitle per kata (`captions`)
- Config `captions: {enabled, style: "word"|"phrase", y: 0.56, size: 0.04, font, hook_style: true}`.
- 1 klip ProRes per baris storyboard (bukan per kata) di track sendiri; kata berganti tepat di `start` Whisper,
  kata terakhir bertahan sampai kata berikutnya/jeda >0,4 dtk → kosong.
- Angka digabung seperti `beats.merge_number_tokens` ("50 MP" → "50MP"). Ejaan diambil dari naskah kalau ada
  (Whisper "Airtel" → "itel").
- Selama grafis besar (big_number, spec_card, bar_chart, …) tampil → subtitle disembunyikan.
- Bonus: `captions.srt` untuk Captions Premiere.

### K2 — Judul kata kunci beranimasi (`keyword` = pengembangan `pop_text`)
- Field `graphic` baru: `{"type": "keyword", "text": "HP 3 JUTAAN", "sub": "TERLARIS", "anim": "slide_cross"|"zoom_blur"|"pop"|"scramble"|"stack", "color": "accent"|"danger", "angle": "auto"|0}`.
- Kandidat otomatis: `onscreen_text` storyboard + usulan AI (sudah ada di langkah 6) untuk angka+satuan, nama
  chipset/sensor, kata emosi ("kebanting", "mimpi buruk", "aman?") → `danger` (merah) untuk kata negatif.
- **Menyesuaikan B-roll**: 1 panggilan vision per shot ber-judul (cache seperti `subjects.json`) →
  area kosong (atas/bawah/kiri/kanan) + sudut tepi produk (mis. −60°). Teks ditaruh di area kosong; `angle:auto`
  memutar teks sejajar tepi produk kalau sudutnya jelas (|sudut| 20–90°), selain itu lurus.
- Tampil sampai cut berikutnya (maks 2,5 dtk), hilang di cut.

### K3 — SFX untuk K2 (memakai sistem `sfx.graphics` yang ada)
| Animasi | Bunyi | Puncak |
|---|---|---|
| pop / zoom_blur | `pop` / `click` (pendek ≤0,15 dtk) | frame muncul |
| slide_cross | `swish` / `whoosh` pendek | saat teks berhenti (+0,4 dtk) |
| scramble | `glitch` / `tick` | awal acak |
| stack (kartu) | `swish` per kartu | tiap kartu |
| danger (merah) | `impact` / `boom` | frame muncul |
| CTA follow | `click` | saat kursor klik |
Subtitle per kata: tanpa bunyi. Level sama `level_db_graphics` (−15 dB) + nada VO yang sudah ada.
**Aset yang perlu Anda tambah** (subfolder di `Aset\sfx\`): `swish\` (whoosh pendek ≤0,3 dtk), `impact\`,
`glitch\`; `popclicktick\` sudah ada.

### K4 (nanti, opsional)
Label di atas objek (2 HP berdampingan, posisi dari vision), tumpukan kartu foto sampel kamera, bingkai jendela,
CTA Follow, teks raksasa buram di belakang judul `danger`.

## 4. Urutan kerja
K1 subtitle per kata → cek di Premiere → K2 judul + `pop`/`zoom_blur`/`slide_cross` + posisi area kosong →
sudut miring (`angle:auto`) → K3 SFX → `scramble`/`stack` → K4.

## 5. Pertanyaan untuk user
1. Font: pakai Anton (sudah terpasang) atau font lebar seperti contoh (mis. "Archivo Black"/"Dela Gothic One",
   gratis Google Fonts)?
2. Warna: kuning seperti contoh, atau oranye aksen GwiGwi (#FF8A3D) yang sudah dipakai grafis?
3. Subtitle per kata untuk SEMUA kata (seperti contoh) atau hanya saat B-roll tanpa grafis?
