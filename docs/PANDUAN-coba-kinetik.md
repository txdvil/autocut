# Panduan mencoba motion graphic K1–K4 (Shorts) di proyek asli

Tujuan: satu Short uji yang memakai SEMUA jenis grafis baru, lalu dicek di Premiere dan di preview.
Butuh: AutoCut v0.9.34, storyboard Short yang sudah pernah jalan (mis. Short itel), footage + VO aslinya.

## 1. Siapkan storyboard uji (salinan, jangan ubah aslinya)
Salin storyboard Short Anda jadi `storyboard-uji-kinetik.json` di folder yang sama, lalu ganti `onscreen_text`
beberapa baris (yang lain biarkan). Satu baris = satu grafis; contoh untuk 8 baris:

| Baris | `onscreen_text` yang ditulis | Yang harus muncul |
|---|---|---|
| S1 (hook) | `HP Rp2 JUTA / LAYAR DI BELAKANG?!` | judul kuning 2 baris, geser dari kanan & kiri |
| S2 | `2,01 INCI` | judul kuning zoom blur |
| S3 | `itel A300 vs Redmi A5` | label nama di atas tiap HP (perlu shot 2 HP berdampingan) |
| S4 | `Notif / Musik / Kamera` | 3 kartu teks bertumpuk, 3 bunyi |
| S5 | `3 JUTAAN -> AMAN?` | "3 JUTAAN" lalu huruf teracak jadi "AMAN?" |
| S6 | `Sayangnya lemot` | judul MERAH (+ gema buram kalau dicentang) |
| S7 | (field `graphic`, lihat bawah) | kartu foto sampel kamera |
| S8 (akhir) | `Follow @gwigwicom` | tombol Follow + kursor klik |

Kartu foto & jendela butuh file, jadi tulis field `graphic` (onscreen_text boleh tetap ada):
```json
"graphic": {"type": "photo_cards", "duration_sec": 3, "data": {"folder": "sampel", "caption": "Kamera 50MP"}}
```
Buat folder `sampel\` di sebelah storyboard berisi 3–4 foto sampel kamera (jpg/png). Untuk mencoba jendela, ganti
salah satu baris dengan:
```json
"graphic": {"type": "window", "data": {"image": "antutu.png", "title": "AnTuTu v11"}}
```

**Catatan:** maksimal 1 grafis per 2 beat (aturan lama), jadi sebagian bisa "dibatalkan (kepadatan)" — lihat
bagian Grafis di laporan. Yang dibatalkan bisa dimunculkan lewat chat Revisi: "tampilkan lagi grafis S4".

## 2. Atur di aplikasi (AutoCut.vbs)
Isi "Storyboard (Shorts)" = `storyboard-uji-kinetik.json`, lalu di baris **Grafis (Shorts)** centang:
- Motion graphic dari storyboard
- Subtitle per kata (Shorts)
- Judul kata kunci + **posisi ikut B-roll** (AI vision Classai) + **gema judul merah**
- akun Follow: `@gwigwicom`
Opsional: Sound effect (folder `Aset\sfx`) — bunyi pop/swish/click baru terdengar kalau ada subfolder
`pop`, `click`, `swish`, `glitch`, `impact` (atau `popclicktick` yang sudah ada). Klik **Jalankan**.

## 3. Cek cepat tanpa Premiere
- Log: `Posisi judul keyword: …`, `Posisi label: …`, `Render grafis`, `Subtitle: n klip di Vx`, `SFX …`.
- `laporan.html` → bagian **Grafis** (pratinjau tiap grafis + catatan posisi AI) dan **Subtitle per kata**.
- **💬 Revisi → ▶ Preview**: lihat animasi + bunyi dalam MP4 540p.

## 4. Impor XML ke Premiere — yang dicek
1. **Track**: V1 B-roll, V2 grafis (`G01_keyword.mov`, `G0x_label.mov`, …), di atasnya subtitle
   (`captions/S01.mov`…), paling atas transisi (kalau aktif). Audio: A1 VO, A2+ SFX.
2. **Transparan**: grafis & subtitle tidak menutup B-roll dengan hitam (alpha ProRes 4444).
3. **Subtitle**: putih kapital di ±56% tinggi layar, berganti tepat di kata VO; hilang saat grafis tengah/bawah
   tampil, tetap ada saat judul di atas.
4. **Judul**: tidak menutupi HP / layar yang dibahas (hasil "posisi ikut B-roll"); teks miring/tegak sejajar HP.
5. **Label vs**: garis penunjuk tepat di atas tiap HP.
6. **Stack & kartu foto**: bunyi swish terdengar sekali per kartu, pas saat kartu masuk.
7. **Tombol Follow**: bunyi click tepat saat kursor menekan.
8. **File .srt** (`<nama sequence>.srt` di folder hasil): impor ke Premiere sebagai caption, cocok dengan VO.

## 5. Laporkan balik
Sebutkan nomor yang tidak pas (mis. "4: judul S2 menutupi layar HP", "6: swish telat"), plus screenshot kalau bisa.
Yang paling penting dinilai: ukuran & font judul (Arial Black sementara, Archivo Black belum terpasang), warna
kuning vs oranye GwiGwi, dan apakah batas 1 grafis per 2 beat perlu dilonggarkan.
