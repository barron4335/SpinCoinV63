import requests
import json
import time
from datetime import datetime

# Flask API adresi
FLASK_API_URL = "http://localhost:5000/api"
# Uzaktan kullanım için: "https://collectible-stepfatherly-sammie.ngrok-free.app/api"

def get_gmails_from_api():
    """API'den tüm mailleri çek"""
    try:
        response = requests.get(f"{FLASK_API_URL}/gmails", timeout=10)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"API Hatası: {response.status_code}")
            return []
    except Exception as e:
        print(f"API Bağlantı Hatası: {e}")
        return []

def get_coins_from_api(gmail_id=None):
    """API'den coinleri çek"""
    try:
        response = requests.get(f"{FLASK_API_URL}/coins", timeout=10)
        if response.status_code == 200:
            coins = response.json()
            if gmail_id:
                return [c for c in coins if c['gmail_id'] == gmail_id]
            return coins
        else:
            print(f"API Hatası: {response.status_code}")
            return []
    except Exception as e:
        print(f"API Bağlantı Hatası: {e}")
        return []

def save_request_to_api(gmail_id, coin_id, balance_received, current_balance, status, response_data):
    """İsteği API'ye kaydet - Anlık bakiye ile"""
    now = datetime.now()
    
    data = {
        'gmail_id': gmail_id,
        'coin_id': coin_id,
        'request_date': now.strftime('%Y-%m-%d'),
        'request_time': now.strftime('%H:%M:%S'),
        'balance_received': int(balance_received),
        'current_balance': int(current_balance),  # Anlık toplam bakiye
        'status': status,
        'response_data': response_data
    }
    
    try:
        response = requests.post(f"{FLASK_API_URL}/requests", json=data, timeout=10)
        return response.status_code == 201
    except Exception as e:
        print(f"API Kayıt Hatası: {e}")
        return False

def send_to_external_api(gid, coinid, bakiye):
    """7. Aşama: Kendi API'ne istek gönder"""
    external_url = "https://collectible-stepfatherly-sammie.ngrok-free.dev/"
    
    payload = {
        'gid': gid,
        'coinid': coinid,
        'bakiye': int(bakiye)
    }
    
    try:
        response = requests.post(external_url, json=payload, timeout=5)
        print(f"Harici API yanıtı: {response.status_code}")
        return True
    except Exception as e:
        print(f"Harici API hatası: {e}")
        return False

def get_gmail_data_from_api(gmail_id):
    """API'den gmail bilgilerini al"""
    gmails = get_gmails_from_api()
    for g in gmails:
        if g['id'] == gmail_id:
            return g
    return None

def get_coin_data_from_api(coin_id):
    """API'den coin bilgilerini al"""
    coins = get_coins_from_api()
    for c in coins:
        if c['id'] == coin_id:
            return c
    return None

def send_spincoin_request(gmail_id, coin_id, current_total, i=1):
    """
    7. Aşama: SpinCoin API'ye istek gönder
    """
    
    gmail = get_gmail_data_from_api(gmail_id)
    coin = get_coin_data_from_api(coin_id)
    
    if not gmail or not coin:
        print("Hata: Gmail veya Coin bulunamadı")
        return False, current_total
    
    print(f"\n=== İstek {i} ===")
    print(f"Mevcut Bakiye: {int(current_total)}")
    
    url = "https://spincoin.appmobile.top/graphql"
    
    payload = {
        "operationName": "earnRollGame",
        "variables": {
            "token": gmail.get('token') or "token_recaptcha"
        },
        "query": "mutation earnRollGame($token: String) {\n  earnRollGame(token: $token) {\n    user {\n      id\n      balance\n      credits\n      username\n      email\n      admin\n      status\n      createAt\n      log\n      xp\n      level\n      next_level\n      bonus_level\n      address_fp\n      bonus_loyalty\n      total_earn\n      statistics_earn {\n        id\n        clicks\n        total\n        __typename\n      }\n      __typename\n    }\n    result\n    spin {\n      spinOne\n      spinTwo\n      __typename\n    }\n    notification\n    __typename\n  }\n}\n"
    }
    
    headers = {
        'User-Agent': "Mozilla/5.0 (Linux; Android 12; SM-A226B Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/101.0.4951.61 Mobile Safari/537.36",
        'Accept-Encoding': "gzip, deflate",
        'Content-Type': "application/json",
        'authorization': gmail.get('auth_header') or "Bearer token_buraya",
        'origin': "https://spincoin.appmobile.top",
        'x-requested-with': "com.spincoin.appmobile.top",
        'sec-fetch-site': "same-origin",
        'sec-fetch-mode': "cors",
        'sec-fetch-dest': "empty",
        'referer': "https://spincoin.appmobile.top/dashboard",
        'accept-language': "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
    }
    
    try:
        response = requests.post(url, data=json.dumps(payload), headers=headers)
        
        if response.status_code != 200:
            print(f"Hata: HTTP {response.status_code}")
            save_request_to_api(gmail_id, coin_id, 0, current_total, f'http_error_{response.status_code}', 
                             {'error': f'HTTP {response.status_code}'})
            return False, current_total
            
        data = json.loads(response.text)
        
        if data.get("data") and data["data"].get("earnRollGame"):
            username = data["data"]["earnRollGame"]["user"]["username"]
            balance = data["data"]["earnRollGame"]["user"]["balance"]
            xp = data["data"]["earnRollGame"]["user"]["xp"]
            next_level = data["data"]["earnRollGame"]["user"]["next_level"]
            level = data["data"]["earnRollGame"]["user"]["level"]
            
            print(f"{i}. İstek Gönderildi.")
            print(f"Username: {username}")
            print(f"Gelen Bakiye: {balance}")
            print(f"{xp} / {next_level} şuanki level {level}")
            print("-" * 30)
            
            # Yeni bakiyeyi hesapla
            received = int(float(balance))
            new_total = current_total + received
            
            response_data = {
                'username': username,
                'balance': balance,
                'xp': xp,
                'next_level': next_level,
                'level': level
            }
            
            save_request_to_api(gmail_id, coin_id, received, new_total, 'success', response_data)
            send_to_external_api(gmail_id, coin_id, received)
            
            return True, new_total
            
        else:
            print(f"Hata: Beklenmeyen yanıt formatı")
            save_request_to_api(gmail_id, coin_id, 0, current_total, 'error_format', 
                             {'error': 'Beklenmeyen yanıt formatı'})
            return False, current_total
            
    except Exception as e:
        print(f"Beklenmeyen hata: {e}")
        save_request_to_api(gmail_id, coin_id, 0, current_total, 'exception', 
                         {'error': str(e)})
        return False, current_total

def run_batch_requests(gmail_id, coin_id, count=1, delay=1):
    """Birden fazla istek gönder"""
    
    # Başlangıç bakiyesini al
    coin = get_coin_data_from_api(coin_id)
    current_total = int(coin.get('balance', 0)) if coin else 0
    
    print(f"Başlangıç Bakiyesi: {current_total}")
    
    for i in range(1, count + 1):
        success, current_total = send_spincoin_request(gmail_id, coin_id, current_total, i)
        
        if not success:
            print("⚠️ İstek başarısız")
        
        if i < count:
            time.sleep(delay)
    
    print(f"\n✅ TOPLAM {count} İSTEK TAMAMLANDI")
    print(f"💰 Son Bakiye: {int(current_total)}")

def main():
    """Komut satırı arayüzü"""
    print("=" * 60)
    print("  SpinCoin API İstemci")
    print("=" * 60)
    
    gmails = get_gmails_from_api()
    
    if not gmails:
        print("\n❌ API'den veri alınamadı!")
        return
    
    print(f"\n📧 Gmail Hesapları ({len(gmails)} adet):")
    for g in gmails:
        print(f"  ID: {g['id']} | {g['email']}")
    
    try:
        gmail_id = int(input("\n👉 Gmail ID: "))
        
        coins = get_coins_from_api(gmail_id)
        if not coins:
            print("❌ Coin bulunamadı!")
            return
        
        print(f"\n💰 Coinler:")
        for c in coins:
            print(f"  ID: {c['id']} | {c.get('coin_symbol', 'Coin')} | Bakiye: {int(c.get('balance', 0))}")
        
        coin_id = int(input("\n👉 Coin ID: "))
        count = int(input("🔁 Kaç istek? [1]: ") or "1")
        delay = float(input("⏱️ Bekleme (sn) [1]: ") or "1")
        
        run_batch_requests(gmail_id, coin_id, count, delay)
        
    except ValueError:
        print("❌ Geçersiz giriş!")
    except KeyboardInterrupt:
        print("\n🛑 Durduruldu.")

if __name__ == '__main__':
    main()
