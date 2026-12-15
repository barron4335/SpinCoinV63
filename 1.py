import requests
import json

url = "https://spincoin.appmobile.top/graphql"

payload = {
  "operationName": "earnRollGame",
  "variables": {
    "token": "token_recaptcha"
  },
  "query": "mutation earnRollGame($token: String) {\n  earnRollGame(token: $token) {\n    user {\n      id\n      balance\n      credits\n      username\n      email\n      admin\n      status\n      createAt\n      log\n      xp\n      level\n      next_level\n      bonus_level\n      address_fp\n      bonus_loyalty\n      total_earn\n      statistics_earn {\n        id\n        clicks\n        total\n        __typename\n      }\n      __typename\n    }\n    result\n    spin {\n      spinOne\n      spinTwo\n      __typename\n    }\n    notification\n    __typename\n  }\n}\n"
}

headers = {
  'User-Agent': "Mozilla/5.0 (Linux; Android 12; ASUS_AI2205_A Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/110.0.5481.154 Mobile Safari/537.36",
  'Accept-Encoding': "gzip, deflate",
  'Content-Type': "application/json",
  'authorization': "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpZCI6IjY4OTc5OGQwMTIwMjk3ODE2YzczNTFiMiIsInVzZXJuYW1lIjoiaGFzYW5odXNleWluZHVyYWsxOTkyNDM0MzE5OTIiLCJlbWFpbCI6Imhhc2FuaHVzZXlpbmR1cmFrMTk5MjQzNDMxOTkyQGdtYWlsLmNvbSIsImFkbWluIjpmYWxzZSwiaWF0IjoxNzc1ODUxMDc0LCJleHAiOjE5MzM2MzkwNzR9.RsFr_5kzq_t1lQBnN48s5W9oZFdogFTjhhbarw_aR5M",
  'origin': "https://spincoin.appmobile.top",
  'x-requested-with': "com.spincoin.appmobile.top",
  'sec-fetch-site': "same-origin",
  'sec-fetch-mode': "cors",
  'sec-fetch-dest': "empty",
  'referer': "https://spincoin.appmobile.top/dashboard",
  'accept-language': "en-US,en;q=0.9"
}

response = requests.post(url, data=json.dumps(payload), headers=headers)

print(response.text)