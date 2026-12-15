import requests
import json
import time
import random

# ---- Sabitler ----
BASE_URL = "https://expressapi-jbi3p35njq-uc.a.run.app"

# Yetkilendirme token'ı (sabit)
AUTH_TOKEN = (
    "Bearer eyJhbGciOiJSUzI1NiIsImtpZCI6IjI0N2Y4MDYwMDM5YjVmNDBkOTQ5NjkzOGJiMTg5NzA2ZWY4ODkzM2QiLCJ0eXAiOiJKV1QifQ.eyJuYW1lIjoiQ2VicmFpbCBUb2t5ZXIiLCJwaWN0dXJlIjoiaHR0cHM6Ly9saDMuZ29vZ2xldXNlcmNvbnRlbnQuY29tL2EvQUNnOG9jTGNYRnNaMTF1OTNKQnQzV2NhWkE2dWZ0QXdzTnhqSzJQbVhYTmx2dzhfaDluTE53PXM5Ni1jIiwiaXNzIjoiaHR0cHM6Ly9zZWN1cmV0b2tlbi5nb29nbGUuY29tL3J1bWJhbmdhcHBzLWEwNTZhIiwiYXVkIjoicnVtYmFuZ2FwcHMtYTA1NmEiLCJhdXRoX3RpbWUiOjE3ODg0MDE4MzMsInVzZXJfaWQiOiJjWk1ydGFXUklpVHpscUtsbWlGeU5XeHRwVzQyIiwic3ViIjoiY1pNcnRhV1JJaVR6bHFLbG1pRnlOV3h0cFc0MiIsImlhdCI6MTc4ODQ1NjA4MSwiZXhwIjoxNzg4NDU5NjgxLCJlbWFpbCI6ImNlYnJhaWx0b2t5ZXJAZ21haWwuY29tIiwiZW1haWxfdmVyaWZpZWQiOnRydWUsImZpcmViYXNlIjp7ImlkZW50aXRpZXMiOnsiZ29vZ2xlLmNvbSI6WyIxMDg3NTE5MTk2Nzk0MTI3MDg5NjUiXSwiZW1haWwiOlsiY2VicmFpbHRva3llckBnbWFpbC5jb20iXX0sInNpZ25faW5fcHJvdmlkZXIiOiJnb29nbGUuY29tIn19.ANBI9Dy5a69995l_gVOBziOD-opG3_kR7oyoBc3_MzWJRzryeFWJvlRy3P9JEpyLottnw-MPptysIFEWl6ujdJnCPLudoInNLwpKwjVbCwPNf0Z0deaREBhQ7XOZkZNJt5iTw5txyQ9SGGoFtHlFvMea-uko-RMWwHOEfsgxI4FCKVPehEfhEuk-aLLHyT3mS1VFvHUbIbyYg3lj03S1O2Yu5BevdGLsQVcl4_8ljER9EUffN4AkAIld3EJ4hTjWrA-Jy5ktL6PwhwwIvLFaoFdNst7AqoZFsbbWZBGtaXnT1j-cGewwOXGeeNgqA9la5vhdBQh9kI--ot8qYwRMMw"
)

HEADERS = {
    "User-Agent": "Dart/3.9 (dart:io)",
    "Accept-Encoding": "gzip",
    "Content-Type": "application/json",
    "authorization": AUTH_TOKEN,
}

# ---- İstek fonksiyonları ----
def get_global_transactions():
    url = f"{BASE_URL}/puzzle/getGlobalTransactions"
    payload = {"app": "flowersaw", "limit": 15}
    resp = requests.post(url, data=json.dumps(payload), headers=HEADERS)
    return resp

def get_special_tasks():
    url = f"{BASE_URL}/puzzle/getSpecialTasks"
    payload = {"app": "flowersaw", "type": "spinner"}
    resp = requests.post(url, data=json.dumps(payload), headers=HEADERS)
    return resp

def add_score(timer: str):
    url = f"{BASE_URL}/puzzle/addUltimatePuzzleScore"
    payload = {
        "app": "flowersaw",
        "isRewsAdLoaded": True,
        "timer": timer,
        "points": 15000,
        "title": "Faucet",
        "version": 10714.0,
        "type": "spinner",
    }
    resp = requests.post(url, data=json.dumps(payload), headers=HEADERS)
    return resp

# ---- Ana döngü ----
def main_loop():
    # 1. istek: Global transactions
    r1 = get_global_transactions()
    print(f"[1] getGlobalTransactions -> {r1.status_code} {r1.text[:200]}")

    time.sleep(3)  # ilk 3 istek arası 3 saniye

    # 2. istek: Special tasks
    r2 = get_special_tasks()
    print(f"[2] getSpecialTasks -> {r2.status_code} {r2.text[:200]}")

    time.sleep(3)

    # 3. istek: timer7
    r3 = add_score("timer7")
    print(f"[3] addScore(timer7) -> {r3.status_code} {r3.text[:200]}")

    # 4–8. istekler: timer8, timer9, timer10, timer11, timer12
    # aralarında 60–90 saniye rastgele bekleme
    for timer in ["timer8", "timer9", "timer10", "timer11", "timer12"]:
        wait = random.randint(60, 90)
        print(f"  {timer} için {wait} saniye bekleniyor...")
        time.sleep(wait)

        r = add_score(timer)
        print(f"[+] addScore({timer}) -> {r.status_code} {r.text[:200]}")

# ---- Sonsuz döngü ----
while True:
    print("\n=== Yeni döngü başlıyor ===")
    main_loop()

    # Tüm istekler bittikten sonra 8 dakika 55 saniye = 535 saniye bekle
    print("\nDöngü tamamlandı, 535 saniye bekleniyor...")
    time.sleep(535)
