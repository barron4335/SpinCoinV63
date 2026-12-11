# SpinCoin Automation v63

> **UIAutomator2 + Dinamik JSON + Tek Deneme Reklam + Fail Restart + 3 Aşamalı Reklam**

Android emülatör / fiziksel cihazlar üzerinde **SpinCoin** uygulamasını (`com.spincoin.appmobile.top`) otomatikleştiren; çok hesaplı, proxy destekli, **reklam izleme → spin kazanma → SOL çekim (withdraw)** yapan gelişmiş bir otomasyon botu. Flask tabanlı web dashboard, SQLite hesap havuzu ve MacroDroid uçak modu entegrasyonu içerir.

Bu doküman, orijinal `readme.md`'nin (Kurulum bölümünün 6. adımında `"..."` ile kesilmiş halde) **eksik bölümlerini tamamlar**, mimariyi, sınıf yapısını, veritabanı şemasını ve tüm iş akışlarını **Mermaid diyagramları + ASCII şablonları** ile görselleştirir.

---

## 📋 İçindekiler

1. [Proje Özeti](#1-proje-özeti)
2. [Mimari Genel Bakış](#2-mimari-genel-bakış)
3. [Özellikler](#3-özellikler)
4. [Sistem Gereksinimleri](#4-sistem-gereksinimleri)
5. [Kurulum](#5-kurulum)
6. [Dosya Yapısı](#6-dosya-yapısı)
7. [elements.json Yapılandırması](#7-elementsjson-yapılandırması)
8. [Sınıf Mimarisi](#8-sınıf-mimarisi)
9. [Veritabanı Şeması](#9-veritabanı-şeması)
10. [Ana İş Akışı (run_bot)](#10-ana-iş-akışı-run_bot)
11. [Reklam İzleme Mantığı (v63)](#11-reklam-izleme-mantığı-v63)
12. [Spin & Çekim Mantığı](#12-spin--çekim-mantığı)
13. [Hesap Havuzu & Kilitleme](#13-hesap-havuzu--kilitleme)
14. [Fail Recovery & MacroDroid Status API](#14-fail-recovery--macrodroid-status-api)
15. [JWT Yenileme](#15-jwt-yenileme)
16. [Dashboard (Flask Web Arayüzü)](#16-dashboard-flask-web-arayüzü)
17. [Kullanım](#17-kullanım)
18. [Menü Seçenekleri](#18-menü-seçenekleri)
19. [Yapılandırma Şablonları](#19-yapılandırma-şablonları)
20. [Sık Karşılaşılan Hatalar](#20-sık-karşılaşılan-hatalar)
21. [Güvenlik ve Önemli Notlar](#21-güvenlik-ve-önemli-notlar)
22. [Performans & Ölçeklendirme](#22-performans--ölçeklendirme)
23. [Sürüm Notları (v63)](#23-sürüm-notları-v63)
24. [Kod Analizi & İyileştirme Önerileri](#24-kod-analizi--iyileştirme-önerileri)
25. [Sorumluluk Reddi](#25-sorumluluk-reddi)

---

## 1. Proje Özeti

SpinCoin Automation v63, **tek bir Python sürecinde** hem Android cihaz otomasyonunu hem de web yönetim panelini barındıran bir "faucet/roll" botudur. Çekirdek döngü şu işleri yapar:

1. **Hesap ataması** — SQLite üzerinden boşta bir hesap kilitler (proxy + token + user-agent ile).
2. **Login / kurulum** — Uygulamayı açar, UIAutomator2 ile "Getting Started → email → Login" akışını yürütür.
3. **Reklam izleme** — "See an ad and win +10 spins" butonuna **tek sefer** tıklar; reklam max 200 sn boyunca her 15 sn'de bir **Devam → Close → BACK** döngüsüyle kapatılır.
4. **Spin** — `earnRollGame` GraphQL mutasyonunu 11 kez çağırır, dinamik hedef bakiyeye ulaşana kadar döner.
5. **Çekim** — Eşik (varsayılan 40 000 puan) aşılırsa 3–5 dk "insansı" bekleme sonrası `SpinCoinWithdrawClient` ile SOL çekimi yapar.
6. **Logout & sonraki hesap** — MacroDroid'e "görevler bitti" bildirir, uçak modu sonrası "yeni kullanıcı ver" sinyalini bekler.

| Boyut | Değer |
|---|---|
| **Sürüm** | v63 (v62 üzerine) |
| **Dosya** | `spincoin_v_63.py` (~2 614 satır, tek dosya) |
| **Sınıflar** | 5 (`DatabaseManager`, `SpinCoinWithdrawClient`, `SpinCoinDevice`, `SpinCoinAutomation`, `SpinCoinDashboard`) |
| **Flask Rotası** | 16 adet (`/`, `/login`, `/logout`, `/api/*`) |
| **Veritabanı** | SQLite, 4 tablo (`logs`, `devices`, `daily_stats`, `device_status`) |
| **Hedef Uygulama** | `com.spincoin.appmobile.top` (GraphQL: `https://spincoin.appmobile.top/graphql`) |
| **Çekim Para Birimi** | SOL (Solana) |

---

## 2. Mimari Genel Bakış

Bot, **bir PC/sunucu** üzerinde çalışır ve ADB ile birden fazla Android cihaza/emülatöre bağlanır. Aynı sürecin içinde Flask dashboard (port 5000) çalışır. MacroDroid, cihaz tarafında uçak modu senaryolarını tetikler ve durum API'si üzerinden bot ile el sıkışır.

```mermaid
flowchart LR
    subgraph PC["PC / Sunucu (Python 3.9+)"]
        BOT["SpinCoinAutomation<br/>orchestrator"]
        DBM["DatabaseManager<br/>SQLite"]
        DASH["SpinCoinDashboard<br/>Flask :5000"]
        WCLIENT["SpinCoinWithdrawClient<br/>GraphQL → SOL"]
    end

    subgraph AND["Android Cihaz/Emülatör (ADB)"]
        U2["UIAutomator2 agent"]
        APP["SpinCoin App<br/>com.spincoin.appmobile.top"]
        MACRO["MacroDroid<br/>uçak modu senaryosu"]
    end

    subgraph EXT["Dış Servisler"]
        GQL["SpinCoin GraphQL<br/>api.spincoin.appmobile.top"]
        SOL["Solana FaucetPay<br/>wallet"]
        PROXY["SOCKS5 Proxy"]
    end

    BOT -->|"adb -s"| AND
    BOT -->|"thread per device"| U2
    U2 -->|"elements.json"| APP
    APP -->|"WebView"| GQL
    WCLIENT -->|"socks5"| PROXY --> GQL
    GQL --> SOL
    DASH --> DBM
    BOT --> DBM
    MACRO <-->|"POST/GET /api/status/<name>"| DASH
    DASH -->|"dashboard.html / login.html"| USER["Yönetici (Browser)"]
```

**Bileşen rolleri:**

- **SpinCoinAutomation** — ADB bağlantısı, cihaz nesneleri oluşturma, interaktif menü, thread yönetimi, ^C ile zarif kapanış.
- **SpinCoinDevice** — Cihaz başına bir instance; UIAutomator2 bağlantısı, element bulma, reklam izleme, spin istekleri, withdraw, log.
- **DatabaseManager** — Tüm SQL işlemleri; hesap kilitleme (atomik `UPDATE ... WHERE in_use=0`), log, yedek/geri yükleme.
- **SpinCoinWithdrawClient** — GraphQL üzerinden `login` → `discover_sol_id` → `fetch_user` → `withdraw` akışı; proxy destekli.
- **SpinCoinDashboard** — Flask app; dashboard/login HTML'lerini render eder, 16 REST rotası sunar.

---

## 3. Özellikler

| Özellik | Açıklama | Kod Konumu |
|---------|----------|------------|
| **Çok Cihaz Desteği** | Birden fazla ADB cihazı/emülatör paralel thread ile çalışır | `run_device_thread`, `run_bot` |
| **Hesap Havuzu** | SQLite üzerinden atomik atama, kilitleme (`in_use`, `locked_by`), serbest bırakma | `acquire_account_for_device`, `release_device` |
| **Cihaz Bazlı Atama** | `assigned_device_index` ile hesap→cihaz sabitleme (v3.0 dashboard) | `devices.assigned_device_index` |
| **Proxy / SOCKS5** | Hesap bazlı `proxy_ip`, `proxy_port`, `username`, `password` | `set_proxy`, `send_earn_roll_requests` |
| **UIAutomator2** | Dinamik element bulma (`elements.json`); text & xpath destekli | `click_dynamic_element`, `load_elements` |
| **Reklam İzleme (v63)** | Max 200 sn, her 15 sn **Devam → Close → BACK**; erken app dönüşünde dur | `watch_single_ad` |
| **3 Aşamalı Kapatma** | Devam butonu → Close/Ödül verildi → BACK keyevent | `watch_single_ad` |
| **Tek Deneme Reklam Butonu** | `rek_izle_btn` 1 kez aranır; bulunamazsa fail + app restart | `find_rek_izle_with_recovery` |
| **Fail Recovery** | 5 üst üste fail → MacroDroid'e "reklam izleme olmuyor" bildirimi | `run_single_spin_attempt` |
| **JWT Yenileme** | Lazy login / token refresh; 401/JWT hatasında otomatik; Bearer normalize | `_refresh_token_if_needed`, `normalize_bearer` |
| **Dinamik Hedef** | İlk spin bakiyesine göre hedef hesaplanır (`_compute_dynamic_target`) | `send_earn_roll_requests` |
| **Withdraw** | Eşik üstü bakiyede otomatik çekim (3–5 dk insanı bekleme, MEVCUT token) | `_do_withdraw_with_human_wait` |
| **Flask Dashboard** | Web arayüzü: loglar, istatistik, hesap yönetimi, yedek/geri yükleme | `SpinCoinDashboard` |
| **Status API** | MacroDroid uçak modu entegrasyonu; `last_user_email` takibi | `/api/status/<device_name>` |
| **XML Log** | Hata anında ekran hiyerarşisi kaydı (`xml_logs/`) | `auto_save_xml` |
| **Ekran Görüntüsü** | OpenCV template matching için screenshot + çözünürlük tespiti | `take_screenshot`, `detect_screen_resolution` |
| **Yedek / Geri Yükle** | JSON export/import; bölüm bazlı seçmeli geri yükleme | `get_backup_data`, `import_backup` |
| **İnsansı Beklemeler** | Rastgele uyku (0.8–2.0 sn spin arası, 100–200 sn hesap arası) | `random_sleep`, `random_sleep_long` |
| **Zarif Kapanış** | ^C → ADB disconnect, çekim özeti, thread daemon | `run_bot` KeyboardInterrupt bloğu |

---

## 4. Sistem Gereksinimleri

### Sunucu / PC
- **OS**: Linux (önerilen), Windows (WSL2 / native ADB), macOS
- **Python**: 3.9+
- **ADB**: Android SDK Platform-Tools
- **RAM**: Cihaz başına en az 2 GB önerilir
- **Disk**: Log + XML + screenshot için yeterli alan (cihaz başına ~50 MB/gün)

### Android Cihaz / Emülatör
- Android 8+ (UIAutomator2 uyumlu)
- USB Debugging veya network ADB açık
- SpinCoin uygulaması yüklü (`com.spincoin.appmobile.top`)
- UIAutomator2 agent kurulu (`python -m uiautomator2 init`)
- (Opsiyonel) MacroDroid — uçak modu senaryoları için

### Python Paketleri
```bash
pip install uiautomator2 requests flask opencv-python numpy urllib3
```

| Paket | Kullanım |
|-------|----------|
| `uiautomator2` | Element bulma, tıklama, aktivite kontrolü |
| `requests` | GraphQL spin/withdraw, Status API |
| `flask` | Dashboard web sunucusu |
| `opencv-python` (`cv2`) | Template matching (logout.png vb.) |
| `numpy` | OpenCV görüntü işleme |
| `urllib3` | SSL uyarılarını susturma |

---

## 5. Kurulum

### 5.1 Projeyi hazırla
```bash
# Çalışma dizini (kodda hard-coded)
mkdir -p /storage/emulated/0/Download/spincoin
# veya kendi yolunuza göre spincoin_v_63.py içindeki work_dir değerini değiştirin

# Script ve config
cp spincoin_v_63.py   /path/to/project/
cp elements.json      /path/to/project/      # work_dir altına da kopyalanmalı
cp dashboard.html     /path/to/project/templates/dashboard.html
cp login.html         /path/to/project/templates/login.html
```

> **Önemli**: Kodda `work_dir = "/storage/emulated/0/Download/spincoin"` tanımlı. Emülatör/cihaz tarafında bu yolun var olduğundan emin olun veya kodu kendi yolunuza göre düzenleyin. `elements.json` bu dizin altında aranır.

### 5.2 Python bağımlılıkları
```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install --upgrade pip
pip install uiautomator2 requests flask opencv-python numpy urllib3
```

### 5.3 UIAutomator2 cihaz kurulumu
Her cihaz için bir kez:
```bash
# Cihaz bağlıyken
python -m uiautomator2 init
# veya
adb -s <device_id> shell pm list packages | grep uiautomator
```

### 5.4 ADB bağlantısı
```bash
adb start-server
adb devices
# Network ADB örneği:
adb connect 192.168.1.100:5555
```

### 5.5 Veritabanı
İlk çalıştırmada otomatik oluşur:
```
database/spincoin.db
```
Hesapları Dashboard üzerinden veya doğrudan SQL ile ekleyebilirsiniz. Şema için [Bölüm 9](#9-veritabanı-şeması).

### 5.6 Şablon görselleri (opsiyonel)
Kod bazı yerlerde OpenCV template matching kullanır (örn. logout butonu için).
`work_dir/Pixel_1/` veya `work_dir/1080x2400/` altına `logout.png`, `get_started.png` vb. şablonlar koyabilirsiniz. Çözünürlük `detect_screen_resolution()` ile otomatik tespit edilir.

### 5.7 Kurulum Doğrulama
```bash
# 1) Python ve paketler
python -c "import uiautomator2, requests, flask, cv2, numpy; print('OK')"

# 2) ADB cihaz görünür mü
adb devices   # en az bir cihaz listelenmeli

# 3) UIAutomator2 agent
adb -s <id> shell pm list packages | grep uiautomator

# 4) Dosya yapısı
ls spincoin_v_63.py elements.json templates/dashboard.html templates/login.html

# 5) İlk çalıştırma (sadece dashboard)
python spincoin_v_63.py    # menüden [2] seç
# Tarayıcı: http://localhost:5000  (Admin / 1968Hram)
```

---

## 6. Dosya Yapısı

```
spincoin-project/
├── spincoin_v_63.py            # Ana bot (2 614 satır) — tüm sınıflar tek dosyada
├── elements.json               # Dinamik UI element locators (text/xpath)
├── templates/
│   ├── dashboard.html          # Flask dashboard (Bootstrap 5, 1 651 satır)
│   └── login.html              # Flask login (Bootstrap 5, PWA manifest)
├── database/
│   └── spincoin.db             # SQLite (ilk çalıştırmada otomatik)
├── xml_logs/                   # Hata anında ekran hiyerarşi kayıtları (auto_save_xml)
├── /storage/emulated/0/Download/spincoin/   # work_dir (cihaz tarafında)
│   ├── elements.json           # Cihazda aranan kopya
│   ├── screen_<device>/        # Cihaza ait ekran görüntüleri
│   └── 1080x2400/ veya Pixel_1/# OpenCV şablon görselleri (logout.png vb.)
├── manifest.json               # PWA manifest (login.html referansı)
├── icon-192.png                # PWA ikonu
└── sw.js                       # Service Worker (login.html referansı)
```

> **Not**: `templates/` dizini Flask'ın varsayılan render arama yoludur. `dashboard.html` ve `login.html` burada olmalıdır; aksi halde `render_template()` hata verir.

---

## 7. elements.json Yapılandırması

`elements.json`, UI elementlerini **kod değiştirmeden** güncellemek için kullanılır. `SpinCoinDevice.load_elements()` çalışma dizininden okur; bulunamazsa `get_default_elements()` devreye girer. Her anahtar bir **locator** tanımlar: `type` (`text` | `xpath`) + `value`.

### Mevcut Şablon (v63)

```json
{
  "getting_started_btn": { "type": "text",  "value": "Getting Started" },
  "email_input":         { "type": "text",  "value": "Enter your email FaucetPay" },
  "login_btn":           { "type": "text",  "value": "Login" },
  "rek_izle_btn":        { "type": "text",  "value": "See an ad and win + 10 spins" },
  "logout_btn":          { "type": "xpath", "value": "//*[@package='com.spincoin.appmobile.top' and @clickable='true' and @bounds='[855,1924][1053,2060]']" },
  "devam_btn":           { "type": "text",  "value": "Devam" },
  "close_btn":           { "type": "text",  "value": "Close" },
  "odul_verildi":        { "type": "text",  "value": "Ödül verildi" }
}
```

### Locator Türleri

| `type` | `value` örneği | Çözümleme |
|--------|----------------|-----------|
| `text` | `"Login"` | `self.d(text=value)` — UIAutomator2 text selector |
| `xpath` | `"//*[@package=...]"` | `self.d.xpath(value)` — ekran çözünürlüğüne bağlı bounds |

### Çözümleme Akışı

```mermaid
flowchart TD
    A["click_dynamic_element('rek_izle_btn')"] --> B{"type == 'xpath'?"}
    B -- Evet --> C["d.xpath(value).click(timeout)"]
    B -- Hayır --> D["d(text=value).click(timeout)"]
    C --> E{"Bulundu mu?"}
    D --> E
    E -- Evet --> F["✅ True dön"]
    E -- Hayır --> G{"Yakınındaki reklam butonu denensin mi?"}
    G -- Evet --> H["_click_nearby_ad_button()"]
    G -- Hayır --> I["❌ False dön (fail sayılır)"]
    H --> F
```

> **Uyarı**: `logout_btn` xpath'i **hard-coded bounds** (`[855,1924][1053,2060]`) içerir. Bu çözünürlüğe (1080x2400) özeldir; farklı ekranlarda çalışmaz. Çözünürlük değişince `bounds` güncellenmelidir veya `text` tabanlı locator'a geçilmelidir.

---

## 8. Sınıf Mimarisi

Tek dosyada 5 sınıf. İlişkiler:

```mermaid
classDiagram
    class DatabaseManager {
        +db_path
        +init_database()
        +acquire_account_for_device(device_index, device_id, exclude_emails)
        +release_device(gmail)
        +save_log(log_data)
        +get_logs/get_stats_by_period/get_dashboard_summary
        +add/update/delete_managed_device
        +get_backup_data / preview_backup / import_backup
        +set_device_status / get_device_status
    }
    class SpinCoinWithdrawClient {
        +proxy_ip, proxy_port
        +login(email, db_manager)
        +use_existing_token(email, token)
        +discover_sol_id()
        +fetch_user()
        +withdraw(value)
        -_gql(op, query, variables)
    }
    class SpinCoinDevice {
        +device_id, gmail, authorization
        +proxy_*, user_agent
        +withdraw_threshold
        +status_url
        +rek_izle_fail_count
        +watch_single_ad()
        +send_earn_roll_requests()
        +run_single_spin_attempt()
        +run_loops_with_recovery(cycle_count)
        +_do_withdraw_with_human_wait()
        +click_dynamic_element(element_key)
    }
    class SpinCoinAutomation {
        +db_manager
        +device_objects
        +connect_adb()
        +create_device_objects()
        +collect_status_endpoints()
        +run_bot()
        +full_rest_post()
        +interactive_token_refresh()
        +run()
    }
    class SpinCoinDashboard {
        +app: Flask
        +db: DatabaseManager
        +setup_routes()
        +run(host, port)
    }

    SpinCoinAutomation --> DatabaseManager : kullanır
    SpinCoinAutomation --> SpinCoinDevice : "thread başına 1"
    SpinCoinDevice --> DatabaseManager : "hesap atama / log"
    SpinCoinDevice --> SpinCoinWithdrawClient : "çekimde oluşturur"
    SpinCoinAutomation --> SpinCoinDashboard : "setup_dashboard"
    SpinCoinDashboard --> DatabaseManager : "tüm rotalar"
```

| Sınıf | Satır | Sorumluluk |
|-------|-------|------------|
| `DatabaseManager` | 63–533 | SQLite: şema, migrasyon, hesap kilidi, log, istatistik, yedek |
| `SpinCoinWithdrawClient` | 534–642 | GraphQL withdraw client (proxy destekli) |
| `SpinCoinDevice` | 643–1969 | Cihaz başına otomasyon (en büyük sınıf) |
| `SpinCoinAutomation` | 1970–2392 | Orkestrasyon: ADB, thread, menü |
| `SpinCoinDashboard` | 2393–2614 | Flask app + 16 rota |

---

## 9. Veritabanı Şeması

SQLite veritabanı `database/spincoin.db` altında, 4 tablo:

```mermaid
erDiagram
    devices ||--o{ logs : "gmail → gmail"
    devices ||--o{ device_status : "last_user_email"
    daily_stats }o--|| logs : "özetlenir"

    devices {
        INTEGER id PK
        TEXT gmail UK
        TEXT authorization
        TEXT last_active
        INTEGER total_success
        INTEGER total_failed
        INTEGER in_use          "0=boşta, 1=kilitli"
        TEXT locked_by          "device_id"
        TEXT proxy_ip
        INTEGER proxy_port
        TEXT user_agent
        TEXT proxy_username
        TEXT proxy_password
        INTEGER assigned_device_index "NULL=otomatik"
    }
    logs {
        INTEGER id PK
        TEXT gmail
        TEXT authorization
        TEXT start_time
        TEXT end_time
        TEXT duration
        REAL sol_value
        REAL last_balance
        REAL sol_amount
        INTEGER loop_success
        INTEGER loop_failed
        TEXT status          "COMPLETED/ERROR"
        TEXT error_message
        TEXT device_id
    }
    daily_stats {
        INTEGER id PK
        TEXT date UK
        REAL total_balance
        REAL total_sol
        INTEGER total_success
        INTEGER total_failed
        INTEGER device_count
    }
    device_status {
        TEXT device_name PK
        TEXT status          "görevler bitti / yeni kullanıcı ver / reklam izleme olmuyor / devam et / hesap çalışıyor"
        TEXT last_user_email
        TEXT updated_at
    }
```

### Şablon: Yeni Hesap Kaydı (SQL)

```sql
INSERT INTO devices (gmail, authorization, proxy_ip, proxy_port,
                     proxy_username, proxy_password, user_agent,
                     assigned_device_index)
VALUES (
  'ornek@gmail.com',
  'Bearer eyJhbGciOiJIUzI1NiIs...',   -- normalize_bearer() 'Bearer ' önekini garanti eder
  '157.90.113.23', 9052,
  'proxy_user', 'proxy_pass',
  'Mozilla/5.0 (Linux; Android 12; SM-G998B) ...',
  0                                    -- 0=Cihaz 1, 1=Cihaz 2, NULL=otomatik atama
);
```

### Migrasyon

`_ensure_columns()` çalışırken eksik kolonları otomatik ekler (`in_use`, `locked_by`, `proxy_*`, `assigned_device_index`, `last_user_email`). Eski DB'ler sorunsuz yükseltilir.

---

## 10. Ana İş Akışı (run_bot)

```mermaid
flowchart TD
    START([python spincoin_v_63.py]) --> MENU{"Menü seç<br/>1-5"}
    MENU -->|"1"| RB[run_bot]
    MENU -->|"2"| DASH_ONLY["Sadece Dashboard :5000"]
    MENU -->|"3"| RB
    MENU -->|"4"| FRP["full_rest_post<br/>tüm hesaplara spin"]
    MENU -->|"5"| JWT["interactive_token_refresh"]

    RB --> RST["reset_all_devices<br/>tüm in_use=0"]
    RST --> ADB["connect_adb<br/>adb devices"]
    ADB --> CDO["create_device_objects<br/>her cihaz için SpinCoinDevice"]
    CDO --> SOL["collect_sol_value<br/>1000 puan = ? SOL"]
    SOL --> THR["collect_withdraw_threshold<br/>0 = devre dışı"]
    THR --> SEP["collect_status_endpoints<br/>MacroDroid URL'leri"]
    SEP --> JWTQ{"JWT yenile?<br/>e/h"}
    JWTQ -->|"e"| JWT
    JWTQ -->|"h"| CONF
    JWT --> CONF["Ayarlar özeti"]
    CONF --> THREADS["Thread başlat<br/>her cihaz için run_device_thread"]
    THREADS --> JOIN["thread.join<br/>tüm turlar bitene kadar"]
    JOIN --> DONE([🏁 TAMAMLANDI])

    THREADS -.->|"^C"| KB["KeyboardInterrupt<br/>ADB disconnect + çekim özeti<br/>os._exit(0)"]
```

### Tur Döngüsü (run_loops_with_recovery)

```mermaid
flowchart TD
    T0(["TUR döngüsü başla"]) --> T1["cycle = 1..N"]
    T1 --> ACQ{"acquire_assigned_account<br/>(exclude completed)"}
    ACQ -->|"yok"| FAIL{"consecutive_failures<br/>>= 3?"}
    FAIL -->|"evet"| TCY(["TUR bitti"]) --> NXT{"cycle < N?"}
    FAIL -->|"hayır"| SL["random_sleep_long 15-30s"] --> ACQ
    ACQ -->|"var"| PROXY["set_proxy socks5"]
    PROXY --> LOGIN["_do_initial_login_setup"]
    LOGIN --> SPIN["spin döngüsü:<br/>run_single_spin_attempt"]
    SPIN --> CHK{"last_balance<br/>>= target?"}
    CHK -->|"hayır"| SPIN
    CHK -->|"evet"| WD{"withdraw_threshold<br/>> 0 ve bakiye ≥ eşik?"}
    WD -->|"evet"| WDR["_do_withdraw_with_human_wait<br/>3-5 dk bekle"]
    WD -->|"hayır"| LO
    WDR --> LO["logout_and_cleanup"]
    LO --> LOG["save_log_to_file"]
    LOG --> REL["release_account"]
    REL --> NOTIFY{"status_url<br/>var?"}
    NOTIFY -->|"evet"| NW["_notify_and_wait_for_new_user<br/>MacroDroid uçak modu"]
    NOTIFY -->|"hayır"| WAIT["random 100-200s"]
    NW --> ACQ
    WAIT --> ACQ
    NXT -->|"evet"| T1
    NXT -->|"hayır"| END([📊 SONUÇ])
```

---

## 11. Reklam İzleme Mantığı (v63)

v63'ün en kritik değişikliği reklam izleme algoritmasıdır. **Max 200 saniye**, her **15 saniyede** bir sırayla **Devam → Close → BACK** denenir. Uygulamaya erken dönülürse döngü anında durur.

### Akış Şeması

```mermaid
flowchart TD
    A([watch_single_ad]) --> B["time.sleep(5) reklam yüklenmesi"]
    B --> C{"elapsed >= 200s?"}
    C -->|"evet"| Z(["döngü sonu"])
    C -->|"hayır"| D{"cycle > 1 veya<br/>elapsed >= 12s?"}
    D -->|"evet"| E["get_current_activity<br/>classify_activity"]
    D -->|"hayır"| F
    E --> G{"activity == 'app'?"}
    G -->|"evet"| EARLY([✅ Erken çıkış])
    G -->|"hayır"| F["1) DEVAM<br/>d(text='Devam').exists?"]
    F --> H["_click_nearby_ad_button<br/>veya click_dynamic_element('devam_btn')"]
    H --> I["2) CLOSE / ÖDÜL VERİLDİ<br/>d(text='Close'/'Ödül verildi').exists?"]
    I --> J["click_dynamic_element('close_btn')<br/>veya _click_nearby_ad_button"]
    J --> K["3) BACK<br/>adb shell input keyevent KEYCODE_BACK"]
    K --> L["random_sleep 1-1.8s"]
    L --> M{"activity == 'app'?"}
    M -->|"evet"| EARLY
    M -->|"hayır"| N["sleep min(15, kalan)"]
    N --> C
    Z --> ZZ{"hâlâ reklam?"}
    ZZ -->|"evet"| RST["force_stop_app<br/>restart_app"] --> FAIL([❌ False])
    ZZ -->|"hayır"| OK([✅ True])
```

### 3 Aşamalı Kapatma (Şablon)

```
┌─────────────────────────────────────────────────────────┐
│  Her 15 sn döngüsü:                                      │
│                                                         │
│   Aşama 1 ─ DEVAM                                        │
│   ├─ d(text="Devam").exists?  → evet: tıkla             │
│   │                            → hayır: sağ üst buton   │
│   │                                      (_click_nearby) │
│   ▼                                                     │
│   Aşama 2 ─ CLOSE / ÖDÜL VERİLDİ                        │
│   ├─ d(text="Close"|"Ödül verildi").exists?             │
│   │   → evet: click_dynamic_element("close_btn")        │
│   │   → hayır: yine de sağ üst X dene                   │
│   ▼                                                     │
│   Aşama 3 ─ BACK                                         │
│   └─ adb -s <id> shell input keyevent KEYCODE_BACK      │
│                                                         │
│   Sonra: activity kontrol → app döndüyse ERKEN ÇIKIŞ     │
└─────────────────────────────────────────────────────────┘
```

### Tek Deneme Reklam Butonu (v62'den)

`find_rek_izle_with_recovery(max_attempts=1)`: "See an ad and win + 10 spins" butonu **yalnızca 1 kez** aranır (v57'deki 3'lü deneme kaldırıldı). Bulunamazsa:

1. `rek_izle_fail_count += 1` (1/5)
2. Uygulama `force_stop` + `restart`
3. 5 kez üst üste fail → MacroDroid'e **"reklam izleme olmuyor"** bildirimi → [Bölüm 14](#14-fail-recovery--macrodroid-status-api)

---

## 12. Spin & Çekim Mantığı

### Spin: send_earn_roll_requests

GraphQL `earnRollGame` mutasyonu **11 kez** çağrılır. Hedef, ilk spin'deki bakiyeden dinamik hesaplanır.

```mermaid
sequenceDiagram
    participant DEV as SpinCoinDevice
    participant GQL as SpinCoin GraphQL
    participant DB as DatabaseManager

    DEV->>DEV: ensure_connection + auth kontrol
    DEV->>GQL: POST earnRollGame (Bearer token)
    GQL-->>DEV: 200 { data: { earnRollGame: { result, user.balance } } }

    alt ilk spin
        DEV->>DEV: first_spin_balance = balance
        DEV->>DEV: target_balance = _compute_dynamic_target(balance)
    end

    loop i = 1..11 (success < 10)
        DEV->>GQL: POST earnRollGame
        alt HTTP 401/403 (i==0)
            DEV->>DEV: _refresh_token_if_needed
            DEV->>GQL: POST (yeni token) — continue
        else errors: "no more spins"
            DEV->>DEV: success>0 ise True, değilse fail
        else errors: "deactivated/disabled"
            DEV->>DEV: 🚫 BANLI → fail
        else result başarılı
            DEV->>DEV: success++, last_balance güncelle
        end
        DEV->>DEV: random_sleep 0.8-2.0s
    end
    DEV->>DEV: return success >= 10
```

**Önemli davranışlar:**
- `success_count >= 10` → erken `return True`
- `"no more spins"` + success>0 → `return True`; success==0 → `spin_failed=True`
- `"deactivated"/"disabled"` → banlı, hemen çık
- 401/JWT → ilk seferde otomatik token yenileme (bir kez)

### Çekim: _do_withdraw_with_human_wait

```mermaid
flowchart TD
    A([_do_withdraw_with_human_wait]) --> B{"threshold == 0?"}
    B -->|"evet"| SKIP([atla])
    B -->|"hayır"| C{"gmail withdrawn'da mı?"}
    C -->|"evet"| SKIP
    C -->|"hayır"| D{"last_balance < threshold?"}
    D -->|"evet"| SKIP
    D -->|"hayır"| E["auth kontrol"]
    E --> F["amount = last_balance<br/>sol_amount = amount/1000 * sol_value"]
    F --> G["random 180-300s insanı bekleme<br/>_countdown_wait"]
    G --> H["SpinCoinWithdrawClient oluştur<br/>use_existing_token → discover_sol_id → fetch_user"]
    H --> I["withdraw(amount)"]
    I --> J{"başarılı?"}
    J -->|"evet"| K["withdrawn_emails.add<br/>withdrawn_details[gmail]"] --> OK([✅ True])
    J -->|"hayır"| L{"unauthorized/jwt?"}
    L -->|"evet"| SKIP2([çekim atlandı])
    L -->|"hayır"| ERR([❌ hata kaydı])
```

> **Güvenlik notu**: Çekim **MEVCUT token** ile yapılır (yeni login değil). 3–5 dk bekleme, bot benzeri davranışı gizlemek için "insansı" bir gecikme ekler.

---

## 13. Hesap Havuzu & Kilitleme

Çok cihaz paralel çalışırken aynı hesabın iki cihazda kullanılmasını önlemek için **atomik kilitleme** kullanılır.

```mermaid
stateDiagram-v2
    [*] --> Boşta : "in_use=0"
    Boşta --> Kilitli : "acquire_account_for_device<br/>UPDATE SET in_use=1, locked_by=device_id<br/>WHERE id=? AND in_use=0"
    note right of Kilitli
        assigned_device_index önceliği:
        1) index'e özel boşta hesap
        2) NULL (otomatik) boşta hesap
    end note
    Kilitli --> Çalışıyor : "set_proxy + login + spin"
    Çalışıyor --> Boşta : "release_account<br/>UPDATE SET in_use=0, locked_by=NULL"
    Çalışıyor --> İzole : "isolate_account (16dk)<br/>ban/yorgun hesap"
    İzole --> Boşta : "süre dolunca"
    Boşta --> [*]
```

### Atomiklik

`acquire_account_for_device` aynı `sqlite3.connect(isolation_level='IMMEDIATE')` içinde `SELECT` + `UPDATE ... WHERE in_use=0` yapar. `cursor.rowcount == 0` kontrolü, yarış durumunu (race condition) engeller — iki cihaz aynı anda aynı satırı seçse bile yalnızca biri `rowcount=1` alır.

### İzolasyon (yorgun/ban hesap)

`isolate_account(gmail)` → `isolated_until[gmail] = now + 16dk`. Bu süre içinde `is_account_isolated()` `True` döner ve hesap atlanır.

---

## 14. Fail Recovery & MacroDroid Status API

MacroDroid, Android cihazda uçak modunu aç/kapa yapan bir otomasyon uygulamasıdır. Bot, hesap bitince durum API'sine POST atar; MacroDroid bu sinyali algılayıp uçak modunu tetikler, sonra IP değişince yeni sinyal gönderir.

### Durum Makinesi

```mermaid
stateDiagram-v2
    [*] --> hesap_calisiyor
    hesap_calisiyor --> görevler_bitti : "hesap bitince POST"
    görevler_bitti --> MacroDroid_ucak : "MacroDroid uçak modu 25s+50s"
    MacroDroid_ucak --> yeni_kullanici_ver : "IP değişti, GET poll algılar"
    yeni_kullanici_ver --> hesap_calisiyor : "bot reset + devam"

    hesap_calisiyor --> reklam_izleme_olmuyor : "5 kez fail"
    reklam_izleme_olmuyor --> MacroDroid_ucak2 : "MacroDroid uçak modu 25s"
    MacroDroid_ucak2 --> devam_et : "GET poll algılar"
    devam_et --> hesap_calisiyor : "kaldığı yerden devam"
```

### Sinyal Akışı (Sequence)

```mermaid
sequenceDiagram
    participant BOT as SpinCoinDevice
    participant API as /api/status/<name>
    participant MACRO as MacroDroid
    participant NET as Cihaz Ağı

    Note over BOT,NET: A) Hesap bitince yeni hesap bekleme
    BOT->>API: POST {status:"görevler bitti", last_user_email}
    API-->>BOT: 200 OK
    BOT->>BOT: MacroDroid uçak modu (25s+50s) beklenir
    MACRO->>NET: Uçak modu AÇ→KAPA (IP değişir)
    MACRO->>API: POST {status:"yeni kullanıcı ver"}
    loop her 50s, max 10 dk
        BOT->>API: GET
        API-->>BOT: {status:"yeni kullanıcı ver"}
        BOT->>API: POST {status:"hesap çalışıyor"} (reset)
        BOT->>BOT: ✅ Sonraki hesaba geç
    end

    Note over BOT,NET: B) 5 kez reklam fail
    BOT->>API: POST {status:"reklam izleme olmuyor"}
    MACRO->>NET: Uçak modu 25s
    MACRO->>API: POST {status:"devam et"}
    loop her 50s, max 10 dk
        BOT->>API: GET
        API-->>BOT: {status:"devam et"}
        BOT->>API: POST {status:"hesap çalışıyor"} (reset)
        BOT->>BOT: ✅ Kaldığı yerden devam
    end
```

### Status API Rotaları

| Method | Rota | Açıklama | Auth |
|--------|------|----------|------|
| GET | `/api/status/<device_name>` | Mevcut durumu oku (MacroDroid poll) | Yok |
| POST | `/api/status/<device_name>` | Durum yaz (body JSON veya plain text) | Yok |
| GET | `/api/status` | Tüm cihaz durumlarını listele | Yok |

> **Tasarım notu**: Status rotaları **login_required değildir** — MacroDroid basit HTTP çağrısı yapar. Üretimde IP allow-list veya token önerilir ([Bölüm 21](#21-güvenlik-ve-önemli-notlar)).

### Poll Parametreleri

| Parametre | Değer | Açıklama |
|-----------|-------|----------|
| `poll_interval` | 50 sn | GET sıklığı |
| `max_wait` | 600 sn (10 dk) | Timeout → sonraki hesaba geç |
| Uçak modu bekleme | 25s + 50s | MacroDroid senaryosu |
| Reset sinyali | `"hesap çalışıyor"` | Algılayınca hemen POST |

---

## 15. JWT Yenileme

Token süreleri dolduğunda bot **lazy refresh** yapar: spin isteğinde 401/JWT hatası alınınca (yalnızca ilk seferde) otomatik olarak yenilenir.

```mermaid
flowchart TD
    A([send_earn_roll_requests]) --> B["POST earnRollGame"]
    B --> C{"HTTP 401/403?"}
    C -->|"evet, i==0"| D["_refresh_token_if_needed"]
    C -->|"hayır"| E{"errors: JWT?"}
    D --> F{"yeni token<br/>alındı?"}
    F -->|"evet"| G["header güncelle<br/>continue (retry)"]
    F -->|"hayır"| FAIL([❌ spin_failed])
    E -->|"evet, i==0"| D
    E -->|"hayır"| H["normal işle"]
    C -->|"200"| H
    G --> B
    H --> END([devam])
```

**Bearer normalize:** `normalize_bearer(token)` her zaman `"Bearer xxx"` formatını garanti eder — DB'ye yazarken, header'a koyarken ve karşılaştırırken. `migrate_legacy_data()` + `_normalize_all_tokens()` eski DB'deki tokensız kayıtları düzeltir.

**`interactive_token_refresh`** — Menü [5]: Hesap listesi seçilir, her biri için yeniden login yapılır, yeni token DB'ye yazılır.

---

## 16. Dashboard (Flask Web Arayüzü)

Bootstrap 5 tabanlı responsive panel. `login.html` ile giriş (PWA manifest + service worker), `dashboard.html` ile yönetim.

### Sayfa Yapısı

```mermaid
flowchart LR
    LOGIN["login.html<br/>Admin / 1968Hram"] -->|"POST /login"| SESS["session.logged_in=True"]
    SESS --> DASH["dashboard.html"]
    DASH --> SIDEBAR["Sidebar"]
    SIDEBAR --> S1["Genel Bakış"]
    SIDEBAR --> S2["Loglar"]
    SIDEBAR --> S3["Cihazlar"]
    SIDEBAR --> S4["Veri Yedekle"]
    SIDEBAR --> S5["Çıkış /logout"]
```

### Rota Haritası (16 rota)

| Method | Rota | Auth | İşlev |
|--------|------|------|-------|
| GET | `/` | ✅ | `dashboard.html` render |
| GET/POST | `/login` | ❌ | Login form / doğrula |
| GET | `/logout` | ❌ | Session temizle → login |
| GET/POST | `/api/status/<device_name>` | ❌ | MacroDroid status (Bölüm 14) |
| GET | `/api/status` | ❌ | Tüm cihaz durumları |
| GET | `/api/stats` | ✅ | Periyot bazlı istatistik (`?period=daily`) |
| GET | `/api/logs` | ✅ | Loglar (`?offset&date&gmail`) |
| GET | `/api/devices` | ✅ | Cihaz özeti |
| GET | `/api/log/<id>` | ✅ | Tek log detayı |
| GET | `/api/dashboard-summary` | ✅ | Özet kartlar (toplam log, success, fail, 24s) |
| GET | `/api/managed-devices` | ✅ | Hesap listesi |
| POST | `/api/managed-devices` | ✅ | Yeni hesap ekle |
| PUT | `/api/managed-devices/<id>` | ✅ | Hesap güncelle |
| DELETE | `/api/managed-devices/<id>` | ✅ | Hesap sil |
| GET | `/api/debug/device-distribution` | ✅ | Cihaz bazlı dağılım |
| GET | `/api/backup/export` | ✅ | JSON yedek indir |
| POST | `/api/backup/preview` | ✅ | Geri yükleme önizleme |
| POST | `/api/backup/import` | ✅ | Bölüm bazlı geri yükle |

### Dashboard İstatistik Kartları

| Kart | Veri kaynağı | Anlamı |
|------|--------------|--------|
| Toplam Log | `get_dashboard_summary` | Tüm kayıtlar |
| Başarılı Döngü | `total_loop_success` | Hedefe ulaşan hesap sayısı |
| Başarısız Döngü | `total_loop_failed` | Hedefe ulaşamayan |
| Son 24 Saat | zaman filtresi | Güncel aktivite |

### Log Gruplama (dashboard.html)

Loglar **Ay → Gün → Saat Dilimi** hiyerarşisinde, açılır-kapanır kartlarla gösterilir. Her günde "Çekim Yapıldı (n)" rozeti, her saat diliminde detay modalı vardır.

### Hesap Yönetimi Modalı

Yeni/güncelleme formu alanları: `gmail`, `authorization`, `assigned_device_index` (Cihaz 1/2/.../Otomatik), `proxy_ip`, `proxy_port`, `proxy_username`, `proxy_password`, `user_agent`.

### Yedek / Geri Yükle

- **Export**: `/api/backup/export` → `veriler.json` indir
- **Import**: Dosya seç → `/api/backup/preview` bölüm listesi → seçili bölümleri `/api/backup/import`

---

## 17. Kullanım

### İlk Çalıştırma

```bash
cd /path/to/project
python spincoin_v_63.py
```

İnteraktif menü:

```
======================================================================
SPINCOIN AUTOMATION v63
======================================================================

Seçenekler:
  [1] Bot'u çalıştır (Dashboard ile)
  [2] Sadece Dashboard
  [3] Sadece Bot
  [4] Bütün Hesaplara Spin At
  [5] JWT Yenileme (hesap seçmeli)

Seçiminiz:
```

### Önerilen Akış (Yeni Kurulum)

1. **[2] Sadece Dashboard** → `http://localhost:5000` → Admin/1968Hram ile giriş
2. **Cihazlar** sekmesi → hesapları ekle (gmail, token, proxy, cihaz ataması)
3. ADB cihazları bağla: `adb connect <ip>:5555`
4. **[1] Bot'u çalıştır** → SOL değeri, çekim eşiği, status URL gir
5. Turlar tamamlandıkça **Loglar** sekmesinden izle

### Çalışma Sırası İçi Sorular

Bot `run_bot` içinde şu interaktif girdileri ister:

| Adım | Soru | Varsayılan |
|------|------|-----------|
| Tur sayısı | "Kaç TUR? (1+)" | — |
| SOL değeri | "1000 puan = ? SOL" (her cihaz) | — |
| Çekim eşiği | "Çekim eşiği (0=devre dışı)" | — |
| Status base URL | "Base URL" | `http://localhost:5000/api/status` |
| Cihaz adı | "Cihaz Adı (-=atla)" | `Hasan_1`, `Hasan_2`, ... |
| JWT yenileme | "JWT yenileme? (e/h)" | hayır |

---

## 18. Menü Seçenekleri

| Seçenek | İşlev | Ne zaman kullanılır |
|---------|-------|---------------------|
| **[1] Bot + Dashboard** | Flask thread + bot thread paralel | Üretim kullanım |
| **[2] Sadece Dashboard** | Yalnızca web panel | Hesap yönetimi, log izleme |
| **[3] Sadece Bot** | ADB otomasyon (web yok) | Headless sunucu |
| **[4] Bütün Hesaplara Spin** | `full_rest_post` — mevcut token ile tüm hesaplara 11'şer spin | Hızlı bakiye toplama (UIA gerekmez) |
| **[5] JWT Yenileme** | Hesap seç → yeniden login → token DB'ye | Token süreleri dolunca |

### [4] full_rest_post Akışı

Cihaz/emülatör gerekmez — doğrudan GraphQL'e `earnRollGame` POST. Her hesaba 11 spin, hesap arası 100–200 sn bekleme. "no more spins" geldiğinde o hesap biter.

---

## 19. Yapılandırma Şablonları

### 19.1 elements.json (tam şablon)

```json
{
  "getting_started_btn": { "type": "text",  "value": "Getting Started" },
  "email_input":         { "type": "text",  "value": "Enter your email FaucetPay" },
  "login_btn":           { "type": "text",  "value": "Login" },
  "rek_izle_btn":        { "type": "text",  "value": "See an ad and win + 10 spins" },
  "logout_btn":          { "type": "xpath", "value": "//*[@package='com.spincoin.appmobile.top' and @clickable='true' and @bounds='[855,1924][1053,2060]']" },
  "devam_btn":           { "type": "text",  "value": "Devam" },
  "close_btn":           { "type": "text",  "value": "Close" },
  "odul_verildi":        { "type": "text",  "value": "Ödül verildi" }
}
```

### 19.2 Hesap Kaydı (API ile)

```bash
curl -X POST http://localhost:5000/api/managed-devices \
  -b "session=..." \
  -H "Content-Type: application/json" \
  -d '{
    "gmail": "hesap1@gmail.com",
    "authorization": "Bearer eyJhbGciOiJIUzI1NiIs...",
    "assigned_device_index": 0,
    "proxy_ip": "157.90.113.23",
    "proxy_port": 9052,
    "proxy_username": "user",
    "proxy_password": "pass",
    "user_agent": "Mozilla/5.0 (Linux; Android 12; SM-G998B) ..."
  }'
```

### 19.3 Status API Sinyal Şablonları

```bash
# Hesap bitince
curl -X POST http://localhost:5000/api/status/Hasan_1/ \
  -H "Content-Type: application/json" \
  -d '{"status":"görevler bitti","last_user_email":"hesap1@gmail.com"}'

# MacroDroid IP değiştirince
curl -X POST http://localhost:5000/api/status/Hasan_1/ \
  -H "Content-Type: application/json" \
  -d '{"status":"yeni kullanıcı ver"}'

# 5 kez fail
curl -X POST http://localhost:5000/api/status/Hasan_1/ \
  -H "Content-Type: application/json" \
  -d '{"status":"reklam izleme olmuyor"}'

# Bot poll
curl http://localhost:5000/api/status/Hasan_1/
```

### 19.4 MacroDroid Senaryo Şablonu (mantık)

```
TETİK: HTTP GET /api/status/Hasan_1/ → status == "görevler bitti"
EYLEM 1: Uçak modu AÇ (25 sn bekle)
EYLEM 2: Uçak modu KAPA (50 sn bekle, IP değişsin)
EYLEM 3: HTTP POST /api/status/Hasan_1/  body: {"status":"yeni kullanıcı ver"}

TETİK 2: status == "reklam izleme olmuyor"
EYLEM: Uçak modu AÇ/KAPA (25 sn)
EYLEM: HTTP POST {"status":"devam et"}
```

### 19.5 Çalışma Dizini Şablonu

```
/storage/emulated/0/Download/spincoin/   # work_dir (cihaz tarafı)
├── elements.json
├── screen_192_168_1_100_5555/           # screenshot dizini (device_id'den)
│   ├── current_screen.png
│   └── error_state_<ts>.xml             # auto_save_xml çıktısı
└── 1080x2400/                           # çözünürlük bazlı şablonlar
    ├── get_started.png
    └── logout.png
```

---

## 20. Sık Karşılaşılan Hatalar

| Belirti | Olası Neden | Çözüm |
|---------|-------------|-------|
| `⚠️ UIAutomator2 kütüphanesi yüklü değil` | Paket eksik | `pip install uiautomator2` |
| `❌ UIAutomator2 bağlantı hatası` | Agent kurulu değil | `python -m uiautomator2 init` (cihazda) |
| `❌ App FAIL` | Uygulama yüklü değil/çıktı | `adb install spincoin.apk`; `find_and_launch_app` log'una bak |
| `❌ rek_izle yok! (1/5)` | Dil değişti / UI güncellendi | `elements.json` → `rek_izle_btn.value` güncelle; `auto_save_xml` çıktısını incele |
| `🚫 BANLI!` | Hesap disabled/deactivated | Hesabı izole et (`isolate_account`), yeni hesap ekle |
| `HTTP 401/403` | Token süresi dolmuş | Menü [5] JWT yenileme; veya otomatik refresh tetiklenir |
| `❌ Token yok → spin iptal` | `authorization` boş | Dashboard'dan token ekle |
| `❌ Proxy FAIL` | Proxy erişilemez | `proxy_ip/port/credentials` kontrol; SOCKS5 destekli proxy kullan |
| `reklam 200s sonunda hâlâ reklam` | Close butonu bulunamadı | `close_btn`/`devam_btn` locator güncelle; `_click_nearby_ad_button` log'una bak |
| `⚠️ Bağlantı yok (uçak modu?)` | MacroDroid uçak modu aktif | Beklenir; 10 dk timeout sonrası sonraki hesaba geçer |
| `sqlite3.OperationalError: database is locked` | Paralel write çakışması | `isolation_level='IMMEDIATE'` + `timeout=30` zaten var; uzun işlem varsa bekleyin |
| Dashboard `Geçersiz bilgiler!` | Yanlış kullanıcı/şifre | `Admin` / `1968Hram` (hard-coded) |
| `render_template: dashboard.html not found` | templates/ dizini eksik | `templates/dashboard.html` ve `templates/login.html` yerleştir |

### XML Log Analizi

Hata anında `auto_save_xml(prefix)` çağrılır → `work_dir/screen_<dev>/error_state_<ts>.xml`. Bu dosya ekran hiyerarşisini (text, bounds, clickable) içerir; element locator güncellemek için buradaki gerçek text/bounds kullanılır.

---

## 21. Güvenlik ve Önemli Notlar

> ⚠️ Bu bölüm, kod incelemesinde tespit edilen **kritik güvenlik noktalarını** listeler. Üretimde dağıtımadan önce mutlaka düzeltilmelidir.

### Kritik Bulgu Karakterleri

| # | Bulgu | Konum | Risk | Öneri |
|---|-------|-------|------|-------|
| 1 | **Hard-coded admin şifresi** | `login.html:94` + `spincoin_v_63.py:2437` (`Admin`/`1968Hram`) | Yüksek | Ortam değişkeni + bcrypt hash; `.env` dosyası |
| 2 | **Hard-coded Flask secret_key** | `spincoin_v_63.py:2396` (`'spincoin_dashboard_secret_key_2026'`) | Yüksek | `os.environ['SECRET_KEY']`; rastgele üret |
| 3 | **SSL doğrulama kapalı** | `_notify_and_wait_*`, `requests.post(..., verify=False)` | Orta | Status API HTTPS + geçerli sertifika; veya iç ağ IP allow-list |
| 4 | **Proxy şifreleri düz metin** | SQLite `devices.proxy_password` | Orta | Şifrele (Fernet/AES) veya harici secret store |
| 5 | **Authorization token düz metin** | SQLite `devices.authorization` | Orta | Şifrele; JWT ise kısa TTL |
| 6 | **Status API auth yok** | `/api/status/*` rotaları `login_required` değil | Orta | MacroDroid token'ı veya IP allow-list ekle |
| 7 | **PWA service worker** | `login.html:129` `/sw.js` | Düşük | `sw.js` varlığı doğrula; cache bypass |
| 8 | **`os._exit(0)` ^C'de** | `run_bot` KeyboardInterrupt | Düşük | Thread'ler daemon; veri kaybı riski — `release_account` öncesi çağrılmalı |

### Yasal/Uyumluluk

- Bot, **SpinCoin uygulamasının otomasyonudur**; uygulamanın Terms of Service'ine aykırı olabilir → hesap banı riski.
- MacroDroid uçak modu ile **IP rotasyonu**, hizmet sağlayıcının anti-fraud kurallarını ihlal edebilir.
- Çekimler FaucetPay/Solana cüzdanına yapılır → vergi/yasal yükümlülükler kullanıcıya aittir.
- Bu dokümantasyon **eğitim/analiz amaçlıdır**; kötüye kullanım sorumluluğu kullanıcıya aittir.

### Operasyonel Notlar

- `work_dir` hard-coded (`/storage/emulated/0/Download/spincoin`) — emülatör dışında çalıştırıyorsanız değiştirin.
- `logout_btn` xpath'i `bounds` içerir → yalnızca 1080x2400 çözünürlükte geçerli.
- Tek dosya (2 614 satır) — modülerleştirme önerilir ([Bölüm 24](#24-kod-analizi--iyileştirme-önerileri)).
- `full_rest_post` hesap arası 100–200 sn bekler ama paralel değildir — toplu spin yavaştır.

---

## 22. Performans & Ölçeklendirme

### Teorik Kapasite

| Cihaz Sayısı | Tur (hesap/tur) | Hesap Süresi | Günlük Hesap |
|--------------|-----------------|--------------|--------------|
| 1 | 10 | ~3 dk (spin) + 100-200 sn (bekleme) | ~120-150 |
| 4 (paralel thread) | 10/tur | paralel | ~500-600 |
| 8 | 10/tur | paralel | ~1000-1200 |

> Gerçek değer; reklam süresi (max 200s), withdraw bekleme (3-5 dk), MacroDroid uçak modu (75s) ve proxy hızına bağlıdır.

### Darboğazlar

1. **MacroDroid uçak modu** — her hesap bitince 25s+50s bekleme (seri)
2. **Reklam izleme** — max 200s/hesap (paralel cihazda sorun değil)
3. **Withdraw bekleme** — 3-5 dk/hesap (eşik aşıldığında)
4. **SQLite write lock** — `isolation_level='IMMEDIATE'` + `timeout=30` ile azaltılmış
5. **full_rest_post seri** — hesap arası 100-200 sn (paralelleştirilebilir)

### Ölçeklendirme Önerileri

- **Cihaz sayısını artır**: her ek cihaz ~120 hesap/gün
- **Thread havuzu**: `concurrent.futures.ThreadPoolExecutor` ile sınırlı paralellik
- **DB**: SQLite → PostgreSQL (yüksek cihaz sayısında)
- **Proxy rotasyonu**: her hesaba ayrı SOCKS5 (zaten destekleniyor)
- **MacroDroid**: birden fazla cihaz paralel uçak modu yapabilir (status URL cihaz bazlı)

---

## 23. Sürüm Notları (v63)

### v63 Değişiklikleri (v62 üzerine)

1. **Reklam izleme yenilendi**: max 200s boyunca her 15s **Devam → Close → BACK**; uygulamaya dönünce dur.
2. **"Close" / "Ödül verildi"** ekranları da ele alınır.
3. `elements.json`'a `devam_btn`, `close_btn`, `odul_verildi` eklendi.

### v62'den gelenler

1. Reklam butonu bulma **TEK SEFER** (`max_attempts=1`). 3'lü deneme kaldırıldı.
2. Bulunamazsa **hata sayılır (1/5)** ve uygulama yeniden başlatılır.
3. v57.6 / v60'daki **5 kez fail → MacroDroid "reklam izleme olmuyor" + "devam et"** mekanizması korundu.
4. **UIAutomator2 + elements.json** dinamik tıklama (v61) korundu.
5. Koordinat tabanlı tıklama, `type_text_slow`, `auto_save_xml` korundu.

### Sürüm Karakteristiği

| Özellik | v57 | v60 | v61 | v62 | v63 |
|---------|-----|-----|-----|-----|-----|
| UIAutomator2 | — | — | ✅ | ✅ | ✅ |
| elements.json | — | — | ✅ | ✅ | ✅ |
| Reklam butonu deneme | 3'lü | 3'lü | 3'lü | Tek | Tek |
| Fail → MacroDroid | ✅ | ✅ | ✅ | ✅ | ✅ |
| Reklam kapatma | BACK | BACK | BACK | BACK | Devam→Close→BACK |
| Max reklam süresi | — | — | — | — | 200s |
| Close/Ödül ekranı | — | — | — | — | ✅ |
| Bearer normalize | — | — | ✅ | ✅ | ✅ |
| Withdraw insanı bekleme | ✅ | ✅ | ✅ | ✅ | ✅ |

---

## 24. Kod Analizi & İyileştirme Önerileri

### Mimari Değerlendirme

**Güçlü yönler:**
- **Tek dosya, kolay dağıtım**: tüm sınıflar `spincoin_v_63.py` içinde; kurulum sadece `python spincoin_v_63.py`.
- **Atomik hesap kilidi**: `SELECT + UPDATE WHERE in_use=0` race-condition güvenli.
- **Dinamik element sistemi**: `elements.json` ile UI değişikliklerine kod derlemesiz uyum.
- **Kapsamlı durum yönetimi**: MacroDroid entegrasyonu + `device_status` tablosu.
- **Zarif kapanış**: ^C → ADB disconnect + çekim özeti.
- **Bearer normalize**: token format tutarlılığı.
- **Layered recovery**: 1 fail → restart, 5 fail → MacroDroid, 3 consecutive no-account → tur sonu.

**Zayıf yönler / teknik borç:**
- **Monolithic dosya**: 2 614 satır tek dosya; bakım zor. Sınıflar ayrı modüllere ayrılmalı.
- **Hard-coded credentials**: Admin/1968Hram + secret_key düz metin (Bölüm 21).
- **`os._exit(0)`**: thread'leri zorla öldürür; açık DB bağlantısı/lock riski.
- **`verify=False`**: SSL devre dışı — MITM riski.
- **xpath bounds**: `logout_btn` çözünürlüğe bağımlı; taşınabilir değil.
- **Magic numbers**: `200`, `15`, `11`, `10`, `16`, `600`, `50` sabitleri sınıf içine sabit olarak tanımlanmalı.
- **Logging**: `print()` yerine `logging` modülü (seviye, dosya rotasyonu).
- **Hata yönetimi**: birçok `except Exception: pass` — sessiz hatalar.

### Önerilen İyileştirmeler (Öncelik Sırası)

| Öncelik | İyileştirme | Fayda |
|---------|-------------|-------|
| 🔴 Yüksek | Credentials → `.env` + bcrypt hash | Güvenlik |
| 🔴 Yüksek | Flask secret_key → env | Güvenlik |
| 🔴 Yüksek | `verify=True` + sertifika veya IP allow-list | MITM koruması |
| 🟡 Orta | Modülerleştir: `db.py`, `device.py`, `withdraw.py`, `dashboard.py`, `automation.py` | Bakım |
| 🟡 Orta | `logging` modülü (DEBUG/INFO/WARN/ERROR + file handler) | İzlenebilirlik |
| 🟡 Orta | Magic numbers → sınıf sabitleri (`MAX_AD_TIMEOUT=200`) | Okunabilirlik |
| 🟡 Orta | `logout_btn` → text locator (çözünürlük bağımsız) | Taşınabilirlik |
| 🟡 Orta | Proxy/token şifreleme (Fernet) | Güvenlik |
| 🟢 Düşük | Type hints + docstring standardı (Google/NumPy) | Dokümantasyon |
| 🟢 Düşük | Unit test (`pytest`) — `DatabaseManager`, `normalize_bearer` | Kalite |
| 🟢 Düşük | `full_rest_post` paralelleştir (ThreadPoolExecutor) | Performans |
| 🟢 Düşük | Config dosyası (`config.yaml`) — work_dir, eşik, vb. | Esneklik |

### Refactor Şablonu (Önerilen Modül Yapısı)

```
spincoin/
├── spincoin/
│   ├── __init__.py
│   ├── config.py          # .env yükle, sabitler
│   ├── db.py              # DatabaseManager
│   ├── withdraw.py        # SpinCoinWithdrawClient
│   ├── device.py          # SpinCoinDevice
│   ├── automation.py      # SpinCoinAutomation
│   ├── dashboard/
│   │   ├── __init__.py    # SpinCoinDashboard
│   │   ├── templates/
│   │   │   ├── dashboard.html
│   │   │   └── login.html
│   │   └── routes.py
│   └── elements.json
├── tests/
│   ├── test_db.py
│   └── test_normalize_bearer.py
├── config.yaml
├── .env.example
└── pyproject.toml
```

### Test Şablonu (pytest)

```python
# tests/test_normalize_bearer.py
from spincoin.config import normalize_bearer

def test_adds_bearer_prefix():
    assert normalize_bearer("abc") == "Bearer abc"

def test_preserves_existing_prefix():
    assert normalize_bearer("Bearer abc") == "Bearer abc"

def test_empty_token():
    assert normalize_bearer("") == ""
    assert normalize_bearer(None) == ""

def test_strips_whitespace():
    assert normalize_bearer("  abc  ") == "Bearer abc"
```

---

## 25. Sorumluluk Reddi

Bu yazılım ve dokümantasyon **eğitim, araştırma ve otomasyon mühendisliği analizi amaçlıdır**. SpinCoin uygulamasının kullanım koşulları (Terms of Service), yerel yasa ve regulations kullanıcının sorumluluğundadır. Otomasyon, IP rotasyonu ve çok hesaplı kullanım; hizmet sağlayıcının kurallarını ihlal edebilir ve hesap banı/ yasal işlemle sonuçlanabilir. Çekim işlemlerinin vergi sonuçları kullanıcıya aittir. Geliştirici, olası zarar veya kayıplardan sorumlu değildir.

---

**Doküman sürümü:** v63.1 (genişletilmiş analiz + diyagramlar)
**Orijinal readme.md:** Kurulum bölümü 6. adımda `"..."` ile kesilmişti; bu sürüm 25 bölümü tamamlar ve 12+ Mermaid/ASCII diyagram ekler.


