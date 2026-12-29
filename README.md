# BISPro Web

BISPro membuat pakan konsentrat prebiotik dari bungkil inti sawit (BIS), produk samping pengolahan minyak sawit. BIS difermentasi dengan mikroba, lalu dihidrolisis dengan enzim β-mananase supaya serat kasarnya turun dan β-manan berubah menjadi prebiotik MOS. Hasilnya dipakai untuk menggantikan 30–50% porsi bungkil kedelai impor dalam ransum. Ada dua varian: ruminansia (sapi, kambing) dan unggas (ayam, bebek).

Slogannya "Protein Lokal, Performa Maksimal". BISPro dikembangkan oleh tim IZIINNNNN dari Universitas Indonesia untuk Business Plan Competition Catalyst Summit 2026.

## Fungsi web

Web ini menampilkan peta untuk dua keperluan:

1. Peternak, koperasi, atau KTT bisa mencari toko dan agen terdekat yang menjual BISPro, lengkap dengan jaraknya dari lokasi mereka.
2. Peta juga menunjukkan lokasi penyedia bahan baku sawit (produsen dan unit pengolahan minyak sawit). Pada tahap awal, pemasok berada di sekitar Bogor, Sukabumi, dan Banten, dekat dengan pilot plant di koridor Bogor–Depok.

Pemasok sengaja dipilih yang dekat supaya ongkos angkut BIS tetap rendah. Peta ini membantu tim memantau sebaran pasar dan pasokan, sekaligus memudahkan pembeli menemukan tempat beli terdekat.

## Versi live

Web ini sudah berjalan di Vercel dan bisa dibuka dari HP atau laptop mana pun tanpa login:

- Halaman utama: https://bisproweb.vercel.app
- Peta: https://bisproweb.vercel.app/location/

Datanya disimpan di database Neon Postgres yang terhubung ke proyek Vercel. 

| Desktop | HP |
|---|---|
| ![Peta BISPro di desktop](docs/img/peta-desktop.png) | ![Peta BISPro di HP](docs/img/peta-hp.png) |

## Menjalankan di lokal

Butuh Python 3.11 atau lebih baru. Di lokal, web memakai SQLite (`db.sqlite3`) dan mode debug.

```bash
python -m venv env
env\Scripts\activate
pip install -r requirements.txt
```

Buat file `.env` di folder proyek yang berisi satu baris:

```
PRODUCTION=False
```

Lalu siapkan database dan jalankan server:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Web bisa dibuka di http://127.0.0.1:8000, peta ada di http://127.0.0.1:8000/location/.

Database yang baru dibuat masih kosong. Ada dua cara mengisinya:

- Data asli: minta folder `data_asli/` ke tim (folder ini tidak ada di git karena bisa berisi nomor HP dan alamat), lalu jalankan `python manage.py impor_lokasi data_asli`. Coba dulu dengan `--dry-run` untuk melihat hasilnya tanpa menyimpan apa pun.
- Data contoh: `python manage.py loaddata contoh_lokasi`. Semua namanya diawali "Contoh".

Tes dijalankan dengan `python manage.py test`.