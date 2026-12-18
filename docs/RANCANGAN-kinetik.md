# Rancangan: subtitle kinetik + judul kata kunci beranimasi + SFX (Shorts)

Status: **K1 selesai (v0.9.29), K2 + SFX K3 dasar selesai (v0.9.30), scramble/stack (v0.9.31), K4a (v0.9.32), K4b (v0.9.33), K4c (v0.9.34)** — seluruh rancangan K1–K4 selesai. Referensi: Short gaya review HP (55 dtk, 720x1280, 30 fps), dianalisis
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

**Dikerjakan (v0.9.30):**
- Tipe `keyword` di `grafis.TYPES`, data `{text, sub?, anim: pop|zoom_blur|slide_cross, color: accent|danger|#hex,
  angle?}`; `anim` kosong → otomatis (ada `sub` → slide_cross, ≤10 huruf berangka → zoom_blur, lain → pop).
- `graphics.onscreen_style: keyword` (default `classic` = perilaku lama): `onscreen_text` → keyword; "A / B" →
  text + sub; kata negatif (kekurangan, sayangnya, lemot, mimpi buruk, kebanting, …) → `danger` merah.
- Template `grafik/keyword.html`: font `graphics.font_keyword` (Archivo Black; belum terpasang → Arial Black),
  kuning `keyword_color` #FFE81A, merah `danger_color` #E8262B, outline gelap. pop = 1,25→1 dalam 0,12 dtk;
  zoom_blur = 0,2→1 + blur + 2 jejak dalam 0,17 dtk; slide_cross = baris 1 dari kanan, baris 2 dari kiri, 0,4 dtk.
- `graphics.keyword_auto_place` (default mati): `kwplace.py`, 1 panggilan vision (`ai.caption`) per judul dari frame
  B-roll yang sudah di-crop seperti di sequence → area `top|center|bottom|left|right` + sudut (|sudut| < 15 → 0).
  Kiri/kanan = pita tegak, teks satu baris diputar ±90; sudut > 45 di area lain → pindah ke pita samping.
  Cache `<output>/keyword_layout.json`. `position` yang ditulis di storyboard tidak diubah.
- Subtitle tetap tampil saat judul di **atas**; judul di tengah/bawah/samping menyembunyikan subtitle.
- Aturan kepadatan Shorts lama tetap berlaku (maks 1 grafis per 2 beat); di contoh hampir tiap cut punya judul —
  belum diubah, menunggu pendapat user setelah mencoba.

**v0.9.31:** `scramble` = huruf acak (deterministik per frame) berubah jadi teks kiri→kanan dalam 0,4 dtk;
`data.from` = kata awal tampil 0,35 dtk dulu (onscreen_text "3 JUTAAN -> AMAN?" atau "→"). `stack` = kartu gelap
miring bertumpuk, 1 kartu per `data.step` (0,3 dtk), `data.items` 2–5 teks (onscreen_text "A / B / C", 3+ bagian;
atau text + sub). SFX: `keyword:scramble` → glitch/tick/click di awal acak; `keyword:stack` → swish/whoosh/pop,
satu bunyi per kartu (`sfx["repeat"]` = offset, `sfx.expand` membuat salinannya di XML & preview).

### K3 — SFX untuk K2 (memakai sistem `sfx.graphics` yang ada)
Dikerjakan untuk keyword (v0.9.30): kunci peta `keyword`, `keyword:<anim>`, `keyword:danger` di `sfx.graphics`,
puncak di `sfx.KEY_ANIM` (pop 0, zoom_blur 0,17, slide_cross 0,4 dtk).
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

### K4a (v0.9.32)
- Tipe `cta` (`grafik/cta.html`): tombol pil warna aksen "FOLLOW" (`data.text`), nama akun di atasnya
  (`data.handle`, default `graphics.cta_handle`), kursor masuk dari kanan bawah, klik di `data.click` (0,7 dtk):
  tombol mengecil, riak, lalu abu-abu "✓ FOLLOWING" (`data.done`). onscreen_text "Follow @akun" / "Subscribe"
  (gaya keyword) → cta di posisi bawah. SFX `cta` → click/pop tepat di klik.
- Gema judul merah: `graphics.danger_echo` (default mati) atau `data.echo` → teks judul 1,8× ukuran, buram 5 px,
  opasitas 24%, melebar 1→1,12 sepanjang durasi (semua frame dirender).

### K4b (v0.9.33)
- Tipe `label` (`grafik/label.html`): `data.items` 1–4 teks atau `{text, x, y, color}` (x = tengah objek, y = tepi
  atas objek, 0–1 frame). Teks tebal (font keyword), label pertama kuning lalu putih, garis penunjuk + titik di
  objek, muncul bergantian tiap `data.step` (0,12 dtk); ukuran dikecilkan sampai tidak bertumpuk dengan tetangga.
  Tanpa x/y → berjajar rata di 0,35 tinggi.
- onscreen_text "A vs B" (gaya keyword, 2–4 nama) → `label`.
- Dengan `keyword_auto_place`: `kwplace.place_labels` = 1 panggilan vision per label (frame tengah, di-crop seperti di
  sequence) → x/y tiap nama; tidak ketemu → posisi rata + catatan. Cache `<output>/label_layout.json`.
- SFX `label` → pop/click, satu bunyi per nama (`sfx.repeats`). Subtitle disembunyikan saat label tampil.

### K4c (v0.9.34)
- `photo_cards`: `data.images` (2–6 file) atau `data.folder` (gambar di dalamnya, urut nama, maks 6), dicari di
  folder storyboard lalu VO (`grafis.find_file`/`photo_paths`) → `image_paths`; kartu berbingkai putih masuk dari
  kanan 0,2 dtk, bertumpuk miring; jeda `data.step` atau `grafis.card_step` (maks 0,6 dtk, kartu terakhir 0,6 dtk
  sebelum akhir); `data.caption` = pil aksen di bawah. SFX swish/whoosh/pop satu per kartu.
- `window`: `data.image` (+ `title`) di bingkai jendela gelap dengan bilah judul, membal 0,85→1 dalam 0,25 dtk, isi
  zoom pelan 1→1,05. SFX pop/whoosh/click.
- Keduanya hanya lewat `graphic` eksplisit di storyboard (butuh file); durasi Shorts tetap dibatasi 1,5–3 dtk.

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
