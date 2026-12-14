# AutoCut: spesifikasi grafis (motion graphic otomatis)

Versi spesifikasi: 12 Desember 2026. Target: AutoCut v0.10.

## Ringkasan

AutoCut sekarang memberi marker teks di layar. Versi ini menggantinya dengan grafis yang dirender sebagai video transparan (ProRes 4444 dengan alpha) dan dipasang di track video atas pada sequence Premiere. Setiap grafis punya tipe tetap. Storyboard cukup menyebut tipe dan datanya, lalu AutoCut menentukan waktu muncul dari timing per kata Whisper, merender, dan menaruhnya di XML.

Gaya grafis diambil dari analisis channel gadget (ColdFusion, PhoneBuff, Dave2D, TechAltar, ZONEofTECH, MKBHD, Mrwhosetheboss, Sakitech). Contoh visual ada di folder `refs/`.

Prinsip utamanya: grafis hanya untuk informasi (angka, perbandingan, bukti, posisi bagian), tidak untuk hiasan. Video tetap didominasi B-roll.

## Prasyarat

Status per v0.9.4:

1. **Rumus crop**: sudah ada sejak v0.9.1 (`center.horiz = (0.5 − subject_x) × scale`). Masih menunggu dicek user di Premiere dengan P1081026.MOV.
2. **Pembagian klip global**: sudah ada sejak v0.9.2.
3. **Padanan kata di prompt Shorts** (notifikasi ≈ panggilan masuk ≈ pesan masuk): belum. Kerjakan ini dulu sebelum fitur grafis.

## Aturan proyek yang berlaku

Ikuti CLAUDE.md: kerjakan bertahap dan berhenti untuk lapor tiap tahap, jalankan `python tests/regresi.py` setiap perubahan, opsi baru default mati, naikkan versi dan buat tag tiap rilis. `planner.py` (mode panjang) tidak boleh berubah perilakunya.

Fitur ini diaktifkan lewat config:

```yaml
graphics:
  enabled: false        # default mati: tanpa ini, XML dan laporan harus identik dengan v0.9.4
  track: 2              # track video untuk grafis (1 = B-roll)
  font_display: Anton
  font_text: Inter
  accent: "#FF8A3D"
  ai_suggest: false     # usulan grafis oleh AI (bagian 5)
```

Dengan `enabled: false`, `onscreen_text` tetap menjadi marker seperti sekarang dan tes regresi harus IDENTIK.

## 1. Skema storyboard

Field `onscreen_text` dan `text_style` diganti dengan objek `graphic`. Satu baris storyboard punya nol atau satu `graphic`.

```json
{
  "id": "S4",
  "vo_anchor": "Tapi kalau dipakai sambil dicas",
  "shot": "Main game sambil HP dicas",
  "must_have": true,
  "graphic": {
    "type": "from_to",
    "trigger_word": "dua puluh enam",
    "duration_sec": 2.5,
    "data": { "from": "61%/jam", "to": "26%/jam", "label": "SAMBIL DIPAKAI" }
  }
}
```

| Field | Wajib | Keterangan |
|---|---|---|
| `type` | ya | Salah satu tipe di bagian 3 |
| `trigger_word` | tidak | Kata atau frasa VO yang memicu grafis muncul. Kalau kosong, grafis muncul di awal `vo_anchor` |
| `duration_sec` | tidak | Kalau kosong, pakai default format (bagian 2) |
| `data` | ya | Isi sesuai tipe |
| `data_ref` | tidak | Pengganti `data`, merujuk ke `tests.json` (bagian 6). Contoh: `"tests.json#battery.sot"` |
| `position` | tidak | `"top"` (default Shorts), `"center"`, `"bottom"`, atau `{ "x": 0.5, "y": 0.3 }` ternormalisasi |

Kompatibilitas: kalau `graphics.enabled` menyala dan storyboard lama masih memakai `onscreen_text`, ubah otomatis menjadi `{ "type": "big_number" }` bila teksnya berisi angka, selain itu `{ "type": "pop_text" }`.

## 2. Aturan gaya (dipaksakan oleh kode, bukan oleh AI)

| Aturan | Shorts 1080×1920 | Video panjang 1920×1080 |
|---|---|---|
| Durasi default | 2,0 detik (rentang 1,5–3) | 4,0 detik (rentang 3–5) |
| Grafis bersamaan | Maksimal 1 | Maksimal 1, ditambah `chapter` dan `battery_hud` yang boleh menetap |
| Kepadatan | Maksimal 1 grafis per 2 beat | Maksimal 1 grafis per 3 beat |
| Area aman | y 260–760 px untuk posisi `top`; 140 px kanan dan 480 px bawah tidak boleh dipakai (tombol dan judul Shorts) | Margin 5% di semua sisi |
| Terbaca penuh | Paling lambat frame ke-6 setelah muncul | Sama |
| Keluar | Potongan langsung, tanpa animasi keluar | Sama, kecuali `chapter` |

Gaya visual:
- Font: Anton untuk angka dan judul, Inter (atau Montserrat) untuk teks kecil. Satu keluarga per peran, jangan dicampur.
- Warna: aksen `#FF8A3D`, teks utama `#FFFFFF`, teks sekunder `#B8B8B8`, pesaing di chart `#7A7A7A`, latar panel `#000000` dengan opasitas 60–70%.
- Teks di atas B-roll terang diberi outline gelap 6 px (Shorts) atau bayangan lembut, supaya terbaca tanpa kotak.
- Easing: ease-out cubic untuk semua animasi masuk.

Kalau dua grafis bertabrakan, yang kedua digeser ke akhir grafis pertama. Kalau geserannya membuat grafis keluar dari beat-nya, grafis itu dibatalkan dan muncul peringatan di laporan.

## 3. Tipe grafis

Durasi animasi masuk ditulis dalam detik. Angka diformat Indonesia (titik ribuan, koma desimal) dengan parser yang sudah ada.

### Fase 1 (cukup untuk semua Shorts)

**`big_number`**: satu angka kunci. Referensi `refs/mrwhosetheboss_big_number.jpg`, `refs/coldfusion_big_number.jpg`.
- `data`: `{ "value": "10.000", "unit": "mAh", "label": "opsional" }`
- Angka Anton oranye ukuran besar, satuan lebih kecil berwarna putih, label kecil di atas.
- Masuk: skala 0,85 → 1,0 dalam 0,2 detik.

**`counter`**: angka naik dari 0, untuk hasil tes di hook.
- `data`: `{ "value": 37.27, "format": "duration", "unit": "jam", "label": "TOTAL" }`. Format `number` | `duration` | `percent`. `duration` ditulis "37 jam 16 menit".
- Angka naik dari 0 ke nilai akhir dalam 0,4 detik, lalu diam.

**`from_to`**: perbandingan sebelum dan sesudah. Referensi `refs/coldfusion_from_to.jpg`.
- `data`: `{ "from": "61%/jam", "to": "26%/jam", "label": "opsional" }`
- Nilai `from` putih 60% ukuran di atas, panah ke bawah tergambar dalam 0,15 detik, nilai `to` oranye besar muncul dengan skala 0,85 → 1,0 dalam 0,2 detik. `trigger_word` menentukan saat nilai `to` muncul. Nilai `from` muncul 0,3 detik sebelumnya.

**`box`**: kotak untuk bagian kelemahan.
- `data`: `{ "text": "KADANG TIDAK RESPONSIF" }`, maksimal 2 baris.
- Kotak oranye tersapu dari kiri dalam 0,2 detik, teks putih tebal di dalamnya.

**`pop_text`**: teks biasa tanpa angka (pengganti `onscreen_text` lama).
- `data`: `{ "text": "BERGUNA atau GIMMICK?" }`
- Sama dengan `big_number`, tapi semua teks putih dan kata kunci (dalam `*bintang*`) oranye.

### Fase 2 (video panjang)

**`spec_card`**: kartu spesifikasi. Referensi `refs/dave2d_spec_card.jpg`, `refs/phonebuff_spec_card.jpg`.
- `data`: `{ "title": "Redmi Note 17 Pro Max", "lines": ["Snapdragon 6 Gen 5", "6,83\" AMOLED 1,5K 120Hz"] }`, maksimal 2 baris.
- Judul kecil di atas, baris spesifikasi di bawah, di atas strip gelap 60%. Muncul dengan fade 0,15 detik.

**`compare_labels`**: label untuk dua perangkat berdampingan. Referensi `refs/zoneoftech_compare_labels.jpg`, `refs/dave2d_compare_labels.jpg`.
- `data`: `{ "items": [{ "value": "229,5 g", "sub": "Redmi Note 17 Pro Max", "x": 0.3 }, { "value": "205 g", "sub": "Pembanding", "x": 0.7 }], "highlight": 0 }`
- Nilai besar di atas tiap perangkat. Item yang di-`highlight` berwarna oranye, yang lain putih.

**`bar_chart`**: chart benchmark. Referensi `refs/dave2d_bar_chart.jpg`, `refs/zoneoftech_bar_chart.jpg`.
- `data`: `{ "title": "AnTuTu v11", "unit": "poin", "higher_is_better": true, "bars": [{ "name": "Redmi Note 17 Pro Max", "value": 0, "highlight": true }, { "name": "Pembanding", "value": 0 }] }` atau `data_ref`.
- Panel gelap 70%, bar horizontal. Perangkat yang direview oranye, pesaing abu-abu. Nilai di ujung batang.
- Batang tumbuh dalam 0,4 detik, berselang 0,05 detik per batang. Maksimal 6 batang.

**`chapter`**: label bagian. Referensi `refs/zoneoftech_compare_labels.jpg` (pojok kiri bawah), `refs/mkbhd_chapter.jpg`.
- `data`: `{ "name": "Performa", "index": 4, "total": 7, "title_card": false }`
- Pil kecil di pojok kiri bawah berisi "Performa 4/7", menetap sepanjang bagian, masuk dengan geser dari kiri 0,2 detik dan keluar dengan fade 0,2 detik.
- Kalau `title_card` true: kartu satu kata besar (gaya MKBHD) selama 1,5 detik di awal bagian, di atas B-roll yang digelapkan 40%.
- Bagian dihitung dari baris storyboard sampai `chapter` berikutnya.

**`highlight`**: lingkaran sorot. Referensi `refs/sakitech_highlight.jpg`.
- `data`: `{ "x": 0.62, "y": 0.35, "r": 0.12, "label": "LAYAR 2,01 INCI", "dim": 0.5 }`, koordinat ternormalisasi terhadap frame sequence.
- Area di luar lingkaran digelapkan sesuai `dim`, garis lingkaran oranye 4 px tergambar dalam 0,25 detik, label di dekat lingkaran.
- Untuk sekarang koordinat diisi manual. Nanti bisa diusulkan dari kotak subjek di katalog footage.

**`source_card`**: screenshot sumber sebagai bukti. Referensi `refs/techaltar_highlight_article.jpg`, `refs/coldfusion_source_stamp.jpg`.
- `data`: `{ "image": "footage/accubattery_charge.png", "marks": [{ "x": 0.1, "y": 0.42, "w": 0.5, "h": 0.06 }], "stamp": "opsional" }`
- Gambar di kartu dengan sudut membulat, zoom pelan 1,00 → 1,08 sepanjang durasi. Tiap `marks` menjadi stabilo oranye 35% yang tersapu dari kiri dalam 0,3 detik.
- Ini juga jawaban untuk masalah Short #1: bukti AccuBattery bisa tampil di detik 0–2.

### Fase 3

**`battery_hud`**: segmen uji baterai di video panjang. Referensi `refs/phonebuff_battery_hud.jpg`, `refs/phonebuff_results.jpg`, `refs/phonebuff_drain_chart.jpg`.
- Bar atas: ikon dan nama aktivitas, timer kumulatif. Indikator baterai berwarna (hijau → kuning → merah) dengan persen di pojok.
- Data dari `tests.json#battery.log` (atau `data.log`): `[ {"activity":"Mulai","elapsed_sec":0,"percent":100}, {"activity":"Gaming","elapsed_sec":3600,"at_sec":2,"percent":72} ]`. `elapsed_sec` adalah waktu uji kumulatif; `at_sec` opsional menentukan kapan entri muncul relatif ke awal klip HUD (default `elapsed_sec`). Entri pertama tampil sejak awal. Untuk beberapa perangkat, isi `percent` dengan objek seperti `{"Ponsel A":72,"Ponsel B":66}` di setiap entri; pilih perangkat HUD lewat `data.device` (default perangkat pertama).
- Grafik drain di akhir segmen sebagai `line_chart`, sumbu X = aktivitas, satu garis per perangkat.

## 4. Pipeline render

1. Setelah beat dan pemilihan klip selesai, kumpulkan semua `graphic` dan hitung waktu mulai:
   - Cari `trigger_word` di transkrip per kata, dimulai dari posisi `vo_anchor` baris itu. Pencocokan memakai normalisasi yang sama dengan `vo_anchor` (huruf kecil, angka diucapkan, sinonim).
   - Waktu mulai = awal kata pemicu dikurangi 2 frame.
   - Tidak ketemu: pakai awal `vo_anchor` dan tulis peringatan.
2. Terapkan aturan bagian 2 (durasi, tabrakan, kepadatan).
3. Render tiap grafis sebagai urutan PNG beralpha di resolusi dan fps sequence, lalu encode ke ProRes 4444 `.mov` dengan ffmpeg (`-c:v prores_ks -profile:v 4 -pix_fmt yuva444p10le`). Simpan di `output/<nama_proyek>/graphics/G01_big_number.mov`, dan seterusnya.
   - Gambar bentuk dengan cairo (antialias). Jangan supersampling di Pillow.
   - Frame yang identik (bagian diam setelah animasi) cukup dirender sekali, lalu diulang lewat ffmpeg, supaya render cepat.
4. Tambahkan klip grafis ke XML (`export_xml.py`) di track `graphics.track` (default V2), mulai di waktu yang dihitung. Marker teks layar tetap ditulis sebagai cadangan. Pastikan alpha terbaca di Premiere 2027 (alpha straight) dan efek zoom v0.9.3 tidak ikut diterapkan ke klip grafis. Catatan: di project template user, V2 dipakai lower third; nanti panel UXP (Tahap 2) yang mengatur susunan track akhir.
5. Simpan juga PNG frame ke-6 tiap grafis untuk pratinjau di laporan.

Nanti, versi panel Premiere bisa mengganti render ini dengan template `.mogrt` agar teks bisa diedit. Skema `graphic` tidak perlu berubah.

## 5. Usulan grafis oleh AI

Tambahkan langkah setelah transkrip: AI membaca naskah per beat dan mengusulkan `graphic` untuk baris yang belum punya. Aturan ini ditulis di prompt dan dicek ulang di kode:

| Pola di VO | Tipe yang diusulkan |
|---|---|
| Angka + satuan (mAh, W, Hz, inci, gram, Rp, %, jam) | `big_number`, atau `counter` kalau di hook dan berupa hasil tes |
| Dua angka dibandingkan dalam satu atau dua kalimat | `from_to` |
| "dibanding", "vs", "lebih ringan dari" | `compare_labels` |
| "kekurangannya", "minusnya", "sayangnya" | `box` |
| Pergantian topik di naskah panjang (desain, layar, performa, kamera, baterai, kesimpulan) | `chapter` |
| Nama benchmark (AnTuTu, Geekbench, 3DMark) | `bar_chart` dengan `data_ref` |
| Kalimat yang merujuk bukti ("di AccuBattery terlihat") | `source_card` |

Keluaran AI berupa daftar usulan dengan `confidence`. Usulan tidak langsung dirender: laporan HTML menampilkannya dengan tombol setuju/tolak, atau ditulis ke `storyboard.suggested.json` untuk diedit. Angka di `data` harus diambil dari teks VO lewat parser angka, bukan dikarang AI.

## 6. File data tes

`tests.json` per perangkat, disimpan di folder proyek:

```json
{
  "device": "Redmi Note 17 Pro Max",
  "battery": {
    "capacity_mah": 10000,
    "total": "37:16",
    "sot": "9:44",
    "screen_off_drain": { "hours": 27, "percent": 32 },
    "log": []
  },
  "charging": {
    "tool": "AccuBattery",
    "range": "1-40",
    "duration": "1:13",
    "screen_off_pct_per_hour": 61.4,
    "screen_on_pct_per_hour": 25.8,
    "charger": "belum dikonfirmasi"
  },
  "benchmarks": {}
}
```

`data_ref` memakai jalur titik, contoh `tests.json#charging.screen_on_pct_per_hour`. File ini juga bisa dipakai untuk infografis artikel di gwigwi.com.

## 7. Jenis shot di katalog footage

Tambahkan `shot_type` ke hasil analisis AI vision tiap klip, supaya pencocokan dan kotak "Footage yang belum ada" lebih spesifik:

`top_down_desk` (dari atas meja, gaya MKBHD) · `side_by_side` (dua perangkat berdampingan) · `hand_closeup` · `macro_detail` (port, engsel, kamera) · `measurement` (penggaris, timbangan) · `thermal` · `screen_recording` · `outdoor` · `hero_rotate` (produk berputar atau tergantung) · `gameplay`

Kolom `shot` di storyboard boleh menyebut tipe ini. Pencocokan memberi bobot tambahan bila `shot_type` klip sama dengan yang diminta.

## 8. Laporan HTML

Tambahkan bagian "Grafis":
- Tabel: ID baris, tipe, waktu mulai dan selesai, kata pemicu, status (ok / digeser / dibatalkan / kata pemicu tidak ketemu).
- Pratinjau PNG frame ke-6 tiap grafis.
- Usulan AI yang belum disetujui.

## 9. Kriteria selesai

0. Dengan `graphics.enabled: false`, `python tests/regresi.py` IDENTIK untuk mode panjang dan Shorts.
1. Short #2 (itel A300+, layar belakang; fixture `tests/fixtures/storyboard-itel-a300plus-layar-belakang.json`) dan Short #3 (Redmi charging) dirender dengan grafis fase 1, dan XML-nya terbuka di Premiere 2027 dengan alpha benar di track grafis. Tambahkan tes regresi khusus untuk mode grafis menyala (waktu mulai, durasi, track, nama file).
2. Tiap grafis terbaca penuh di frame ke-6, berada di area aman Shorts, dan tidak masuk area tombol.
3. Tidak ada dua grafis yang tumpang tindih.
4. Angka di grafis sama persis dengan angka di VO (dicek lewat parser).
5. Waktu muncul grafis meleset paling jauh 3 frame dari awal kata pemicu.
6. Storyboard lama dengan `onscreen_text` tetap jalan.

## 10. Urutan pengerjaan

1. Prasyarat no. 3 (padanan kata), rilis sendiri.
2. Config `graphics`, skema `graphic` di `storyboard.py`, dan konversi `onscreen_text` lama.
3. Hitung waktu dari `trigger_word` dan terapkan aturan bagian 2.
4. Render fase 1 (`big_number`, `counter`, `from_to`, `box`, `pop_text`) dan pasang di XML.
5. Laporan HTML bagian Grafis.
6. Usulan AI (bagian 5).
7. `tests.json` dan `data_ref`.
8. Fase 2, lalu fase 3.
9. `shot_type` di katalog.

## Lampiran: daftar referensi

| File | Sumber | Yang ditunjukkan |
|---|---|---|
| `refs/coldfusion_big_number.jpg` | ColdFusion, "Why Everyone Stopped Buying GoPro", 0:40 | Satu angka besar di atas grafik dan produk |
| `refs/coldfusion_from_to.jpg` | ColdFusion, GoPro, 14:42 | Angka kecil → panah → angka besar oranye |
| `refs/coldfusion_source_stamp.jpg` | ColdFusion, GoPro, 11:20 | Screenshot berita + stempel |
| `refs/phonebuff_spec_card.jpg` | PhoneBuff, "iPhone Duo vs 18 Pro Max… Battery Test", 0:22 | Kartu chip + mAh |
| `refs/phonebuff_battery_hud.jpg` | PhoneBuff, Battery Test, 2:32 | HUD uji baterai |
| `refs/phonebuff_results.jpg` | PhoneBuff, Battery Test, 9:15 | Hasil per perangkat di layar |
| `refs/phonebuff_drain_chart.jpg` | PhoneBuff, Battery Test, 9:28 | Grafik drain |
| `refs/dave2d_spec_card.jpg` | Dave2D, "MacBook Pro OLED Review", 6:27 | Kartu spesifikasi minimalis |
| `refs/dave2d_compare_labels.jpg` | Dave2D, MacBook Pro OLED Review, 6:32 | Label di bawah perangkat berdampingan |
| `refs/dave2d_bar_chart.jpg` | Dave2D, MacBook Pro OLED Review, 9:14 | Chart benchmark satu warna aksen |
| `refs/dave2d_thermal.jpg` | Dave2D, MacBook Pro OLED Review, 10:02 | B-roll thermal |
| `refs/techaltar_highlight_article.jpg` | TechAltar, "Memory prices started dropping", 1:26 | Stabilo di screenshot artikel |
| `refs/techaltar_quote_card.jpg` | TechAltar, Memory prices, 1:45 | Kartu kutipan + logo sumber |
| `refs/techaltar_source_chart.jpg` | TechAltar, Memory prices, 4:59 | Chart sumber di kartu |
| `refs/zoneoftech_compare_labels.jpg` | ZONEofTECH, "MacBook Pro PROLED vs miniLED", 3:20 | Angka berat di atas perangkat + label bab "Comfort 3/11" |
| `refs/zoneoftech_bar_chart.jpg` | ZONEofTECH, PROLED vs miniLED, 14:42 | Bar chart + "150% Faster" + label bab |
| `refs/appleexplained_render.jpg` | Apple Explained, "Why Apple Removed The Glowing Logo", 2:01 | Render produk di latar putih |
| `refs/appleexplained_measurement.jpg` | Apple Explained, Glowing Logo, 4:22 | B-roll pengukuran |
| `refs/sakitech_toc.jpg` | Sakitech, "Galaxy S27 Ultra will BLOW YOUR MIND", 0:22 | Daftar isi di samping render |
| `refs/sakitech_highlight.jpg` | Sakitech, S27 Ultra, 1:06 | Lingkaran sorot + label |
| `refs/sakitech_lineup_sizes.jpg` | Sakitech, S27 Ultra, 5:02 | Angka besar di tiap perangkat |
| `refs/mkbhd_chapter.jpg` | MKBHD, "iPhone Duo Review", 14:22 | Kartu bab satu kata |
| `refs/mkbhd_top_down.jpg` | MKBHD, iPhone Duo Review, 14:41 | B-roll dari atas meja |
| `refs/mrwhosetheboss_big_number.jpg` | Mrwhosetheboss, "The BEST Phone of 2026.", 0:40 | Angka kinetik emas |
| `refs/mrwhosetheboss_award_card.jpg` | Mrwhosetheboss, Best Phone 2026, 1:21 | Kartu pemisah segmen |

Screenshot hanya untuk referensi internal pengembangan, bukan untuk dipakai di video.
