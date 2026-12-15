#!/data/data/com.termux/files/usr/bin/bash
# ============================================================
# SPINCOIN - TERMUX OTOMATİK KURULUM SCRIPTİ
# Kullanım:  bash install.sh
# ============================================================

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'

step() { echo -e "\n${CYAN}${BOLD}▶ $1${NC}"; }
ok()   { echo -e "  ${GREEN}✓${NC} $1"; }
warn() { echo -e "  ${YELLOW}⚠${NC} $1"; }
fail() { echo -e "  ${RED}✗${NC} $1"; }
info() { echo -e "  ${BLUE}ℹ${NC} $1"; }

clear
echo -e "${BOLD}${CYAN}"
cat << "EOF"
╔══════════════════════════════════════════════════╗
║  SPINCOIN - TERMUX OTOMATİK KURULUM              ║
║  Tüm kütüphaneler sırayla yüklenecek             ║
╚══════════════════════════════════════════════════╝
EOF
echo -e "${NC}"

# Termux kontrolü
if [ ! -d "/data/data/com.termux" ]; then
    fail "Bu script Termux için yazılmıştır!"
    exit 1
fi

# 1) Paket listesi
step "[1/8] Paket listesi güncelleniyor..."
pkg update -y >/dev/null 2>&1 || warn "update uyarısı (devam)"
pkg upgrade -y >/dev/null 2>&1 || warn "upgrade uyarısı (devam)"
ok "Paket listesi hazır"

# 2) Depolama izni
step "[2/8] Depolama izni..."
if [ ! -d "$HOME/storage" ]; then
    info "İzin penceresi açılacak, 'İZİN VER' deyin..."
    termux-setup-storage 2>/dev/null || true
    sleep 3
fi
ok "Depolama hazır"

# 3) Temel araçlar + ADB
step "[3/8] Temel araçlar kuruluyor (git, curl, wget, nano, adb)..."
pkg install -y git curl wget nano android-tools >/dev/null 2>&1 || true
ok "Temel araçlar kuruldu"

# 4) Python
step "[4/8] Python kuruluyor..."
pkg install -y python python-pip >/dev/null 2>&1 || true
if ! python --version >/dev/null 2>&1; then
    fail "Python kurulamadı!"
    exit 1
fi
ok "Python: $(python --version 2>&1)"

# 5) pip güncelleme
step "[5/8] pip güncelleniyor..."
pip install --upgrade pip setuptools wheel >/dev/null 2>&1 || true
ok "pip hazır"

# 6) NumPy
step "[6/8] NumPy kuruluyor..."
if python -c "import numpy" 2>/dev/null; then
    ok "NumPy zaten kurulu"
elif pkg install -y python-numpy >/dev/null 2>&1; then
    ok "NumPy (pkg) kuruldu"
elif pip install numpy >/dev/null 2>&1; then
    ok "NumPy (pip) kuruldu"
else
    fail "NumPy kurulamadı!"
fi

# 7) OpenCV (kritik - birkaç yöntem denenir)
step "[7/8] OpenCV kuruluyor (uzun sürebilir)..."
if python -c "import cv2" 2>/dev/null; then
    ok "OpenCV zaten kurulu"
else
    OPENCV_OK=false

    info "Yöntem 1: pkg install python-opencv..."
    if pkg install -y python-opencv >/dev/null 2>&1 && python -c "import cv2" 2>/dev/null; then
        ok "OpenCV (python-opencv) kuruldu"
        OPENCV_OK=true
    fi

    if [ "$OPENCV_OK" = false ]; then
        info "Yöntem 2: pkg install opencv..."
        if pkg install -y opencv >/dev/null 2>&1 && python -c "import cv2" 2>/dev/null; then
            ok "OpenCV (opencv) kuruldu"
            OPENCV_OK=true
        fi
    fi

    if [ "$OPENCV_OK" = false ]; then
        info "Yöntem 3: pip install opencv-python-headless..."
        if pip install opencv-python-headless 2>/dev/null && python -c "import cv2" 2>/dev/null; then
            ok "OpenCV (pip-headless) kuruldu"
            OPENCV_OK=true
        fi
    fi

    if [ "$OPENCV_OK" = false ]; then
        warn "Yöntem 4: pip install opencv-python (derleme uzun sürebilir)..."
        if pip install opencv-python 2>/dev/null && python -c "import cv2" 2>/dev/null; then
            ok "OpenCV (pip-full) kuruldu"
            OPENCV_OK=true
        fi
    fi

    if [ "$OPENCV_OK" = false ]; then
        fail "OpenCV KURULAMADI!"
        echo "  Manuel dene: pkg install python-opencv"
        echo "  Veya:         pip install opencv-python-headless"
    fi
fi

# 8) Flask, Requests, Pillow
step "[8/8] Flask, Requests, Pillow kuruluyor..."
pip install flask requests urllib3 pillow 2>&1 | tail -3
ok "Flask, Requests, urllib3, Pillow kuruldu"

# Kontrol
step "KURULUM KONTROLÜ"
echo ""
check() {
    if python -c "import $1" 2>/dev/null; then
        echo -e "  ${GREEN}✓${NC} $1"
    else
        echo -e "  ${RED}✗${NC} $1  (KURULAMADI)"
    fi
}
check cv2
check numpy
check flask
check requests
check PIL
check sqlite3
check urllib3

if command -v adb >/dev/null 2>&1; then
    echo -e "  ${GREEN}✓${NC} adb  ($(adb version 2>/dev/null | head -1))"
else
    echo -e "  ${RED}✗${NC} adb  (KURULAMADI → pkg install android-tools)"
fi

echo ""
echo -e "${GREEN}${BOLD}════════════════════════════════════════════════${NC}"
echo -e "${GREEN}${BOLD}✅ KURULUM TAMAMLANDI!${NC}"
echo -e "${GREEN}${BOLD}════════════════════════════════════════════════${NC}"
echo ""
echo -e "${CYAN}Şimdi ne yapmalı?${NC}"
echo -e "  1. ${BOLD}python kirp2.py${NC}            → Şablon resimleri kırp"
echo -e "  2. ${BOLD}python spincoin_v_59.py${NC}    → Ana botu çalıştır"
echo ""
