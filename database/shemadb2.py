import sqlite3
import os
import sys

def export_full_schema_and_data(db_path, output_file=None):
    """
    SQLite veritabanının TAM şemasını ve TÜM verilerini çıkarır.
    """
    # DB dosyasını kontrol et
    if not os.path.exists(db_path):
        print(f"❌ HATA: '{db_path}' dosyası bulunamadı!")
        print(f"   Mevcut dizin: {os.getcwd()}")
        print("   Mevcut .db dosyaları:")
        for f in os.listdir('.'):
            if f.endswith('.db') or f.endswith('.sqlite') or f.endswith('.sqlite3'):
                print(f"     - {f}")
        return False
    
    if not os.path.isfile(db_path):
        print(f"❌ HATA: '{db_path}' bir dosya değil!")
        return False
    
    # Çıktı dosyası belirtilmemişse otomatik oluştur
    if output_file is None:
        base_name = os.path.splitext(db_path)[0]
        output_file = f"{base_name}_full_dump.sql"
    
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write("-- =============================================\n")
            f.write("-- TAM VERİTABANI ŞEMASI VE VERİLER\n")
            f.write(f"-- Kaynak: {db_path}\n")
            f.write(f"-- Tarih: {os.path.getmtime(db_path)}\n")
            f.write("-- =============================================\n\n")
            
            # 1. Tüm tabloların CREATE TABLE ifadeleri
            cursor.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name")
            tables = cursor.fetchall()
            
            if not tables:
                print(f"⚠️  Uyarı: '{db_path}' içinde hiç tablo bulunamadı!")
                conn.close()
                return False
            
            for table_name, create_sql in tables:
                if create_sql:
                    f.write(f"-- Tablo: {table_name}\n")
                    f.write(create_sql)
                    f.write(";\n\n")
            
            # 2. Tüm indeksler
            cursor.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY name")
            indexes = cursor.fetchall()
            for idx_name, idx_sql in indexes:
                f.write(f"-- Index: {idx_name}\n")
                f.write(idx_sql)
                f.write(";\n\n")
            
            # 3. Tüm trigger'lar
            cursor.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND sql IS NOT NULL ORDER BY name")
            triggers = cursor.fetchall()
            for trig_name, trig_sql in triggers:
                f.write(f"-- Trigger: {trig_name}\n")
                f.write(trig_sql)
                f.write(";\n\n")
            
            # 4. Tüm view'ler
            cursor.execute("SELECT name, sql FROM sqlite_master WHERE type='view' AND sql IS NOT NULL ORDER BY name")
            views = cursor.fetchall()
            for view_name, view_sql in views:
                f.write(f"-- View: {view_name}\n")
                f.write(view_sql)
                f.write(";\n\n")
            
            # 5. TÜM veriler (INSERT INTO)
            f.write("-- =============================================\n")
            f.write("-- VERİLER\n")
            f.write("-- =============================================\n\n")
            
            total_rows = 0
            for table_name, _ in tables:
                cursor.execute(f"SELECT COUNT(*) FROM {table_name}")
                row_count = cursor.fetchone()[0]
                
                if row_count == 0:
                    continue
                
                cursor.execute(f"PRAGMA table_info({table_name})")
                columns = cursor.fetchall()
                col_names = [col[1] for col in columns]
                
                cursor.execute(f"SELECT * FROM {table_name}")
                rows = cursor.fetchall()
                
                f.write(f"-- {table_name} tablosu ({row_count} satır)\n")
                for row in rows:
                    f.write(f"INSERT INTO {table_name} ({','.join(col_names)}) VALUES (")
                    f.write(','.join([repr(val) if val is not None else 'NULL' for val in row]))
                    f.write(");\n")
                f.write("\n")
                total_rows += row_count
            
            conn.close()
            
            print(f"✅ Başarılı! Çıktı: {output_file}")
            print(f"   Tablo sayısı: {len(tables)}")
            print(f"   Toplam satır: {total_rows}")
            
            size = os.path.getsize(output_file)
            if size > 1024*1024:
                print(f"   Dosya boyutu: {size/(1024*1024):.2f} MB")
            else:
                print(f"   Dosya boyutu: {size/1024:.2f} KB")
            
            return True
            
    except sqlite3.Error as e:
        print(f"❌ SQLite Hatası: {e}")
        return False
    except Exception as e:
        print(f"❌ Genel Hata: {e}")
        return False

if __name__ == "__main__":
    # Kullanıcıdan DB dosyasını al
    if len(sys.argv) > 1:
        db_file = sys.argv[1]
    else:
        db_file = input("📁 Veritabanı dosya adını girin (örn: veritabani.db): ").strip()
    
    if not db_file:
        print("❌ Dosya adı girilmedi!")
        sys.exit(1)
    
    # Çıktı dosyası isteğe bağlı
    if len(sys.argv) > 2:
        output = sys.argv[2]
    else:
        output = None
    
    export_full_schema_and_data(db_file, output)
