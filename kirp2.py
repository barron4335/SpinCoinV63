#!/usr/bin/env python3
import subprocess
import time
import sys
import os
import re
import json
from PIL import Image
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
import socket

DEVICE_ID = "0.0.0.0:10000"
SCREENSHOT_LOCAL = "screenshot.png"
CROPPED_LOCAL = "cropped.png"

# Koordinatları saklamak için
coordinates = []
coords_lock = threading.Lock()


class CoordinateHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global coordinates
        
        if self.path == '/':
            # Ana sayfa - koordinat seçme
            html = '''
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <title>Koordinat Seçici</title>
                <style>
                    body { margin: 0; padding: 20px; font-family: Arial; text-align: center; background: #000; color: #fff; }
                    img { max-width: 100%; height: auto; border: 1px solid #555; cursor: crosshair; }
                    #info { padding: 20px; font-size: 18px; background: #222; margin-top: 10px; border-radius: 10px; }
                    #coords { font-size: 24px; color: #0f0; }
                    .selected { color: #0f0; }
                </style>
            </head>
            <body>
                <h2 id="title">📍 Nokta 1: Sol üst köşeyi tıkla</h2>
                <img src="/image" id="image" onclick="getCoords(event)">
                <div id="info">
                    <div id="coords">Koordinat: (0, 0)</div>
                    <div id="status" style="color: #ff0;">1. noktayı seç...</div>
                </div>
                <script>
                    let points = [];
                    let img = document.getElementById('image');
                    let coordsDiv = document.getElementById('coords');
                    let statusDiv = document.getElementById('status');
                    let title = document.getElementById('title');
                    
                    function getCoords(event) {
                        let rect = img.getBoundingClientRect();
                        let x = Math.round((event.clientX - rect.left) * (img.naturalWidth / rect.width));
                        let y = Math.round((event.clientY - rect.top) * (img.naturalHeight / rect.height));
                        
                        coordsDiv.textContent = `Koordinat: (${x}, ${y})`;
                        
                        if (points.length === 0) {
                            points.push(x, y);
                            statusDiv.textContent = `✅ 1. nokta: (${x}, ${y}) - Şimdi 2. noktayı seç`;
                            title.textContent = '📍 Nokta 2: Sağ alt köşeyi tıkla';
                            document.getElementById('image').style.borderColor = '#0f0';
                        } else {
                            points.push(x, y);
                            statusDiv.textContent = `✅ 2. nokta: (${x}, ${y})`;
                            title.textContent = '✅ Tamamlandı!';
                            document.getElementById('image').style.borderColor = '#f00';
                            
                            // Koordinatları gönder
                            fetch(`/save?x1=${points[0]}&y1=${points[1]}&x2=${points[2]}&y2=${points[3]}`);
                            statusDiv.textContent = `✅ Koordinatlar kaydedildi: (${points[0]},${points[1]}) - (${points[2]},${points[3]})`;
                        }
                    }
                </script>
            </body>
            </html>
            '''
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.end_headers()
            self.wfile.write(html.encode())
            
        elif self.path == '/image':
            # Resmi gönder
            try:
                with open(SCREENSHOT_LOCAL, 'rb') as f:
                    img_data = f.read()
                self.send_response(200)
                self.send_header('Content-type', 'image/png')
                self.end_headers()
                self.wfile.write(img_data)
            except:
                self.send_response(404)
                self.end_headers()
                
        elif self.path.startswith('/save'):
            # Koordinatları kaydet
            global coordinates
            params = self.path.split('?')[1]
            pairs = params.split('&')
            data = {}
            for pair in pairs:
                key, val = pair.split('=')
                data[key] = int(val)
            
            with coords_lock:
                coordinates = [data['x1'], data['y1'], data['x2'], data['y2']]
            
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'OK')
            
        else:
            self.send_response(404)
            self.end_headers()
    
    def log_message(self, format, *args):
        pass  # Sessiz ol


def get_local_ip():
    """Cihazın yerel IP'sini al."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        return "127.0.0.1"


def take_screenshot():
    """Ekran görüntüsü al."""
    print("📸 Ekran görüntüsü alınıyor...")
    
    if os.path.exists(SCREENSHOT_LOCAL):
        os.remove(SCREENSHOT_LOCAL)
    
    result = subprocess.run(
        f"adb -s {DEVICE_ID} exec-out screencap -p > {SCREENSHOT_LOCAL}",
        shell=True, capture_output=True, text=True
    )
    
    if result.returncode != 0 or not os.path.exists(SCREENSHOT_LOCAL) or os.path.getsize(SCREENSHOT_LOCAL) == 0:
        print("❌ Ekran görüntüsü alınamadı!")
        return False
    
    print(f"✅ Ekran görüntüsü alındı")
    return True


def crop_image(x1, y1, x2, y2):
    """Görüntüyü kırp ve geçici dosyaya kaydet."""
    if not os.path.exists(SCREENSHOT_LOCAL):
        print(f"❌ {SCREENSHOT_LOCAL} bulunamadı!")
        return False
    
    try:
        img = Image.open(SCREENSHOT_LOCAL)
        img_w, img_h = img.size
        
        left = max(0, min(x1, x2))
        top = max(0, min(y1, y2))
        right = min(img_w, max(x1, x2))
        bottom = min(img_h, max(y1, y2))
        
        if right <= left or bottom <= top:
            print("❌ Geçersiz kırpma alanı!")
            return False
        
        cropped = img.crop((left, top, right, bottom))
        cropped.save(CROPPED_LOCAL)
        
        print(f"✂️ Kırpma başarılı: {right-left}x{bottom-top} piksel")
        print(f"   Geçici kaydedildi: {CROPPED_LOCAL}")
        return True
        
    except Exception as e:
        print(f"❌ Kırpma hatası: {e}")
        return False


def get_user_input():
    """Kullanıcıdan dosya adı ve klasör seçimi al."""
    print("\n" + "="*60)
    print("📁 DOSYA KAYIT AYARLARI")
    print("="*60)
    
    # 1. Dosya adını al
    print("\n📝 Dosya adını girin (uzantısız, sadece isim):")
    while True:
        filename = input("👉 ").strip()
        if filename:
            # Geçersiz karakterleri temizle
            filename = re.sub(r'[\\/:*?"<>|]', '_', filename)
            print(f"   ✅ Dosya adı: {filename}.png")
            break
        else:
            print("   ❌ Boş isim olamaz! Tekrar girin.")
    
    # 2. Klasörleri listele
    print("\n📂 Mevcut klasörler:")
    current_dir = os.getcwd()
    folders = []
    
    # Tüm klasörleri topla
    try:
        all_items = os.listdir(current_dir)
        for item in all_items:
            item_path = os.path.join(current_dir, item)
            if os.path.isdir(item_path):
                folders.append(item)
    except:
        pass
    
    if not folders:
        print("   ⚠️ Hiç klasör bulunamadı! Ana dizine kaydedilecek.")
        target_dir = current_dir
    else:
        # Klasörleri numaralandır
        print("   0) Ana dizin (kaydetme klasörü seçme)")
        for i, folder in enumerate(folders, 1):
            print(f"   {i}) {folder}")
        
        # Kullanıcıdan seçim al
        print("\n📌 Kaydedilecek klasörü seçin (rakam girin):")
        while True:
            try:
                choice = input("👉 ").strip()
                if choice == "0":
                    target_dir = current_dir
                    print(f"   ✅ Ana dizin seçildi: {current_dir}")
                    break
                else:
                    idx = int(choice) - 1
                    if 0 <= idx < len(folders):
                        target_dir = os.path.join(current_dir, folders[idx])
                        print(f"   ✅ Klasör seçildi: {target_dir}")
                        break
                    else:
                        print(f"   ❌ Geçersiz seçim! 0 ile {len(folders)} arasında girin.")
            except ValueError:
                print("   ❌ Lütfen rakam girin!")
            except KeyboardInterrupt:
                print("\n❌ İptal edildi.")
                sys.exit(1)
    
    # 3. Tam dosya yolunu oluştur
    final_path = os.path.join(target_dir, f"{filename}.png")
    
    # 4. Dosya var mı kontrol et
    if os.path.exists(final_path):
        print(f"\n⚠️ {filename}.png zaten mevcut!")
        overwrite = input("   Üzerine yazmak istiyor musunuz? (e/h): ").strip().lower()
        if overwrite != 'e' and overwrite != 'evet':
            print("❌ İptal edildi.")
            sys.exit(1)
    
    return final_path


def save_final_image(source_path, target_path):
    """Kırpılan görüntüyü hedefe kopyala."""
    try:
        # Hedef klasörü oluştur (yoksa)
        target_dir = os.path.dirname(target_path)
        os.makedirs(target_dir, exist_ok=True)
        
        # Kopyala
        import shutil
        shutil.copy2(source_path, target_path)
        
        print(f"\n✅ Dosya kaydedildi: {target_path}")
        print(f"   Boyut: {os.path.getsize(target_path)} bayt")
        return True
    except Exception as e:
        print(f"❌ Kaydetme hatası: {e}")
        return False


def main():
    global coordinates
    
    print("🔍 Cihaz bağlantısı kontrol ediliyor...")
    devices_output = subprocess.run("adb devices", shell=True, capture_output=True, text=True).stdout
    
    if DEVICE_ID not in devices_output:
        print(f"❌ Cihaz {DEVICE_ID} bağlı değil!")
        print("   Lütfen 'adb connect 0.0.0.0:10000' ile bağlanın.")
        sys.exit(1)
    
    print(f"✅ Cihaz bağlı: {DEVICE_ID}")
    
    # Önce dosya bilgilerini al
    target_path = get_user_input()
    
    # Ekran görüntüsü al
    print("\n📸 Ekran görüntüsü alınıyor...")
    if not take_screenshot():
        sys.exit(1)
    
    # IP'yi al
    ip = get_local_ip()
    port = 8080
    
    print("\n" + "="*60)
    print("🌐 KOORDİNAT SEÇME ARACI")
    print("="*60)
    print(f"\n📱 Telefonunun tarayıcısından şu adrese git:")
    print(f"   http://{ip}:{port}")
    print("\n📍 1. Sol üst köşeye tıkla")
    print("📍 2. Sağ alt köşeye tıkla")
    print("\n⏳ Sunucu başlatılıyor...")
    
    # Sunucuyu başlat
    server = HTTPServer(('0.0.0.0', port), CoordinateHandler)
    
    # Ayrı thread'de çalıştır
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    
    print(f"✅ Sunucu çalışıyor: http://{ip}:{port}")
    print("\n⏳ Koordinatların gelmesi bekleniyor... (60 saniye timeout)")
    
    # Koordinatları bekle
    timeout = 60
    start_time = time.time()
    
    while len(coordinates) < 4:
        if time.time() - start_time > timeout:
            print("\n⏰ Zaman aşımı!")
            server.shutdown()
            sys.exit(1)
        time.sleep(0.5)
    
    x1, y1, x2, y2 = coordinates
    server.shutdown()
    
    print(f"\n📊 Alınan koordinatlar:")
    print(f"   Sol üst: ({x1}, {y1})")
    print(f"   Sağ alt: ({x2}, {y2})")
    print(f"   Boyut: {abs(x2-x1)}x{abs(y2-y1)} piksel")
    
    # Tekrar screenshot al (güncel)
    print("\n📸 Güncel ekran görüntüsü alınıyor...")
    if not take_screenshot():
        sys.exit(1)
    
    # Kırp
    print("\n" + "="*60)
    if crop_image(x1, y1, x2, y2):
        # Kırpılan dosyayı hedefe kaydet
        if save_final_image(CROPPED_LOCAL, target_path):
            # Geçici dosyayı sil
            try:
                os.remove(CROPPED_LOCAL)
                os.remove(SCREENSHOT_LOCAL)
            except:
                pass
            
            print("\n" + "="*60)
            print("✅ TAMAMLANDI!")
            print(f"   Kırpılan görüntü: {target_path}")
            print("="*60)
        else:
            print("\n❌ Kaydetme başarısız!")
    else:
        print("\n❌ Kırpma başarısız!")


if __name__ == "__main__":
    main()
