#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import requests
import json

# !!! KENDİ TOKEN'INI BURAYA YAZ !!!
AUTHORIZATION = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6IjY4NTZmYTQyM2E0NGRjYzE0ZDZlMzJhOCIsInVzZXJuYW1lIjoiYmFycm9uc29mdHdhcmVzOTIiLCJlbWFpbCI6ImJhcnJvbnNvZnR3YXJlczkyQGdtYWlsLmNvbSIsImFkbWluIjpmYWxzZSwiaWF0IjoxNzU0MTY3Nzk0LCJleHAiOjE5MTE5NTU3OTR9.EhjZknV0RdsNYvUqxHA0Lsz6YzUHG8lRqivMX5cKMj4"

url = "https://spincoin.appmobile.top/graphql"

payload = {
    "operationName": "earnRollGame",
    "variables": {"token": "token_recaptcha"},
    "query": """mutation earnRollGame($token: String) {
  earnRollGame(token: $token) {
    user {
      id
      balance
      credits
      username
      email
      admin
      status
      createAt
      log
      xp
      level
      next_level
      bonus_level
      address_fp
      bonus_loyalty
      total_earn
      statistics_earn {
        id
        clicks
        total
        __typename
      }
      __typename
    }
    result
    spin {
      spinOne
      spinTwo
      __typename
    }
    notification
    __typename
  }
}"""
}

headers = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 12; SM-A226B Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/101.0.4951.61 Mobile Safari/537.36",
    "Accept-Encoding": "gzip, deflate",
    "Content-Type": "application/json",
    "authorization": AUTHORIZATION,
    "origin": "https://spincoin.appmobile.top",
    "x-requested-with": "com.spincoin.appmobile.top",
    "sec-fetch-site": "same-origin",
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
    "referer": "https://spincoin.appmobile.top/dashboard",
    "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
}

try:
    response = requests.post(url, json=payload, headers=headers, timeout=30)
    print("Status Code:", response.status_code)
    
    if response.status_code == 200:
        data = response.json()
        print("\n📦 Tüm Yanıt:")
        print(json.dumps(data, indent=2, ensure_ascii=False))
        
        # data kontrolü
        if data and 'data' in data and data['data']:
            earn_data = data['data'].get('earnRollGame')
            
            if earn_data is not None:
                print(f"\n🎰 Çark Sonucu: {earn_data.get('result')}")
                print(f"💰 Bakiye: {earn_data.get('user', {}).get('balance')}")
                print(f"⭐ XP: {earn_data.get('user', {}).get('xp')}")
                print(f"📈 Level: {earn_data.get('user', {}).get('level')}")
                spin = earn_data.get('spin', {})
                print(f"🌀 spinOne: {spin.get('spinOne')}, spinTwo: {spin.get('spinTwo')}")
                print(f"📝 Notification: {earn_data.get('notification')}")
                
                # Başarılı mı kontrol et
                if earn_data.get('result') is not False and earn_data.get('result') is not None:
                    print("\n✅ Spin BAŞARILI!")
                else:
                    print("\n❌ Spin BAŞARISIZ!")
            else:
                print("\n⚠️ earnRollGame null döndü! Muhtemelen spin hakkı bitti.")
                print("   Yanıt:", json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print("\n⚠️ Beklenmeyen yanıt formatı!")
            print("   Yanıt:", json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print("\n❌ HTTP Hata Kodu:", response.status_code)
        print("Yanıt:", response.text)
        
except Exception as e:
    print("❌ Hata:", e)
