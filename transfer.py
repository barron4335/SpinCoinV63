import requests
import json
import time
import socket
import ssl
from urllib3.poolmanager import PoolManager
from requests.adapters import HTTPAdapter

# SSL Adapter - TLS versiyonunu zorla
class TLSAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        kwargs['ssl_version'] = ssl.PROTOCOL_TLSv1_2
        return super().init_poolmanager(*args, **kwargs)

# DNS çözümlemesini dene
def resolve_dns():
    try:
        # Önce Python'un DNS'ini dene
        ip = socket.gethostbyname('faucetpay.io')
        print(f"✅ DNS çözümleme başarılı: faucetpay.io -> {ip}")
        return True
    except Exception as e:
        print(f"⚠️ DNS çözümleme başarısız: {e}")
        print("💡 Hosts dosyasına IP ekleniyor...")
        try:
            # Hosts dosyasına manuel ekle (geçici)
            with open('/data/data/com.termux/files/usr/etc/hosts', 'a') as f:
                f.write('\n104.21.67.212 faucetpay.io\n')
                f.write('172.67.190.82 faucetpay.io\n')
            print("✅ Hosts dosyasına eklendi")
            return True
        except:
            print("❌ Hosts dosyasına eklenemedi")
            return False

# DNS çözümlemesini dene
resolve_dns()

BASE_URL = "https://faucetpay.io"
BALANCES_URL = f"{BASE_URL}/app-api/wallet/balances"
TRANSFER_URL = f"{BASE_URL}/app-api/transfer/send"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://faucetpay.io/wallet",
    "Origin": "https://faucetpay.io",
    "Content-Type": "application/json",
    "Connection": "keep-alive",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
}

def create_session():
    """Özel session oluştur"""
    session = requests.Session()
    
    # TLS adapter ekle
    session.mount('https://', TLSAdapter())
    
    # Header'ları set et
    session.headers.update(HEADERS)
    
    return session

def cookie_string_to_dict(cookie_string):
    cookies = {}
    for item in cookie_string.split(';'):
        item = item.strip()
        if '=' in item:
            key, val = item.split('=', 1)
            cookies[key.strip()] = val.strip()
    return cookies

def get_balance(cookie_dict):
    try:
        session = create_session()
        
        print("🔄 API'ye bağlanılıyor...")
        response = session.get(
            BALANCES_URL,
            cookies=cookie_dict,
            timeout=30
        )
        
        print(f"📊 HTTP Durum Kodu: {response.status_code}")
        
        if response.status_code == 401:
            print("❌ Oturum geçersiz! Cookie'ler süresi dolmuş olabilir.")
            print("💡 Tarayıcıdan https://faucetpay.io/wallet adresine girip cookie'leri yeniden kopyalayın.")
            return None
            
        response.raise_for_status()
        data = response.json()
        
        print("📊 API Yanıtı:", json.dumps(data, indent=2))
        
        for item in data:
            if item.get("coin") == "SOL" or item.get("coin") == "sol":
                return float(item.get("balance", 0.0))
        
        print("🔍 Mevcut coin'ler:")
        for item in data:
            print(f"  - {item.get('coin')}: {item.get('balance')}")
        return 0.0
        
    except requests.exceptions.SSLError as e:
        print(f"⚠️ SSL Hatası: {e}")
        print("💡 SSL hatası için alternatif deneniyor...")
        # SSL hatasında verify=False ile dene
        try:
            response = requests.get(
                BALANCES_URL,
                headers=HEADERS,
                cookies=cookie_dict,
                timeout=30,
                verify=False
            )
            if response.status_code == 200:
                data = response.json()
                for item in data:
                    if item.get("coin") == "SOL" or item.get("coin") == "sol":
                        return float(item.get("balance", 0.0))
        except:
            pass
        raise
        
    except requests.exceptions.RequestException as e:
        print(f"⚠️ API bağlantı hatası: {e}")
        raise

def send_transfer(cookie_dict, recipient, amount):
    payload = {
        "recipient": recipient,
        "coin": "SOL",
        "amount": f"{amount:.8f}"
    }
    print("📤 Transfer isteği:", json.dumps(payload, indent=2))
    
    try:
        session = create_session()
        response = session.post(
            TRANSFER_URL,
            cookies=cookie_dict,
            json=payload,
            timeout=30
        )
        
        print(f"📊 HTTP Durum Kodu: {response.status_code}")
        
        if response.status_code == 401:
            print("❌ Oturum geçersiz! Cookie'ler süresi dolmuş olabilir.")
            return None
            
        response.raise_for_status()
        return response.json()
        
    except requests.exceptions.SSLError as e:
        print(f"⚠️ SSL Hatası: {e}")
        print("💡 SSL hatasında verify=False ile deneniyor...")
        try:
            response = requests.post(
                TRANSFER_URL,
                headers=HEADERS,
                cookies=cookie_dict,
                json=payload,
                timeout=30,
                verify=False
            )
            if response.status_code == 200:
                return response.json()
        except:
            pass
        raise
        
    except requests.exceptions.RequestException as e:
        print(f"⚠️ Transfer hatası: {e}")
        if hasattr(e, 'response') and e.response is not None:
            print("📄 Hata detayı:", e.response.text)
        raise

def main():
    print("=== FaucetPay SOL Transfer Aracı (Termux) ===\n")
    
    print("📌 Cookie string'ini şu formatta girin:")
    print("fp_session=653a26d4514379ab1800a8617ba09966d9dd71ae1a447209b6dcaa658bb378a9;fp_display_currency=USD\n")
    
    # Cookie al
    sender_cookie_str = input("Gönderen hesabın cookie bilgisini yapıştır: ").strip()
    sender_cookie = cookie_string_to_dict(sender_cookie_str)
    
    print(f"\n🔑 Cookie bilgisi: {sender_cookie}")
    
    # Alıcı email
    recipient_email = input("Alıcı e-posta adresini gir: ").strip()
    
    print("\n⏳ İşlem başlatılıyor...")
    
    try:
        # Bakiyeyi al
        balance = get_balance(sender_cookie)
        
        if balance is None:
            print("\n❌ Bakiye alınamadı. Lütfen:")
            print("1. Tarayıcıdan https://faucetpay.io/wallet adresine gir")
            print("2. Sayfayı yenile (F5)")
            print("3. Cookie-Editor ile cookie'leri yeniden kopyala")
            print("4. Çerezin tamamını kopyala (fp_session ve diğerleri)")
            return
            
        print(f"✅ Gönderen hesaptaki SOL bakiyesi: {balance}")
        
        if balance <= 0:
            print("⚠️ Bakiye sıfır veya negatif. Transfer yapılmadı.")
            return
        
        # Transfer miktarı
        print(f"\n📤 Maksimum {balance} SOL gönderebilirsiniz.")
        amount_input = input("Göndermek istediğiniz miktarı girin (tümü için Enter): ").strip()
        
        if amount_input:
            try:
                amount = float(amount_input)
                if amount > balance:
                    print(f"⚠️ {amount} SOL bakiyeden fazla. Maksimum {balance} SOL gönderebilirsiniz.")
                    return
                if amount <= 0:
                    print("⚠️ Geçerli bir miktar girin.")
                    return
            except ValueError:
                print("⚠️ Geçerli bir sayı girin.")
                return
        else:
            amount = balance
        
        # Onay
        print(f"\n📤 {amount} SOL -> {recipient_email} gönderilecek.")
        onay = input("Onaylıyor musunuz? (Evet/Hayır): ").strip().lower()
        if onay != "evet":
            print("❌ İşlem iptal edildi.")
            return
        
        # Transfer
        print("\n🔄 Transfer işlemi başlatılıyor...")
        print("⏳ Lütfen bekleyin...")
        
        result = send_transfer(sender_cookie, recipient_email, amount)
        
        if result is None:
            print("\n❌ Transfer başarısız oldu.")
            return
            
        print("\n🎉 Transfer BAŞARILI!")
        print(f"📨 Gönderilen Miktar: {amount} SOL")
        print("📄 API Yanıtı:", json.dumps(result, indent=2))
        
    except Exception as e:
        print(f"\n❌ Hata oluştu: {e}")
        print("\n💡 Çözüm önerileri:")
        print("1. VPN'i kapatıp dene (bazen VPN SSL'i bozar)")
        print("2. Farklı bir VPN sunucusu seç")
        print("3. WiFi'den 4G/5G'ye geç")
        print("4. Termux'u yeniden başlat")
        print("5. Cookie'leri tarayıcıdan yeniden kopyala")

if __name__ == "__main__":
    # SSL uyarılarını kapat
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    main()
