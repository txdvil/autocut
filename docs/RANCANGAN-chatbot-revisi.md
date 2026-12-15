# Rancangan: Chatbot revisi AutoCut

Status: disetujui (semua saran di bagian 9). **R1 selesai (v0.9.21)**: CLI `--revise` / `--revise-apply` / `--yes`. **R2 selesai (v0.9.22)**: panel chat di aplikasi. **R3 selesai (v0.9.23)**: grafis + jawaban lebih kaya. **R4 selesai (v0.9.24)**: larangan permanen + belajar.

## 1. Tujuan
Setelah AutoCut selesai dan hasilnya kurang pas, user cukup mengetik di aplikasi, mis.:

- "shot di detik 12 ganti yang close-up layar"
- "jangan pakai klip P1081030 lagi"
- "transisi di S4 hapus", "transisinya kebanyakan"
- "grafis S3 harusnya 5.000 mAh"
- "SFX terlalu keras", "pop di S5 hapus"
- "kenapa klip ini yang dipilih?" (pertanyaan, tanpa perubahan)

AutoCut membuat **versi revisi** (`<sequence> rev2.xml` + laporan) dalam hitungan detik: tanpa analisis footage
ulang, tanpa transkrip ulang, tanpa memanggil AI pemilih shot untuk seluruh video.

## 2. Prinsip
1. **AI hanya menerjemahkan, kode yang mengubah.** Pesan user → AI (`ai.planner`, mis. Sonnet) → daftar
   **operasi JSON** dari daftar tetap (bagian 4). Kode memvalidasi lalu menerapkan. AI tidak menulis plan.json
   langsung, jadi hasil tidak bisa rusak dan angka/waktu tetap dihitung kode.
2. **Konfirmasi dulu.** Bot menampilkan ringkasan perubahan ("S3: klip C7 → C2 (close-up layar), transisi
   T2 dihapus") + tombol **Terapkan** / **Batal**. Pertanyaan dijawab langsung tanpa tombol.
3. **Tidak ada yang hilang.** Tiap revisi = folder versi baru; bisa kembali ke versi mana pun.
4. **Yang diubah user dikunci.** Shot/transisi/grafis yang sudah direvisi tidak diubah lagi oleh perhitungan
   otomatis di revisi berikutnya.
5. **`planner.py` tidak disentuh.** Revisi bekerja di atas hasil (`plan.json` dkk.), mode panjang & Shorts sama.
6. Hasil tanpa chat **identik** dengan sekarang (tes regresi tetap SAMA).

## 3. Alur
```
Jalankan AutoCut ──► out/  (plan.json, beats.json, transcript.json, graphics_plan.json,
                            transitions_plan.json, sfx_plan.json, XML, laporan)  = rev1
        │
User: "ganti shot detik 12 jadi close-up"
        │
        ▼
[konteks ringkas]  tabel shot + transisi + grafis + SFX + katalog klip (dari index cache)
        │  1 panggilan AI (TASK:REVISE)
        ▼
operasi JSON  ──► validasi kode ──► ringkasan perubahan ──► user klik Terapkan
                                                              │
                                                              ▼
                              revisi.apply(ops) di salinan state rev1
                              → hitung ulang yang terdampak:
                                 transisi di cut yang bergeser, SFX-nya,
                                 grafis (render ulang hanya yang berubah), zoom
                              → export XML + laporan  ──► out/revisi/rev2/  "<seq> rev2.xml"
```

Biaya per pesan: 1 panggilan teks (konteks ±3–8 ribu token untuk Short, ±15–30 ribu untuk video panjang).
Ganti klip berdasarkan deskripsi memakai caption yang sudah ada di index (tanpa vision baru).

## 4. Operasi (dipilih AI, dijalankan kode)
Rujukan shot: nomor shot (`#7`), waktu sequence (`12.0` / `00:12`), baris storyboard (`S3`), atau klip (`C5`).

| Kelompok | Operasi | Keterangan |
|---|---|---|
| Klip | `replace_shot {ref, want, clip?}` | ganti klip; `want` = deskripsi ("close-up layar belakang"), kode mencari di katalog (kata kunci + padanan + `shot_type` + kelayakan), atau `clip` langsung |
| | `shift_shot {ref, by_sec}` | ambil bagian lain dari klip yang sama |
| | `ban_clip {clip, scope}` | klip jangan dipakai (`scope`: proyek ini / selamanya → daftar "klip jangan dipakai") |
| | `lock_shot {ref}` | kunci shot yang sudah pas |
| | `zoom {ref, on/off/in/out}` | atur efek zoom per shot |
| Transisi | `remove_transition {ref}` / `add_transition {at, kind?}` / `change_transition {ref, kind/file}` | |
| | `transition_frequency {value, max_ratio?}` | hitung ulang semua transisi yang tidak dikunci |
| Grafis (Shorts) | `edit_graphic {row, text?/value?/label?}` | angka tetap dicek ke VO; render ulang hanya grafis itu |
| | `remove_graphic {row}` / `move_graphic {row, trigger_word}` | |
| SFX | `sfx_gain {ref/all, db}` / `remove_sfx {ref}` / `change_sfx {ref, kind/file}` | |
| Lain | `answer {text}` | jawaban pertanyaan, tanpa perubahan |
| | `cannot {reason}` | permintaan di luar kemampuan (mis. "ganti VO") → bot menjelaskan |

Yang **tidak** bisa lewat chat: mengubah VO/transkrip, footage baru (perlu index ulang, dijalankan biasa),
memotong VO.

## 5. Penyimpanan
```
out/
  plan.json, … , <seq>.xml            ← rev1 (hasil jalankan biasa, tidak pernah diubah)
  revisi/
    chat.json                         ← riwayat pesan + operasi + versi yang dihasilkan
    rev2/ plan.json, transitions_plan.json, sfx_plan.json, graphics_plan.json, graphics/, laporan.html
    rev2/<seq> rev2.xml
    rev3/ …
```
`lock`/`ban` disimpan di state versi. Menjalankan AutoCut biasa lagi → mulai dari rev1 baru (chat lama diarsip).
`ban_clip` "selamanya" → `style_library/` (ikut belajar, dipakai planner Shorts; mode panjang lewat filter katalog
sebelum `plan()` — perilaku planner tetap).

## 6. Tampilan (aplikasi browser)
- Panel **Revisi** muncul setelah proses selesai (dan saat membuka proyek yang sudah punya hasil).
- Kiri: **strip shot** (thumbnail + nomor + waktu + baris); klik thumbnail → menyisipkan `#7` ke kotak chat.
  Ikon kecil untuk transisi/grafis/SFX di strip, klik → rujukan `T2` / `G3` / `X4`.
- Kanan: chat. Balasan bot = daftar perubahan + **Terapkan** / **Batal**. Setelah diterapkan: tautan XML rev
  baru + laporan, tombol **Kembali ke rev N**.
- Pilihan versi aktif (rev1, rev2, …).

## 7. Catatan penting
- XML revisi = sequence baru. **Editan manual di Premiere tidak ikut**; chat dipakai sebelum mulai edit manual
  (atau editan manual diulang). Ditampilkan sebagai peringatan di panel.
- Revisi di proyek lama (sebelum fitur ini) bisa selama folder `out/` lengkap.
- Mock provider: aturan kata kunci sederhana ("hapus transisi", "ganti", "keras") untuk tes regresi.

## 8. Tahap kerja (usulan)
| Tahap | Isi | Hasil yang bisa dicoba |
|---|---|---|
| R1 | `revisi.py`: muat state, operasi **klip + transisi + SFX**, hitung ulang terdampak, ekspor rev; CLI `--revise "teks"`; AI TASK:REVISE + mock; tes regresi | revisi dari baris perintah |
| R2 | Panel chat + strip shot di aplikasi browser, konfirmasi, versi & kembali | chat di aplikasi |
| R3 | Operasi grafis (render ulang sebagian), zoom per shot, pertanyaan "kenapa" | |
| R4 | `ban_clip` selamanya + belajar dari revisi (gabung dengan "belajar dari koreksi editan") | |

## 9. Keputusan yang perlu dari user
1. **Rujukan shot:** cukup waktu sequence (dari Premiere) + klik thumbnail di aplikasi? Atau perlu juga
   rujukan dari laporan.html?
2. **Konfirmasi:** selalu tampilkan ringkasan + tombol Terapkan (usulan), atau langsung diterapkan?
3. **Model chat:** pakai pemilih shot (`claude-sonnet-5.5` lewat Classai) — atau Haiku supaya lebih murah?
4. **Nama file revisi:** `<seq> rev2.xml` di `out/revisi/rev2/` — atau ditaruh di samping XML utama?
5. Mulai dari **R1** (inti, lewat baris perintah) dulu, baru tampilan chat (R2)?
