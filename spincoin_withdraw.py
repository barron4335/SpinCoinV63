# ============================================================
# SpinCoin Withdraw Script v3
# - Email ile giriş (kullanıcı fark etmez)
# - Puan (value) input olarak alınır
# - Sadece SOL çekimi
# - Tarihler dinamik
# ============================================================

import json
import time
import base64
from datetime import datetime, timedelta
from typing import Optional

import requests


# ═══════════════════════════════════════════════════════════
# EXCEPTIONS
# ═══════════════════════════════════════════════════════════
class SpinCoinError(Exception):
    pass


# ═══════════════════════════════════════════════════════════
# ANA CLIENT
# ═══════════════════════════════════════════════════════════
class SpinCoin:
    BASE_URL    = "https://spincoin.appmobile.top"
    GRAPHQL_URL = f"{BASE_URL}/graphql"
    SIGNUP_URL  = f"{BASE_URL}/api/v1/users/signupFaucetPay"

    WEBVIEW_UA = (
        "Mozilla/5.0 (Linux; Android 15; SM-A055F Build/AP3A.240905.015.A2; wv) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
        "Chrome/153.0.8010.39 Mobile Safari/537.36"
    )
    OKHTTP_UA = "okhttp/4.12.0"

    # Rate limit: 30 istek/60sn → pay bırak
    RATE_MAX    = 25
    RATE_WINDOW = 60.0

    # Sabit alanlar
    TYPE_WALLET      = "FP"                 # FaucetPay
    TOKEN_RECAPTCHA  = "token_recaptcha"    # literal! doğrulanmıyor
    TARGET_SIGLA     = "SOL"                # sadece SOL

    # ──────────────────────────────────────────────────────
    def __init__(self, verbose: bool = True):
        self.token: Optional[str] = None
        self.user_id: Optional[str] = None
        self.user_email: Optional[str] = None
        self.coin_id: Optional[str] = None
        self.address: Optional[str] = None

        self.verbose = verbose
        self.session = requests.Session()
        self._req_times: list[float] = []

        self.session.headers.update({
            "accept": "*/*",
            "content-type": "application/json",
            "user-agent": self.WEBVIEW_UA,
            "origin": self.BASE_URL,
            "referer": f"{self.BASE_URL}/dashboard",
            "x-requested-with": "com.spincoin.appmobile.top",
            "sec-ch-ua": '"Android WebView";v="153", "Not_A Brand";v="8", "Chromium";v="153"',
            "sec-ch-ua-mobile": "?1",
            "sec-ch-ua-platform": '"Android"',
            "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        })

    # ──────────────────────────────────────────────────────
    # Log & throttle
    # ──────────────────────────────────────────────────────
    def _log(self, *a):
        if self.verbose:
            print("[SpinCoin]", *a)

    def _throttle(self):
        now = time.time()
        self._req_times = [t for t in self._req_times
                           if now - t < self.RATE_WINDOW]
        if len(self._req_times) >= self.RATE_MAX:
            wait = self.RATE_WINDOW - (now - self._req_times[0]) + 0.5
            self._log(f"⏳ Rate-limit: {wait:.1f}s bekleniyor...")
            time.sleep(wait)
            return self._throttle()
        self._req_times.append(now)

    def _gql(self, op: str, query: str, variables: dict = None) -> dict:
        self._throttle()
        r = self.session.post(self.GRAPHQL_URL, json={
            "operationName": op,
            "variables": variables or {},
            "query": query,
        }, timeout=30)
        if r.status_code == 429:
            raise SpinCoinError("HTTP 429 — rate limit aşıldı")
        r.raise_for_status()
        data = r.json()
        if "errors" in data:
            raise SpinCoinError(f"GraphQL: {data['errors']}")
        return data

    @staticmethod
    def decode_jwt(token: str) -> dict:
        b64 = token.split(".")[1]
        b64 += "=" * (-len(b64) % 4)
        return json.loads(base64.urlsafe_b64decode(b64))

    # ══════════════════════════════════════════════════════════
    # 1) LOGIN — email → user_id → JWT
    # ══════════════════════════════════════════════════════════
    def login(self, email: str) -> str:
        self.user_email = email
        self._log(f"🔑 Login: {email}")

        # — Adım 1: signupFaucetPay (email → user_id) —
        self._throttle()
        r = self.session.post(
            self.SIGNUP_URL,
            json={"email": email, "up": True},
            headers={"user-agent": self.OKHTTP_UA},
            timeout=30
        )
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "success":
            raise SpinCoinError(f"signupFaucetPay fail: {data}")

        self.user_id = data["data"]["user"]["_id"]
        self._log(f"   ✅ user_id = {self.user_id}")

        # — Adım 2: register (user_id → JWT) —
        query = """
        mutation register($input: UserInput) {
          register(input: $input) {
            token status refresh_token __typename
          }
        }
        """
        variables = {
            "input": {
                "username": "username",
                "email": self.user_id,
                "password": "123",
                "ref": "",
                "token_recaptcha": self.TOKEN_RECAPTCHA,
                "last_url": "no-refe",
            }
        }
        data = self._gql("register", query, variables)
        self.token = data["data"]["register"]["token"]
        self.session.headers["authorization"] = f"Bearer {self.token}"

        payload = self.decode_jwt(self.token)
        self._log(f"   ✅ JWT alındı")
        self._log(f"   ✅ JWT.id    = {payload['id']}")
        self._log(f"   ✅ JWT.email = {payload.get('email')}")
        self._log(f"   ✅ JWT.exp   = {datetime.fromtimestamp(payload['exp'])}")

        return self.token

    # ══════════════════════════════════════════════════════════
    # 2) SOL COIN ID'SİNİ KEŞFET
    # ══════════════════════════════════════════════════════════
    def discover_sol_id(self) -> str:
        self._log(f"🪙 {self.TARGET_SIGLA} coin_id aranıyor...")
        query = """
        query getTypeCoinAll {
          getTypeCoinAll {
            id name sigla value id_coin
            __typename
          }
        }
        """
        data = self._gql("getTypeCoinAll", query)
        coins = data["data"]["getTypeCoinAll"]

        for c in coins:
            if c["sigla"].upper() == self.TARGET_SIGLA:
                self.coin_id = c["id"]
                self._log(f"   ✅ {c['sigla']} id = {c['id']} "
                          f"(fiyat: {c.get('value')})")
                return self.coin_id

        available = [c["sigla"] for c in coins]
        raise SpinCoinError(f"{self.TARGET_SIGLA} bulunamadı. "
                            f"Mevcut: {available}")

    # ══════════════════════════════════════════════════════════
    # 3) KULLANICI BİLGİSİ + ADDRESS
    # ══════════════════════════════════════════════════════════
    def fetch_user(self) -> dict:
        self._log("👤 getUser...")
        query = """
        query getUser {
          getUser {
            id username email admin status
            balance credits address_fp
            xp level next_level total_earn
            __typename
          }
        }
        """
        data = self._gql("getUser", query)
        u = data["data"]["getUser"]

        # Address belirle
        self.address = (u.get("address_fp") or "").strip() or self.user_email

        self._log(f"   username   = {u['username']}")
        self._log(f"   balance    = {u['balance']}")
        self._log(f"   credits    = {u['credits']}")
        self._log(f"   address_fp = {u.get('address_fp')!r}")
        self._log(f"   → address  = {self.address}")
        return u

    # ══════════════════════════════════════════════════════════
    # 4) WITHDRAW (sadece SOL)
    # ══════════════════════════════════════════════════════════
    def withdraw(self, value: int) -> dict:
        if not self.token:
            raise SpinCoinError("Önce login() çağır")
        if not self.coin_id:
            raise SpinCoinError("Önce discover_sol_id() çağır")
        if not self.address:
            raise SpinCoinError("Önce fetch_user() çağır")
        if value <= 0:
            raise SpinCoinError(f"value pozitif olmalı (verilen: {value})")

        self._log(f"💸 Withdraw {value} → {self.TARGET_SIGLA} "
                  f"({self.coin_id}) → {self.address}")

        query = """
        mutation withdraw($input: WithdrawInput) {
          withdraw(input: $input) {
            id status createAt date_send value address
            currency type_wallet hash __typename
          }
        }
        """
        variables = {
            "input": {
                "address": self.address,
                "value": value,
                "token_recaptcha": self.TOKEN_RECAPTCHA,
                "id": self.coin_id,
                "type_wallet": self.TYPE_WALLET,
            }
        }
        data = self._gql("withdraw", query, variables)
        w = data["data"]["withdraw"]

        self._log(f"   ✅ Withdraw OK")
        self._log(f"   id       = {w['id']}")
        self._log(f"   status   = {w['status']}")
        self._log(f"   value    = {w['value']} {w['currency']}")
        self._log(f"   address  = {w['address']}")
        self._log(f"   hash     = {w['hash']}")
        return w

    # ══════════════════════════════════════════════════════════
    # 5) HISTORY (tarihler dinamik)
    # ══════════════════════════════════════════════════════════
    def history(self,
                limit: int = 10,
                days_back: int = 180,
                sigla: str = "ALL",
                status: int = 2) -> dict:
        """
        Tarihler dinamik:
        - filterDate     = bugün - days_back
        - filterDateLast = bugün
        """
        today = datetime.now()
        date_from = (today - timedelta(days=days_back)).strftime("%Y-%m-%d")
        date_to   = today.strftime("%Y-%m-%d")

        self._log(f"📜 History {date_from} → {date_to} ({sigla})")

        query = """
        query getWithdraw($offset: Int, $limit: Int, $filterStatus: Int,
                          $filterDate: String, $filterDateLast: String,
                          $sigla: String) {
          getWithdraw(offset: $offset, limit: $limit, filterStatus: $filterStatus,
                      filterDate: $filterDate, filterDateLast: $filterDateLast,
                      sigla: $sigla) {
            withdraw {
              id status createAt date_send value address currency
              type_wallet hash id_type_coin __typename
            }
            total
            first_withdral { createAt __typename }
            __typename
          }
        }
        """
        variables = {
            "offset": 0,
            "limit": limit,
            "filterStatus": status,
            "filterDate": date_from,
            "filterDateLast": date_to,
            "sigla": sigla,
        }
        data = self._gql("getWithdraw", query, variables)
        return data["data"]["getWithdraw"]

    # ══════════════════════════════════════════════════════════
    # 6) TAM AKIŞ — tek çağrıda her şey
    # ══════════════════════════════════════════════════════════
    def setup(self, email: str) -> "SpinCoin":
        """Login + SOL keşfi + user fetch — tek satır."""
        self.login(email)
        self.discover_sol_id()
        self.fetch_user()
        return self


# ═══════════════════════════════════════════════════════════
# INTERAKTIF ÇALIŞTIRICI
# ═══════════════════════════════════════════════════════════
def interactive():
    print("=" * 60)
    print("  SpinCoin Withdraw — SOL")
    print("=" * 60)

    # ── 1) Email ──
    while True:
        email = input("\n📧 Kullanıcı email: ").strip()
        if "@" in email and "." in email:
            break
        print("   ❌ Geçersiz email")

    client = SpinCoin()

    # ── Login + keşif ──
    try:
        client.setup(email)
    except Exception as e:
        print(f"\n❌ Setup hatası: {e}")
        return

    # ── Mevcut bakiye ──
    try:
        u = client.fetch_user()
        print(f"\n💰 Mevcut bakiye : {u['balance']}")
        print(f"   Credits       : {u['credits']}")
        print(f"   Çekim adresi  : {client.address}")
        print(f"   Coin          : {client.TARGET_SIGLA}")
    except Exception as e:
        print(f"⚠️ Bakiye alınamadı: {e}")

    # ── 2) Puan ──
    while True:
        try:
            raw = input(f"\n💵 Çekilecek puan (value): ").strip()
            value = int(raw)
            if value <= 0:
                print("   ❌ Pozitif olmalı")
                continue
            break
        except ValueError:
            print("   ❌ Sayı gir")

    # ── 3) Onay ──
    print("\n" + "─" * 60)
    print(f"  Kullanıcı : {email}")
    print(f"  Adres     : {client.address}")
    print(f"  Coin      : {client.TARGET_SIGLA}")
    print(f"  Puan      : {value}")
    print("─" * 60)
    confirm = input("Onayla? (e/h): ").strip().lower()
    if confirm != "e":
        print("❌ İptal edildi.")
        return

    # ── 4) Çekim ──
    try:
        result = client.withdraw(value)
        print("\n" + "=" * 60)
        print("  ✅ ÇEKİM BAŞARILI")
        print("=" * 60)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"\n❌ Çekim hatası: {e}")
        return

    # ── 5) Son 5 çekimi göster ──
    try:
        print("\n📜 Son çekimler:")
        h = client.history(limit=5)
        print(f"   Toplam: {h['total']}")
        for w in h["withdraw"]:
            dt = datetime.fromtimestamp(int(w["createAt"]) / 1000)
            print(f"   {dt:%Y-%m-%d %H:%M} | "
                  f"{w['value']:>6} {w['currency']:5} | "
                  f"{w['address']} | status={w['status']}")
    except Exception as e:
        print(f"⚠️ History alınamadı: {e}")


# ═══════════════════════════════════════════════════════════
# TOPLU KULLANICI MODU (bonus)
# ═══════════════════════════════════════════════════════════
def bulk_withdraw(jobs: list[tuple[str, int]]):
    """
    jobs = [
        ("user1@gmail.com", 1000),
        ("user2@gmail.com", 2500),
        ("user3@gmail.com", 500),
    ]
    """
    results = []
    for email, value in jobs:
        print(f"\n{'═' * 60}")
        print(f"  🎯 {email} → {value} puan")
        print(f"{'═' * 60}")
        try:
            c = SpinCoin(verbose=True)
            c.setup(email)
            w = c.withdraw(value)
            results.append({"email": email, "ok": True, "withdraw": w})
            print(f"✅ {email} tamamlandı")
        except Exception as e:
            results.append({"email": email, "ok": False, "error": str(e)})
            print(f"❌ {email} başarısız: {e}")

    print(f"\n{'=' * 60}")
    print("  ÖZET")
    print(f"{'=' * 60}")
    ok = sum(1 for r in results if r["ok"])
    print(f"  Başarılı: {ok}/{len(results)}")
    for r in results:
        if r["ok"]:
            w = r["withdraw"]
            print(f"  ✅ {r['email']:35} → {w['value']} {w['currency']}")
        else:
            print(f"  ❌ {r['email']:35} → {r['error']}")
    return results


# ═══════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════
if __name__ == "__main__":
    interactive()

    # ── Toplu kullanım örneği (yorumlu) ──
    # bulk_withdraw([
    #     ("user1@gmail.com", 1000),
    #     ("user2@gmail.com", 2500),
    # ])
