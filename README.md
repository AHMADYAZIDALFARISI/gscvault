# gsc-vault

Arsipir lokal-first untuk data Google Search Console. Satu perintah
untuk menarik histori performa pencarian (klik, impresi, CTR, posisi
per query dan halaman), menyimpannya ke SQLite di komputer sendiri,
dan menjalankan query bawaan: penurunan (decay) dan year-on-year.

Masalah yang dipecahkan: Search Console hanya menyimpan histori
16 bulan, bergulir, tanpa jalan pemulihan. Ekspor antarmuka dibatasi
1.000 baris, dan ekspor massal resmi ke BigQuery hanya berjalan
maju sejak diaktifkan, tanpa backfill. gsc-vault menarik histori
yang masih tersedia lewat API (gratis) dan menyimpannya sendiri,
sebelum jendela 16 bulan itu menggesernya pergi.

## Instalasi

Butuh Python 3.10+. Tidak ada dependensi lain (hanya standard library).

```sh
pip install .
```

Setelah instalasi, perintah yang tersedia adalah `gscvault`.
Tanpa instalasi pun bisa: `python -m gscvault ...` dari direktori repo.

## Setup (sekali saja)

gsc-vault membaca data lewat Search Console API dengan OAuth
read-only. Client id/secret TIDAK disertakan di repo; kamu membuat
sendiri di akun Google-mu:

1. Buka Google Cloud Console, buat project baru (atau pakai yang ada).
2. Di APIs & Services > Library, aktifkan **Google Search Console API**.
3. Di APIs & Services > Credentials, buat **OAuth client ID**
   bertipe **Desktop app**.
4. Jalankan auth dengan client id/secret itu:

```sh
export GSCVAULT_CLIENT_ID="..."
export GSCVAULT_CLIENT_SECRET="..."
gscvault auth
```

Browser akan meminta izin akses read-only ke Search Console.
Token disimpan di `~/.config/gscvault/token.json` dengan chmod 600
dan di-refresh otomatis saat kedaluwarsa. Client id/secret juga
bisa diberikan lewat flag `--client-id` / `--client-secret`.

Catatan: gsc-vault hanya bisa membaca properti Search Console yang
sudah kamu verifikasi di akun Google-mu. Properti orang lain tidak
bisa diakses.

## Pakai

```sh
gscvault sites
# daftar properti Search Console milikmu

gscvault backfill --site https://example.com/
# tarik histori per hari, default 16 bulan ke belakang.
# Berhenti otomatis di 3 hari lalu (latensi data Google 2-3 hari).
# Bila terputus, jalankan lagi: hari yang sudah tersimpan dilewati.

gscvault backfill --site sc-domain:example.com --months 6

gscvault snapshot --site https://example.com/
# tarik inkremental hari-hari terbaru yang belum tersimpan.
# Cocok dipasang di cron harian.

gscvault status
# cakupan data per situs: rentang tanggal, jumlah hari, jumlah baris

gscvault status --site https://example.com/

gscvault decay --site https://example.com/ --days 30
# query/page yang kliknya menurun: 30 hari terakhir vs 30 hari sebelumnya

gscvault yoy --site https://example.com/ --days 30
# rentang 30 hari tahun ini vs rentang yang sama tahun lalu
```

Data tersimpan di `~/.config/gscvault/gscvault.db` (SQLite).
Path database bisa diubah dengan flag `--db`, path token dengan
flag `--token-file`. File database dan token sengaja dikecualikan
dari git (lihat `.gitignore`).

Skema tabel `rows`: site, search_type, date, query, page, clicks,
impressions, ctr, position. Kamu bisa query langsung dengan sqlite3.

Kode keluar: `0` kalau berhasil, `1` kalau API/jaringan gagal,
`2` kalau argumen, kredensial, atau token tidak lengkap.

## Batas API yang dihormati

- 25.000 baris per request (dengan paginasi `startRow`).
- 50.000 baris per hari per situs per jenis pencarian. gsc-vault
  menghitung pemakaian harian dan berhenti otomatis bila batas
  tercapai; progres per hari sudah tersimpan, jadi lanjutkan besok.
- 1.200 query per menit per situs. Request gsc-vault berjalan
  sekuensial dengan jeda singkat, jauh di bawah batas ini.

## Limitations (baca sebelum memakai)

- **Backfill properti besar makan banyak hari.** Batas 50.000
  baris/hari/situs berarti backfill 16 bulan untuk situs besar
  tidak selesai dalam satu run. Ini batas Google, bukan bug.
  Jalankan `backfill` berulang sampai semua hari tersimpan.
- **Query anonim dihilangkan Google.** Query bervolume rendah
  tidak muncul sebagai baris, meski total klik/impresi memuatnya.
  Jadi jumlah baris tidak sama dengan total, dan tidak ada alat
  apa pun yang bisa memulihkan query anonim itu.
- **Latensi data 2-3 hari.** Data terbaru yang tersedia biasanya
  2-3 hari ke belakang; karena itu `backfill` dan `snapshot`
  berhenti di 3 hari lalu.
- **Retensi 16 bulan.** API tidak bisa menjangkau data lebih tua
  dari 16 bulan. Kalau backfill baru dimulai hari ini, histori
  sebelum itu sudah hilang permanen.
- **Gesekan setup.** Kamu harus membuat sendiri Cloud project,
  OAuth client Desktop, dan mengaktifkan Search Console API
  (langkah-langkah di atas). Tanpa itu, `auth` tidak bisa jalan.
- **Bukan pengganti BigQuery bulk export.** Ekspor resmi ke
  BigQuery tidak punya batas baris harian dan cocok untuk situs
  besar yang mau memakai GCP. Yang tidak dimiliki ekspor itu
  adalah backfill: menurut sumber Oktober 2026 (OWOX, DadSEO,
  month17, searchconsoletools), ekspor BigQuery bersifat
  forward-only, mulai mengumpulkan sejak tanggal diaktifkan,
  tanpa backfill 16 bulan. gsc-vault mengisi celah itu, dengan
  imbalan batas baris harian di atas.
- **Belum diuji OAuth pada properti nyata oleh pembuatnya.**
  Alur OAuth yang dipakai sama dengan perkakas OSS lain, tetapi
  pengujian end-to-end pada properti milikmu tetap menjadi
  langkah validasi pertama setelah instalasi.

## Lisensi

MIT. Lihat `LICENSE`.
