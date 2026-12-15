#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import sqlite3
import os

# Mevcut veritabanının doğru yolu (botun çalıştığı dizine göre ayarla)
# Varsayalım ki bot dosyası /storage/emulated/0/Download/spincoin/ içinde
# ve veritabanı /storage/emulated/0/Download/spincoin/database/spincoin.db
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'spincoin.db')  # Eğer bu dosya database klasöründe ise yolu düzelt

# Eğer yukarıdaki gibi olmazsa, aşağıdaki gibi sabit bir yol da deneyebilirsin:
# DB_PATH = "/storage/emulated/0/Download/spincoin/database/spincoin.db"

if not os.path.exists(DB_PATH):
    print(f"❌ Veritabanı bulunamadı: {DB_PATH}")
    print("Lütfen doğru yolu manuel olarak DB_PATH değişkenine yaz.")
    exit(1)

def print_table_info(conn, table_name):
    cursor = conn.cursor()
    print("\n" + "="*100)
    print(f"📊 TABLO: {table_name.upper()}")
    print("="*100)

    # Şema
    cursor.execute(f"PRAGMA table_info({table_name})")
    columns = cursor.fetchall()
    print("\n🔹 Sütun Bilgileri:")
    print(f"{'ID':<4} | {'Sütun Adı':<20} | {'Veri Tipi':<15} | {'Null':<6} | {'Varsayılan':<15} | {'PK':<4}")
    print("-"*85)
    for col in columns:
        cid, name, ctype, notnull, dflt_value, pk = col
        print(f"{cid:<4} | {name:<20} | {ctype:<15} | {'Evet' if notnull else 'Hayır':<6} | {str(dflt_value):<15} | {'Evet' if pk else 'Hayır':<4}")

    # Örnek veriler (ilk 5 kayıt)
    cursor.execute(f"SELECT * FROM {table_name} LIMIT 5;")
    rows = cursor.fetchall()
    print("\n🔹 Örnek Veriler (İlk 5 Kayıt):")
    if rows:
        col_names = [description[0] for description in cursor.description]
        print(" | ".join(col_names))
        print("-"*100)
        for row in rows:
            formatted = []
            for item in row:
                if isinstance(item, str) and len(item) > 50:
                    formatted.append(item[:50] + "...")
                else:
                    formatted.append(str(item))
            print(" | ".join(formatted))
    else:
        print("  (Tablo boş)")

    # Toplam kayıt sayısı
    cursor.execute(f"SELECT COUNT(*) FROM {table_name}")
    count = cursor.fetchone()[0]
    print(f"\n📈 Toplam Kayıt Sayısı: {count}")

def main():
    print("🕵️ MEVCUT SPINCOIN VERİTABANI OKUMA")
    print(f"📁 Veritabanı Yolu: {DB_PATH}")
    print(f"⏰ Zaman: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Tüm tabloları listele
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
    tables = cursor.fetchall()

    if not tables:
        print("❌ Hiç tablo yok.")
    else:
        for (table_name,) in tables:
            print_table_info(conn, table_name)

    conn.close()
    print("\n✅ İşlem tamamlandı.")

if __name__ == "__main__":
    from datetime import datetime
    main()
