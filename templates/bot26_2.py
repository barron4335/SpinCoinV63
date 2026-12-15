#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import subprocess
import os
import time
import cv2
import numpy as np
import re
import requests
import threading
import json
import random
import sys
import sqlite3
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from functools import wraps

# ============================================================================
# VERİTABANI YÖNETİCİSİ
# ============================================================================

class DatabaseManager:
    def __init__(self, db_path=None):
        if db_path is None:
            self.db_path = os.path.join(os.path.dirname(__file__), 'database', 'spincoin.db')
        else:
            self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self.init_database()
        self.migrate_legacy_data()
        self._ensure_columns()

    def _ensure_columns(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(devices)")
            columns = [col[1] for col in cursor.fetchall()]
            if 'in_use' not in columns:
                cursor.execute("ALTER TABLE devices ADD COLUMN in_use INTEGER DEFAULT 0")
            if 'locked_by' not in columns:
                cursor.execute("ALTER TABLE devices ADD COLUMN locked_by TEXT")
            conn.commit()

    def init_database(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gmail TEXT NOT NULL,
                    authorization TEXT,
                    start_time TEXT,
                    end_time TEXT,
                    duration TEXT,
                    sol_value REAL,
                    last_balance REAL,
                    sol_amount REAL,
                    loop_success INTEGER DEFAULT 0,
                    loop_failed INTEGER DEFAULT 0,
                    status TEXT,
                    error_message TEXT,
                    device_id TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gmail TEXT UNIQUE,
                    authorization TEXT,
                    last_active TEXT,
                    total_success INTEGER DEFAULT 0,
                    total_failed INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    in_use INTEGER DEFAULT 0,
                    locked_by TEXT
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS daily_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT UNIQUE,
                    total_balance REAL,
                    total_sol REAL,
                    total_success INTEGER,
                    total_failed INTEGER,
                    device_count INTEGER,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.commit()

    def migrate_legacy_data(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM devices")
            count = cursor.fetchone()[0]
            if count > 0:
                return
            cursor.execute('''
                SELECT DISTINCT gmail, authorization FROM logs 
                WHERE gmail IS NOT NULL AND gmail != ''
                ORDER BY id DESC
            ''')
            rows = cursor.fetchall()
            for gmail, auth in rows:
                try:
                    cursor.execute(
                        "INSERT INTO devices (gmail, authorization) VALUES (?, ?)",
                        (gmail, auth or '')
                    )
                except sqlite3.IntegrityError:
                    continue
            conn.commit()
            print(f"✅ Migrasyon: {len(rows)} cihaz devices tablosuna aktarıldı.")

    def save_log(self, log_data):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO logs (
                    gmail, authorization, start_time, end_time, duration,
                    sol_value, last_balance, sol_amount, loop_success,
                    loop_failed, status, error_message, device_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                log_data.get('gmail'),
                log_data.get('authorization'),
                log_data.get('start_time'),
                log_data.get('end_time'),
                log_data.get('duration'),
                log_data.get('sol_value'),
                log_data.get('last_balance'),
                log_data.get('sol_amount'),
                log_data.get('loop_success', 0),
                log_data.get('loop_failed', 0),
                log_data.get('status', 'COMPLETED'),
                log_data.get('error_message'),
                log_data.get('device_id')
            ))
            conn.commit()

    def get_logs(self, limit=999999, offset=0, date_filter=None, gmail_filter=None):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            query = "SELECT * FROM logs WHERE 1=1"
            params = []
            if date_filter:
                query += " AND date(start_time) = ?"
                params.append(date_filter)
            if gmail_filter:
                query += " AND gmail = ?"
                params.append(gmail_filter)
            query += " ORDER BY id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_stats_by_period(self, period='daily'):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            if period == 'hourly':
                query = '''
                    SELECT 
                        strftime('%Y-%m-%d %H:00:00', start_time) as period,
                        COUNT(*) as count,
                        AVG(last_balance) as avg_balance,
                        AVG(sol_amount) as avg_sol,
                        SUM(loop_success) as total_success,
                        SUM(loop_failed) as total_failed
                    FROM logs 
                    WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period
                    ORDER BY period DESC
                    LIMIT 48
                '''
            elif period == 'daily':
                query = '''
                    SELECT 
                        date(start_time) as period,
                        COUNT(*) as count,
                        AVG(last_balance) as avg_balance,
                        AVG(sol_amount) as avg_sol,
                        SUM(loop_success) as total_success,
                        SUM(loop_failed) as total_failed
                    FROM logs 
                    WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period
                    ORDER BY period DESC
                    LIMIT 30
                '''
            else:
                query = '''
                    SELECT 
                        strftime('%Y-%m', start_time) as period,
                        COUNT(*) as count,
                        AVG(last_balance) as avg_balance,
                        AVG(sol_amount) as avg_sol,
                        SUM(loop_success) as total_success,
                        SUM(loop_failed) as total_failed
                    FROM logs 
                    WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period
                    ORDER BY period DESC
                    LIMIT 12
                '''
            cursor.execute(query)
            return [dict(row) for row in cursor.fetchall()]

    def get_device_summary(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT 
                    gmail,
                    COUNT(*) as total_runs,
                    SUM(loop_success) as total_success,
                    SUM(loop_failed) as total_failed,
                    AVG(last_balance) as avg_balance,
                    AVG(sol_amount) as avg_sol,
                    MAX(start_time) as last_run,
                    MAX(end_time) as last_end
                FROM logs
                WHERE gmail IS NOT NULL
                GROUP BY gmail
                ORDER BY last_run DESC
            ''')
            return [dict(row) for row in cursor.fetchall()]

    def get_log_detail(self, log_id):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM logs WHERE id = ?', (log_id,))
            result = cursor.fetchone()
            return dict(result) if result else None

    def get_dashboard_summary(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) as total FROM logs')
            total_logs = cursor.fetchone()['total']
            cursor.execute('''
                SELECT COUNT(*) as total FROM logs 
                WHERE status IN ('COMPLETED', 'RUNNING')
            ''')
            total_success = cursor.fetchone()['total'] or 0
            cursor.execute('''
                SELECT COUNT(*) as total FROM logs 
                WHERE status IN ('ERROR', 'CONNECTION_LOST', 'SETUP_FAILED', 'THREAD_ERROR')
            ''')
            total_failed = cursor.fetchone()['total'] or 0
            cursor.execute('''
                SELECT COUNT(*) as count FROM logs 
                WHERE start_time > datetime('now', '-24 hours')
            ''')
            last_24h = cursor.fetchone()['count']
            cursor.execute('SELECT SUM(loop_success) as total FROM logs')
            total_loop_success = cursor.fetchone()['total'] or 0
            cursor.execute('SELECT SUM(loop_failed) as total FROM logs')
            total_loop_failed = cursor.fetchone()['total'] or 0
            return {
                'total_logs': total_logs,
                'total_success': total_success,
                'total_failed': total_failed,
                'last_24h': last_24h,
                'total_loop_success': total_loop_success,
                'total_loop_failed': total_loop_failed
            }

    # ========== YENİ METODLAR (Dashboard için) ==========
    def get_daily_last_logs(self):
        """Her gün için her hesabın son logunu döndürür."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT l.* FROM logs l
                INNER JOIN (
                    SELECT gmail, date(start_time) as log_date, MAX(start_time) as max_start_time
                    FROM logs
                    WHERE gmail IS NOT NULL AND gmail != ''
                    GROUP BY gmail, date(start_time)
                ) latest ON l.gmail = latest.gmail AND l.start_time = latest.max_start_time
                ORDER BY l.start_time DESC
            ''')
            return [dict(row) for row in cursor.fetchall()]

    def get_account_logs(self, gmail, limit=1000):
        """Belirli bir hesabın son loglarını getirir."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM logs
                WHERE gmail = ?
                ORDER BY start_time DESC
                LIMIT ?
            ''', (gmail, limit))
            return [dict(row) for row in cursor.fetchall()]
    # =================================================

    def get_managed_devices(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('SELECT id, gmail, authorization, created_at, in_use, locked_by FROM devices ORDER BY id')
            return [dict(row) for row in cursor.fetchall()]

    def add_managed_device(self, gmail, authorization):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('INSERT INTO devices (gmail, authorization) VALUES (?, ?)', (gmail, authorization))
            conn.commit()
            return cursor.lastrowid

    def update_managed_device(self, device_id, gmail, authorization):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE devices SET gmail=?, authorization=? WHERE id=?', (gmail, authorization, device_id))
            conn.commit()
            return cursor.rowcount > 0

    def delete_managed_device(self, device_id):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('DELETE FROM devices WHERE id=?', (device_id,))
            conn.commit()
            return cursor.rowcount > 0

    def get_managed_device_count(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) as count FROM devices')
            return cursor.fetchone()[0]

    def get_available_device_count(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM devices WHERE in_use=0')
            return cursor.fetchone()[0]

    def reset_all_devices(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE devices SET in_use=0, locked_by=NULL')
            conn.commit()
            print("🔓 Tüm hesaplar sıfırlandı (in_use=0)")

    def get_device_by_index(self, index):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT id, gmail, authorization FROM devices 
                ORDER BY id
                LIMIT 1 OFFSET ?
            ''', (index,))
            row = cursor.fetchone()
            if row:
                return row
            return None

    def get_total_device_count(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM devices')
            return cursor.fetchone()[0]

    def acquire_device_by_index(self, device_id, index):
        with sqlite3.connect(self.db_path, timeout=30, isolation_level='IMMEDIATE') as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT id, in_use FROM devices 
                ORDER BY id
                LIMIT 1 OFFSET ?
            ''', (index,))
            row = cursor.fetchone()
            if not row:
                return None
            target_id, in_use = row
            if in_use != 0:
                return None
            cursor.execute('''
                UPDATE devices 
                SET in_use=1, locked_by=?, last_active=datetime('now') 
                WHERE id=? AND in_use=0
            ''', (device_id, target_id))
            if cursor.rowcount == 0:
                return None
            cursor.execute('SELECT gmail, authorization FROM devices WHERE id=?', (target_id,))
            gmail, auth = cursor.fetchone()
            conn.commit()
            return (gmail, auth)

    def release_device(self, gmail):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE devices 
                SET in_use=0, locked_by=NULL 
                WHERE gmail=?
            ''', (gmail,))
            if cursor.rowcount == 0:
                print(f"⚠️ release_device: {gmail} için güncelleme yapılamadı (satır bulunamadı)")
            conn.commit()


# ============================================================================
# SPINCOIN CIHAZ SINIFI
# ============================================================================

class SpinCoinDevice:
    # TÜM CİHAZLARIN PAYLAŞTIĞI İZOLASYON LİSTESİ (GLOBAL)
    isolated_until = {}

    def __init__(self, device_id, work_dir, img_dir, db_manager=None, wait_between_loops=5, device_count=1):
        self.device_id = device_id
        self.gmail = None
        self.authorization = None
        self.work_dir = work_dir
        self.screen_dir = f"{work_dir}/screen_{device_id.replace(':', '_')}"
        self.img_dir = img_dir
        self.vm_shared_path = "/storage/emulated/0/SharedFolder"
        self.package_name = None
        self.loop_success = 0
        self.loop_failed = 0
        self.is_connected = True
        self.db_manager = db_manager
        self.wait_between_loops = wait_between_loops

        self.sol_value = None
        self.start_time = None
        self.log_data = {}
        self.last_balance = None
        self.target_balance = None
        self.current_device_index = 0
        self.total_devices = 0
        self.spin_failed = False
        self.isolation_duration = 16

        self.crash_recovery_attempts = 0
        self.max_crash_recovery_attempts = 3
        self.last_health_check = 0
        self.health_check_interval = 10
        self.crash_detected = False

        # Yeni: bu cihazın kaçıncı sırada olduğu (0'dan başlar)
        self.device_count = device_count  # toplam çalışan cihaz sayısı

    # ========== İZOLASYON METOTLARI (GLOBAL) ==========
    def isolate_account(self, gmail):
        if gmail not in SpinCoinDevice.isolated_until:
            release_time = datetime.now() + timedelta(minutes=self.isolation_duration)
            SpinCoinDevice.isolated_until[gmail] = release_time
            print(f"[{self.device_id}] 🚫 {gmail} İZOLE EDİLDİ! ({self.isolation_duration} dk) - {release_time.strftime('%H:%M:%S')}")
            self._close_app_gracefully()
            return True
        return False

    def is_account_isolated(self, gmail):
        if gmail not in SpinCoinDevice.isolated_until:
            return False
        release_time = SpinCoinDevice.isolated_until[gmail]
        if datetime.now() >= release_time:
            del SpinCoinDevice.isolated_until[gmail]
            print(f"[{self.device_id}] 🔓 {gmail} izolasyon süresi doldu, aktif.")
            return False
        remaining = (release_time - datetime.now()).seconds // 60
        print(f"[{self.device_id}] ⏳ {gmail} hala izole, kalan {remaining} dk.")
        return True

    def _close_app_gracefully(self):
        if not self.package_name:
            return
        try:
            logout_found = False
            for attempt in range(3):
                time.sleep(2)
                screen = self.take_screenshot(f"logout_isolate_{attempt}.png")
                if screen:
                    found, _ = self.find_and_click_with_threshold(screen, "logout.png", threshold=0.7)
                    if found:
                        logout_found = True
                        print(f"[{self.device_id}] 🚪 logout.png tıklandı.")
                        for _ in range(3):
                            time.sleep(2)
                            subprocess.run(
                                ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_BACK"],
                                capture_output=True, timeout=10
                            )
                        break
            self.force_stop_app(self.package_name)
            print(f"[{self.device_id}] 🛑 Uygulama force-stop ile durduruldu.")
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ Kapatma hatası: {e}")

    # ========== GÜNCELLENEN METOTLAR ==========
    def get_total_devices(self):
        if self.db_manager:
            self.total_devices = self.db_manager.get_total_device_count()
            return self.total_devices
        return 0

    def acquire_account_by_index(self, index):
        if not self.db_manager:
            print(f"[{self.device_id}] ❌ Veritabanı yöneticisi yok!")
            return False
        for attempt in range(3):
            result = self.db_manager.acquire_device_by_index(self.device_id, index)
            if result:
                self.gmail, self.authorization = result
                self.current_device_index = index
                self.spin_failed = False
                if self.is_account_isolated(self.gmail):
                    self.release_account()
                    print(f"[{self.device_id}] ⏭️ {self.gmail} izole, atlanıyor.")
                    return False
                print(f"[{self.device_id}] ✅ Hesap alındı: {self.gmail} (Sıra: {index+1}/{self.total_devices})")
                return True
            else:
                if attempt < 2:
                    time.sleep(0.5)
        print(f"[{self.device_id}] ❌ {index}. sıradaki hesap bulunamadı veya kullanımda!")
        return False

    def acquire_account(self):
        return self.acquire_account_by_index(0)

    def release_account(self):
        if self.gmail and self.db_manager:
            self.db_manager.release_device(self.gmail)
            print(f"[{self.device_id}] 🔓 Hesap serbest bırakıldı: {self.gmail}")
            self.gmail = None
            self.authorization = None

    def get_current_time(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def calculate_time_diff(self, start_str, end_str):
        try:
            start = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S")
            end = datetime.strptime(end_str, "%Y-%m-%d %H:%M:%S")
            diff = end - start
            return str(diff)
        except:
            return "Hesaplanamadı"

    def save_log_to_file(self, is_error=False):
        log_dir = f"{self.work_dir}/logs"
        os.makedirs(log_dir, exist_ok=True)

        today = datetime.now().strftime("%Y-%m-%d")
        log_file = f"{log_dir}/log_{today}.json"

        self.log_data["end_time"] = self.get_current_time()
        self.log_data["duration"] = self.calculate_time_diff(
            self.log_data.get("start_time", ""),
            self.log_data.get("end_time", "")
        )

        self.log_data["authorization"] = self.authorization

        if self.sol_value and self.sol_value > 0:
            self.log_data["sol_value"] = f"{self.sol_value:.8f}"

        if isinstance(self.last_balance, (int, float)):
            self.log_data["last_balance"] = self.last_balance
            if self.sol_value and self.sol_value > 0:
                try:
                    sol_amount = (self.last_balance / 1000) * self.sol_value
                    self.log_data["sol_amount"] = f"{sol_amount:.8f}"
                except:
                    pass

        if is_error:
            self.log_data["status"] = "ERROR"
            self.log_data["error_time"] = self.get_current_time()

        existing_logs = []
        if os.path.exists(log_file):
            try:
                with open(log_file, 'r', encoding='utf-8') as f:
                    existing_logs = json.load(f)
            except:
                existing_logs = []

        existing_logs.append(self.log_data)

        with open(log_file, 'w', encoding='utf-8') as f:
            json.dump(existing_logs, f, indent=2, ensure_ascii=False)

        print(f"[{self.device_id}] 📝 Log kaydedildi: {log_file}")

        if self.db_manager:
            try:
                db_log = self.log_data.copy()
                if isinstance(db_log.get('sol_value'), str):
                    try:
                        db_log['sol_value'] = float(db_log['sol_value'])
                    except:
                        db_log['sol_value'] = None
                if isinstance(db_log.get('sol_amount'), str):
                    try:
                        db_log['sol_amount'] = float(db_log['sol_amount'])
                    except:
                        db_log['sol_amount'] = None
                if isinstance(db_log.get('last_balance'), str):
                    try:
                        db_log['last_balance'] = float(db_log['last_balance'])
                    except:
                        db_log['last_balance'] = None
                db_log['device_id'] = self.device_id
                self.db_manager.save_log(db_log)
                print(f"[{self.device_id}] 💾 Veritabanına kaydedildi")
            except Exception as e:
                print(f"[{self.device_id}] ⚠️ DB kayıt hatası: {e}")

    def check_device_connection(self):
        try:
            result = subprocess.run(
                ["adb", "-s", self.device_id, "shell", "echo", "test"],
                capture_output=True, text=True, timeout=8
            )
            if result.returncode == 0 and "test" in result.stdout:
                self.is_connected = True
                return True
            else:
                self.is_connected = False
                return False
        except subprocess.TimeoutExpired:
            print(f"[{self.device_id}] ⚠️ Bağlantı kontrolü timeout!")
            self.is_connected = False
            return False
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ Bağlantı kontrolü hatası: {e}")
            self.is_connected = False
            return False

    def handle_connection_error(self):
        print(f"\n[{self.device_id}] ❌❌❌ SANAL EMÜLATÖR BAĞLANTI HATASI!")
        print(f"[{self.device_id}] ⚠️ Cihaz: {self.device_id} bağlantısı kesildi!")
        print(f"[{self.device_id}] 📝 Log kaydediliyor ve program sonlandırılıyor...")

        if not self.log_data:
            self.log_data = {
                "gmail": self.gmail,
                "authorization": self.authorization,
                "start_time": self.start_time if self.start_time else self.get_current_time(),
                "sol_value": f"{self.sol_value:.8f}" if self.sol_value else None,
                "status": "CONNECTION_LOST",
                "device_id": self.device_id
            }
        else:
            self.log_data["status"] = "CONNECTION_LOST"
            self.log_data["error_time"] = self.get_current_time()
            self.log_data["error_message"] = f"Bağlantı kesildi: {self.device_id}"

        self.save_log_to_file(is_error=True)
        self.release_account()
        print(f"[{self.device_id}] 🛑 Program sonlandırılıyor...")
        sys.exit(1)

    def ensure_connection(self):
        for attempt in range(3):
            if self.check_device_connection():
                return True
            print(f"[{self.device_id}] ⚠️ Bağlantı kontrolü başarısız ({attempt+1}/3), yeniden deneniyor...")
            time.sleep(2)

        self.handle_connection_error()
        return False

    def is_app_running(self):
        return True

    def ensure_app_healthy(self):
        return True

    def recover_from_crash(self):
        return True

    def safe_operation(self, func, operation_name="işlem"):
        return func()

    def collect_sol_value(self):
        display_name = self.gmail if self.gmail else f"Cihaz {self.device_id}"
        print(f"\n{'='*60}")
        print(f"[{self.device_id}] 💰 1000 PUAN KAÇ SOL? ({display_name})")
        print(f"{'='*60}")
        while True:
            try:
                sol = float(input(f"  {display_name} için 1000 puan = ? SOL: ").strip())
                if sol > 0:
                    self.sol_value = sol
                    print(f"  ✅ Kaydedildi: 1000 puan = {sol:.8f} SOL")
                    break
                else:
                    print("  ❌ Pozitif bir değer girin!")
            except:
                print("  ❌ Geçerli bir sayı girin!")
        return self.sol_value

    def take_screenshot(self, filename="current_screen.png"):
        if not self.ensure_connection():
            return None
        os.makedirs(self.screen_dir, exist_ok=True)
        paths = ["/storage/emulated/0", "/sdcard", "/mnt/sdcard"]
        vm_path = None
        for path in paths:
            check = subprocess.run(
                ["adb", "-s", self.device_id, "shell", "test", "-d", path],
                capture_output=True, timeout=5
            )
            if check.returncode == 0:
                vm_path = f"{path}/SharedFolder"
                subprocess.run(
                    ["adb", "-s", self.device_id, "shell", "mkdir", "-p", vm_path],
                    capture_output=True, timeout=5
                )
                break
        if not vm_path:
            vm_path = self.vm_shared_path
        vm_file = f"{vm_path}/{filename}"
        local_file = f"{self.screen_dir}/{filename}"
        cap = subprocess.run(
            ["adb", "-s", self.device_id, "shell", "screencap", "-p", vm_file],
            capture_output=True, text=True, timeout=15
        )
        if cap.returncode != 0:
            return None
        pull = subprocess.run(
            ["adb", "-s", self.device_id, "pull", vm_file, local_file],
            capture_output=True, text=True, timeout=15
        )
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "rm", "-f", vm_file],
            capture_output=True, timeout=5
        )
        if pull.returncode == 0 and os.path.exists(local_file):
            return local_file
        return None

    def find_and_click_with_threshold(self, screen_path, template_name, threshold=0.75):
        if not self.ensure_connection():
            return False, 0.0
        template_path = f"{self.img_dir}/{template_name}"
        if not os.path.exists(template_path):
            return False, 0.0
        src = cv2.imread(screen_path)
        tpl = cv2.imread(template_path)
        if src is None or tpl is None:
            return False, 0.0
        result = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
        if max_val >= threshold:
            x, y = max_loc
            tw, th = tpl.shape[1], tpl.shape[0]
            cx = x + (tw // 2)
            cy = y + (th // 2)
            tap = subprocess.run(
                ["adb", "-s", self.device_id, "shell", "input", "tap", str(cx), str(cy)],
                capture_output=True, text=True, timeout=10
            )
            if tap.returncode == 0:
                return True, max_val
            else:
                return False, max_val
        else:
            return False, max_val

    def find_and_click(self, screen_path, template_name="get_started.png", threshold=0.75):
        success, _ = self.find_and_click_with_threshold(screen_path, template_name, threshold)
        return success

    def find_and_click_with_scale_search(self, screen_path, template_name, base_threshold=0.70, scales=[0.8, 0.9, 1.0, 1.1, 1.2]):
        return self.find_and_click(screen_path, template_name, base_threshold)

    def find_template_progressive(self, template_name, start_threshold=0.70, end_threshold=1.00, step=0.05):
        return False

    def check_template_exists_on_screen(self, template_name="get_started.png", threshold=0.70):
        if not self.ensure_connection():
            return False
        screen = self.take_screenshot(f"check_{template_name}.png")
        if not screen:
            return False
        template_path = f"{self.img_dir}/{template_name}"
        if not os.path.exists(template_path):
            return False
        src = cv2.imread(screen)
        tpl = cv2.imread(template_path)
        if src is None or tpl is None:
            return False
        result = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
        return max_val >= threshold

    def get_current_activity(self):
        if not self.ensure_connection():
            return None
        result = subprocess.run(
            ["adb", "-s", self.device_id, "shell", "dumpsys", "activity", "activities"],
            capture_output=True, text=True, timeout=15
        )
        lines = result.stdout.split("\n")
        for line in lines:
            if "mResumedActivity" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match:
                    pkg = match.group(1)
                    activity = match.group(2)
                    return f"{pkg}/{activity}"
        for line in lines:
            if "mFocusedWindow" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match:
                    pkg = match.group(1)
                    activity = match.group(2)
                    return f"{pkg}/{activity}"
        result2 = subprocess.run(
            ["adb", "-s", self.device_id, "shell", "dumpsys", "window", "windows"],
            capture_output=True, text=True, timeout=15
        )
        lines2 = result2.stdout.split("\n")
        for line in lines2:
            if "mCurrentFocus" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match:
                    pkg = match.group(1)
                    activity = match.group(2)
                    return f"{pkg}/{activity}"
        return None

    def type_text_slow(self, text, delay=0.001):
        if not self.ensure_connection():
            return
        print(f"[{self.device_id}] ⌨️ Yazılıyor: {text}")
        for char in text:
            safe_char = char
            if char == ' ':
                safe_char = '%s'
            elif char == '@':
                safe_char = '@'
            elif char == '.':
                safe_char = '.'
            subprocess.run(
                ["adb", "-s", self.device_id, "shell", "input", "text", safe_char],
                capture_output=True, timeout=5
            )
            time.sleep(delay)
        print(f"[{self.device_id}] ✅ Yazma tamamlandı!")

    def force_stop_app(self, package_name):
        if not self.ensure_connection():
            return False
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "am", "force-stop", package_name],
            capture_output=True, text=True, timeout=10
        )
        time.sleep(2)
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_APP_SWITCH"],
            capture_output=True, timeout=10
        )
        time.sleep(1)
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "input", "swipe", "500", "1000", "500", "100"],
            capture_output=True, timeout=10
        )
        time.sleep(1)
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_HOME"],
            capture_output=True, timeout=10
        )
        time.sleep(2)
        return True

    def clear_app_data(self):
        if not self.package_name:
            return False
        if not self.ensure_connection():
            return False
        subprocess.run(
            ["adb", "-s", self.device_id, "shell", "pm", "clear", self.package_name],
            capture_output=True, text=True, timeout=30
        )
        return True

    def wait_for_element(self, template_name, timeout=20, interval=2, threshold=0.65, click=False):
        start = time.time()
        while time.time() - start < timeout:
            screen = self.take_screenshot(f"wait_{template_name}.png")
            if not screen:
                time.sleep(interval)
                continue
            if self.check_template_exists_on_screen(template_name, threshold=threshold):
                if click:
                    self.find_and_click(screen, template_name, threshold=threshold)
                return True
            time.sleep(interval)
        return False

    def wait_for_dashboard(self, timeout=30, interval=2):
        start = time.time()
        while time.time() - start < timeout:
            screen = self.take_screenshot("dashboard_wait.png")
            if not screen:
                time.sleep(interval)
                continue
            if self.check_template_exists_on_screen("rek_izle.png", threshold=0.6):
                return True
            if self.check_template_exists_on_screen("get_started.png", threshold=0.6):
                return False
            time.sleep(interval)
        return False

    def restart_app(self, package_name):
        if not self.ensure_connection():
            return False
        self.force_stop_app(package_name)
        time.sleep(3)
        result = subprocess.run(
            ["adb", "-s", self.device_id, "shell",
             "monkey", "-p", package_name, "-c", "android.intent.category.LAUNCHER", "1"],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0:
            time.sleep(3)
            return True
        else:
            result2 = subprocess.run(
                ["adb", "-s", self.device_id, "shell",
                 "am", "start", "-n", f"{package_name}/.MainActivity"],
                capture_output=True, text=True, timeout=15
            )
            if result2.returncode == 0:
                time.sleep(3)
                return True
            return False

    def find_and_launch_app(self):
        if not self.ensure_connection():
            return False
        result = subprocess.run(
            ["adb", "-s", self.device_id, "shell", "pm", "list", "packages"],
            capture_output=True, text=True, timeout=30
        )
        packages = []
        for line in result.stdout.strip().split('\n'):
            if line.startswith('package:'):
                pkg = line.replace('package:', '').strip()
                if 'spincoin' in pkg.lower():
                    packages.append(pkg)
        if not packages:
            for line in result.stdout.strip().split('\n'):
                if line.startswith('package:'):
                    pkg = line.replace('package:', '').strip()
                    pkg_lower = pkg.lower()
                    if 'spin' in pkg_lower and 'coin' in pkg_lower:
                        packages.append(pkg)
        if not packages:
            return False
        selected = packages[0]
        self.package_name = selected
        launch = subprocess.run(
            ["adb", "-s", self.device_id, "shell",
             "monkey", "-p", selected, "-c", "android.intent.category.LAUNCHER", "1"],
            capture_output=True, text=True, timeout=10
        )
        if launch.returncode == 0:
            time.sleep(3)
            return True
        launch2 = subprocess.run(
            ["adb", "-s", self.device_id, "shell",
             "am", "start", "-n", f"{selected}/.MainActivity"],
            capture_output=True, text=True, timeout=10
        )
        if "Error" not in launch2.stderr:
            time.sleep(3)
            return True
        return False

    def find_rek_izle_with_recovery(self, template_name="rek_izle.png", max_attempts=3, interval=5):
        for attempt in range(max_attempts):
            screen = self.take_screenshot(f"rek_izle_screen_{attempt}.png")
            if not screen:
                time.sleep(interval)
                continue
            if self.find_and_click(screen, template_name):
                return True
            time.sleep(interval)
        if self.package_name:
            if self.restart_app(self.package_name):
                for attempt in range(max_attempts):
                    screen = self.take_screenshot(f"rek_izle_retry_{attempt}.png")
                    if not screen:
                        time.sleep(interval)
                        continue
                    if self.find_and_click(screen, template_name):
                        return True
                    time.sleep(interval)
        return False

    def wait_for_activity_return(self, target_activity, max_checks=10, interval=10):
        if not self.ensure_connection():
            return False
        print(f"[{self.device_id}] 🎯 Hedef activity: {target_activity}")
        if not target_activity:
            return False
        for check in range(max_checks):
            if not self.ensure_app_healthy():
                print(f"[{self.device_id}] ⚠️ Uygulama sağlıksız, beklemeye devam...")
                time.sleep(interval)
                continue
            print(f"[{self.device_id}] ⏳ {interval}s bekle, geri bas...")
            time.sleep(interval)
            try:
                subprocess.run(
                    ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_BACK"],
                    capture_output=True, timeout=15
                )
            except:
                pass
            time.sleep(2)
            current = self.get_current_activity()
            print(f"[{self.device_id}] 📍 Mevcut: {current}")
            if not current:
                continue
            if current == target_activity:
                print(f"[{self.device_id}] ✅ TAM ACTIVITY EŞLEŞTİ!")
                return True
            else:
                print(f"[{self.device_id}] ❌ Eşleşmedi! Beklenen: {target_activity} | Mevcut: {current}")
        print(f"[{self.device_id}] ❌ {max_checks} deneme sonunda activity eşleşmedi.")
        return False

    def send_earn_roll_requests(self):
        if not self.ensure_connection():
            return False

        url = "https://spincoin.appmobile.top/graphql"

        payload = {
            "operationName": "earnRollGame",
            "variables": {
                "token": "token_recaptcha"
            },
            "query": "mutation earnRollGame($token: String) {\n  earnRollGame(token: $token) {\n    user {\n      id\n      balance\n      credits\n      username\n      email\n      admin\n      status\n      createAt\n      log\n      xp\n      level\n      next_level\n      bonus_level\n      address_fp\n      bonus_loyalty\n      total_earn\n      statistics_earn {\n        id\n        clicks\n        total\n        __typename\n      }\n      __typename\n    }\n    result\n    spin {\n      spinOne\n      spinTwo\n      __typename\n    }\n    notification\n    __typename\n  }\n}\n"
        }

        headers = {
            'User-Agent': "Mozilla/5.0 (Linux; Android 12; SM-A226B Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/101.0.4951.61 Mobile Safari/537.36",
            'Accept-Encoding': "gzip, deflate",
            'Content-Type': "application/json",
            'authorization': self.authorization,
            'origin': "https://spincoin.appmobile.top",
            'x-requested-with': "com.spincoin.appmobile.top",
            'sec-fetch-site': "same-origin",
            'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty",
            'referer': "https://spincoin.appmobile.top/dashboard",
            'accept-language': "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
        }

        print(f"\n[{self.device_id}] 📡 POST İSTEKLERİ - {self.gmail}")
        success_count = 0
        self.spin_failed = False

        for i in range(11):
            try:
                response = requests.post(url, json=payload, headers=headers, timeout=30)
                if response.status_code == 200:
                    data = response.json()
                    if 'errors' in data and data['errors']:
                        error_msg = data['errors'][0].get('message', '')
                        if "no more spins" in error_msg.lower():
                            if success_count > 0:
                                print(f"[{self.device_id}] ℹ️ Spin hakkı tükendi, {success_count} spin başarılı. Döngü tamamlandı.")
                                return True
                            else:
                                print(f"[{self.device_id}] ❌ Spin hakkı tükendi ama hiç spin başarılı olmadı.")
                                self.spin_failed = True
                                return False
                        else:
                            if success_count == 0:
                                self.spin_failed = True
                            print(f"[{self.device_id}] ⚠️ Hata: {error_msg}, devam ediliyor...")
                            continue
                    if data and 'data' in data and data['data']:
                        earn_data = data['data'].get('earnRollGame')
                        if earn_data:
                            result = earn_data.get('result')
                            if result is not False and result is not None:
                                success_count += 1
                                user_data = earn_data.get('user', {})
                                balance = user_data.get('balance')
                                if balance is not None:
                                    try:
                                        self.last_balance = float(balance)
                                        print(f"[{self.device_id}] ✅ Spin başarılı, balance: {self.last_balance} (Toplam: {success_count})")
                                    except:
                                        pass
                                if success_count >= 10:
                                    print(f"[{self.device_id}] ✅ 10 spin tamamlandı!")
                                    return True
                            else:
                                if success_count == 0:
                                    self.spin_failed = True
                                print(f"[{self.device_id}] ⚠️ Spin sonucu başarısız, devam ediliyor...")
                                continue
                    else:
                        if success_count == 0:
                            self.spin_failed = True
                        print(f"[{self.device_id}] ⚠️ Geçersiz yanıt formatı, devam ediliyor...")
                        continue
                else:
                    if success_count == 0:
                        self.spin_failed = True
                    print(f"[{self.device_id}] ⚠️ HTTP {response.status_code}, devam ediliyor...")
                    continue
            except Exception as e:
                print(f"[{self.device_id}] ❌ Hata: {e}")
                if success_count == 0:
                    self.spin_failed = True

            if i < 10:
                time.sleep(1.6)

        if success_count >= 10:
            print(f"[{self.device_id}] ✅ {success_count}/11 spin başarılı!")
            return True
        else:
            print(f"[{self.device_id}] ⚠️ {success_count}/11 spin başarılı, hedefe ulaşılamadı.")
            return False

    def check_and_click_logout(self):
        for attempt in range(3):
            time.sleep(4)
            screen = self.take_screenshot(f"logout_attempt_{attempt}.png")
            if not screen:
                continue
            found, _ = self.find_and_click_with_threshold(screen, "logout.png", threshold=0.7)
            if found:
                for i in range(4):
                    time.sleep(2)
                    subprocess.run(
                        ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_BACK"],
                        capture_output=True, timeout=10
                    )
                return True
        return False

    def perform_initial_setup_flow(self):
        if not self.ensure_connection():
            return False
        for attempt in range(1, 4):
            if not self.wait_for_element("get_started.png", timeout=15, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("setup_get_started.png")
            if not screen or not self.find_and_click(screen, "get_started.png"):
                time.sleep(3)
                continue
            if not self.wait_for_element("email.png", timeout=15, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("setup_email.png")
            if not screen or not self.find_and_click(screen, "email.png"):
                time.sleep(3)
                continue
            time.sleep(2)
            self.type_text_slow(self.gmail, delay=0.001)
            time.sleep(3)
            if not self.wait_for_element("login.png", timeout=15, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("setup_login.png")
            if not screen or not self.find_and_click(screen, "login.png"):
                time.sleep(3)
                continue
            if not self.wait_for_dashboard(timeout=30):
                time.sleep(3)
                continue
            return True
        return False

    def initial_setup(self):
        if not self.ensure_connection():
            return False
        for attempt in range(1, 4):
            if not self.find_and_launch_app():
                time.sleep(3)
                continue
            if not self.wait_for_element("get_started.png", timeout=20, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("current_screen.png")
            if not screen or not self.find_and_click(screen, "get_started.png"):
                time.sleep(3)
                continue
            if not self.wait_for_element("email.png", timeout=15, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("email_screen.png")
            if not screen or not self.find_and_click(screen, "email.png"):
                time.sleep(3)
                continue
            time.sleep(2)
            self.type_text_slow(self.gmail, delay=0.001)
            time.sleep(3)
            if not self.wait_for_element("login.png", timeout=15, interval=2, click=False):
                time.sleep(3)
                continue
            screen = self.take_screenshot("login_screen.png")
            if not screen or not self.find_and_click(screen, "login.png"):
                time.sleep(3)
                continue
            if not self.wait_for_dashboard(timeout=30):
                time.sleep(3)
                continue
            return True
        return False

    # ============ GÜNCELLENEN run_single_loop_with_recovery ============
    def run_single_loop_with_recovery(self):
        if not self.find_and_launch_app():
            print(f"[{self.device_id}] ❌ Uygulama başlatılamadı!")
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        self.target_balance = random.randint(10000, 15000)
        print(f"\n[{self.device_id}] 🎯 Yeni hedef balance: {self.target_balance}")
        print(f"[{self.device_id}] 🔄 DÖNGÜ BAŞLIYOR - {self.gmail}")

        get_started_var = False
        for attempt in range(3):
            if not self.find_and_launch_app():
                time.sleep(2)
                continue
            screen_path = self.take_screenshot(f"check_get_started_{attempt}.png")
            if screen_path:
                template_path = f"{self.img_dir}/get_started.png"
                if os.path.exists(template_path):
                    src = cv2.imread(screen_path)
                    tpl = cv2.imread(template_path)
                    if src is not None and tpl is not None:
                        result = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
                        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
                        if max_val >= 0.65:
                            get_started_var = True
                            break
            time.sleep(2)

        if get_started_var:
            if not self.perform_initial_setup_flow():
                if self.package_name:
                    self.force_stop_app(self.package_name)
                    self.clear_app_data()
                return False
            time.sleep(2)

        if not self.find_rek_izle_with_recovery("rek_izle.png", max_attempts=3, interval=5):
            print(f"[{self.device_id}] ❌ rek_izle bulunamadı!")
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        target_activity = self.get_current_activity()
        if not target_activity:
            if self.package_name:
                self.restart_app(self.package_name)
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        if not self.wait_for_activity_return(target_activity, max_checks=10, interval=10):
            print(f"[{self.device_id}] ❌ Activity eşleşmedi!")
            if self.package_name:
                self.restart_app(self.package_name)
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        time.sleep(3)
        if self.package_name:
            self.force_stop_app(self.package_name)
            time.sleep(2)
            if not self.restart_app(self.package_name):
                if self.package_name:
                    self.force_stop_app(self.package_name)
                    self.clear_app_data()
                return False
        else:
            return False

        spin_result = self.send_earn_roll_requests()

        if not spin_result and self.spin_failed:
            print(f"[{self.device_id}] ⚠️ Spin başarısız, hesap izole ediliyor...")
            self.isolate_account(self.gmail)
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        if not spin_result:
            print(f"[{self.device_id}] ⚠️ POST istekleri başarısız oldu!")
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        self.force_stop_app(self.package_name)
        time.sleep(2)
        if not self.restart_app(self.package_name):
            if self.package_name:
                self.force_stop_app(self.package_name)
                self.clear_app_data()
            return False

        logout_found = self.check_and_click_logout()
        if logout_found:
            self.force_stop_app(self.package_name)
            self.clear_app_data()
        else:
            self.force_stop_app(self.package_name)

        print(f"[{self.device_id}] ✅ Döngü tamamlandı!")
        return True

    def run_loops_with_recovery(self, loop_count):
        self.total_devices = self.get_total_devices()
        if self.total_devices == 0:
            print(f"[{self.device_id}] ❌ Veritabanında hesap bulunamadı!")
            return
        print(f"[{self.device_id}] 📊 Toplam {self.total_devices} hesap bulundu.")
        loop_index = 0
        attempt_index = 0
        start_index = self.current_device_index % self.total_devices

        while loop_index < loop_count:
            print(f"\n[{self.device_id}] 🔄 DÖNGÜ {loop_index+1}/{loop_count} (Deneme {attempt_index+1})")
            self.spin_failed = False

            # Yeni index hesaplama: sıralı ve ardışık
            # Her döngüde cihaz sayısı kadar atla
            device_index = (start_index + loop_index * self.device_count) % self.total_devices

            time.sleep(0.3)

            if not self.acquire_account_by_index(device_index):
                print(f"[{self.device_id}] ⚠️ Hesap alınamadı, döngü atlanıyor.")
                loop_index += 1
                attempt_index += 1
                continue

            self.loop_success = 0
            self.loop_failed = 0
            self.last_balance = None
            self.start_time = self.get_current_time()
            self.crash_recovery_attempts = 0

            result = self.run_single_loop_with_recovery()

            if result:
                self.loop_success = 1
                loop_index += 1
                print(f"[{self.device_id}] ✅ Döngü başarıyla tamamlandı!")
            else:
                self.loop_failed = 1
                loop_index += 1
                print(f"[{self.device_id}] ❌ Döngü başarısız oldu, atlanıyor...")

            attempt_index += 1

            log_entry = {
                "gmail": self.gmail,
                "authorization": self.authorization,
                "start_time": self.start_time,
                "end_time": self.get_current_time(),
                "duration": self.calculate_time_diff(self.start_time, self.get_current_time()),
                "loop_success": self.loop_success,
                "loop_failed": self.loop_failed,
                "sol_value": f"{self.sol_value:.8f}" if self.sol_value else None,
                "last_balance": self.last_balance,
                "status": "COMPLETED" if result else "ERROR",
                "device_id": self.device_id
            }

            if self.last_balance and self.sol_value:
                try:
                    sol_amount = (self.last_balance / 1000) * self.sol_value
                    log_entry["sol_amount"] = f"{sol_amount:.8f}"
                except:
                    pass

            self.log_data = log_entry
            self.save_log_to_file()
            self.release_account()

            if loop_index < loop_count:
                print(f"[{self.device_id}] ⏳ Bir sonraki döngü için {self.wait_between_loops} saniye bekleniyor...")
                time.sleep(self.wait_between_loops)

        print(f"\n[{self.device_id}] 📊 SONUÇ - {loop_count} döngü tamamlandı.")

    def run_single_loop(self):
        return self.run_single_loop_with_recovery()

    def run_loops(self, loop_count):
        return self.run_loops_with_recovery(loop_count)


# ============================================================================
# SPINCOIN OTOMASYON
# ============================================================================

class SpinCoinAutomation:
    def __init__(self, db_manager=None):
        self.work_dir = "/storage/emulated/0/Download/spincoin"
        self.img_dir = f"{self.work_dir}/Pixel_1"
        self.devices = []
        self.device_objects = []
        self.wait_between_loops = 5
        self.db_manager = db_manager
        self.dashboard_app = None
        self.device_count = 0

    def connect_adb(self):
        print("=" * 50)
        print("ADB BAĞLANTI")
        print("=" * 50)

        subprocess.run(["adb", "start-server"], capture_output=True, timeout=10)
        time.sleep(1)

        while True:
            ip = input("\n[1/3] IP adresi (örn: 192.168.1.100): ").strip()
            if self._validate_ip(ip):
                break
            print("❌ Geçersiz IP!")

        managed_count = self.db_manager.get_managed_device_count() if self.db_manager else 0
        if managed_count == 0:
            print("\n❌ Veritabanında hiç cihaz kaydı yok! Lütfen önce cihaz ekleyin.")
            return False

        available = self.db_manager.get_available_device_count() if self.db_manager else 0
        print(f"\n📱 Veritabanında toplam {managed_count} hesap var, müsait: {available}")

        while True:
            try:
                count = int(input(f"Kaç cihaz kullanmak istiyorsunuz? (1-{managed_count}): ").strip())
                if 1 <= count <= managed_count:
                    break
                print(f"❌ Lütfen 1 ile {managed_count} arasında bir sayı girin!")
            except:
                print("❌ Geçerli bir sayı girin!")

        if count > available:
            print(f"⚠️ Uyarı: {count} cihaz için sadece {available} müsait hesap var. Fazla cihazlar bekleyecek veya hata alacak.")

        self.device_count = count

        ports = []
        print(f"{count} adet port girin:")
        for i in range(count):
            while True:
                try:
                    port = int(input(f"  Port {i+1}: ").strip())
                    if 1 <= port <= 65535:
                        ports.append(port)
                        break
                except:
                    pass
                print("    ❌ Geçersiz port!")

        print(f"\nBağlanıyor...")
        connected = []
        for port in ports:
            addr = f"{ip}:{port}"
            subprocess.run(["adb", "disconnect", addr], capture_output=True, timeout=5)
            time.sleep(0.5)

            result = subprocess.run(
                ["adb", "connect", addr],
                capture_output=True, text=True, timeout=15
            )
            if "connected" in result.stdout.lower() or "already" in result.stdout.lower():
                print(f"  ✅ {addr}")
                connected.append(addr)
            else:
                print(f"  ❌ {addr}")

        time.sleep(2)

        devices_result = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=15)
        self.devices = []
        for line in devices_result.stdout.strip().split('\n')[1:]:
            if '\t' in line and 'device' in line:
                device_id = line.split('\t')[0].strip()
                self.devices.append(device_id)

        print(f"\n📱 Bağlı cihazlar: {len(self.devices)}")
        for d in self.devices:
            print(f"   - {d}")

        if len(self.devices) < count:
            print(f"❌ Sadece {len(self.devices)} cihaz bağlandı, {count} gerekli!")
            return False

        print(f"\n✅ {count} cihaz bağlandı, her cihaz dinamik olarak bir hesap alacak.")
        return True

    def _validate_ip(self, ip):
        parts = ip.split('.')
        if len(parts) != 4:
            return False
        try:
            for p in parts:
                num = int(p)
                if num < 0 or num > 255:
                    return False
            return True
        except:
            return False

    def create_device_objects(self):
        for i, device_id in enumerate(self.devices[:self.device_count]):
            device_obj = SpinCoinDevice(
                device_id=device_id,
                work_dir=self.work_dir,
                img_dir=self.img_dir,
                db_manager=self.db_manager,
                wait_between_loops=self.wait_between_loops,
                device_count=self.device_count  # toplam cihaz sayısı
            )
            device_obj.current_device_index = i
            self.device_objects.append(device_obj)
        print(f"\n✅ {len(self.device_objects)} cihaz nesnesi oluşturuldu.")

    def run_device_thread(self, device_obj, loop_count):
        try:
            print(f"[{device_obj.device_id}] 🕐 Başlangıç: {device_obj.get_current_time()}")
            device_obj.total_devices = device_obj.get_total_devices()
            if device_obj.total_devices == 0:
                print(f"[{device_obj.device_id}] ❌ Veritabanında hiç hesap yok!")
                return
            if not device_obj.acquire_account_by_index(device_obj.current_device_index):
                print(f"[{device_obj.device_id}] ❌ İlk kurulum için hesap alınamadı (index {device_obj.current_device_index})!")
                return
            if not device_obj.initial_setup():
                print(f"[{device_obj.device_id}] ❌ İlk kurulum başarısız!")
                device_obj.release_account()
                return
            device_obj.release_account()
            device_obj.run_loops_with_recovery(loop_count)
        except SystemExit:
            raise
        except Exception as e:
            print(f"[{device_obj.device_id}] 💥 Thread hatası: {e}")
        finally:
            if device_obj.gmail:
                device_obj.release_account()

    def setup_dashboard(self):
        self.dashboard_app = SpinCoinDashboard(self.db_manager)
        return self.dashboard_app

    def run_bot(self):
        print("=" * 60)
        print("SPINCOIN AUTOMATION - ÇOKLU CİHAZ (SIRALI HESAP TAHMİSİ)")
        print("=" * 60)

        if self.db_manager:
            self.db_manager.reset_all_devices()

        if not self.connect_adb():
            print("❌ ADB bağlantısı başarısız!")
            return False

        self.create_device_objects()

        while True:
            try:
                loop_count = int(input("\n🔄 Kaç defa döngü dönecek? (Max 1000): ").strip())
                if 1 <= loop_count <= 1000:
                    break
                else:
                    print("❌ Lütfen 1 ile 1000 arasında bir sayı girin!")
            except:
                print("❌ Geçerli bir sayı girin!")

        while True:
            try:
                wait_input = input("\n⏳ Döngüler arası bekleme süresi (saniye) [Varsayılan: 5]: ").strip()
                if wait_input == "":
                    self.wait_between_loops = 5
                    break
                wait_val = int(wait_input)
                if wait_val >= 0:
                    self.wait_between_loops = wait_val
                    break
                else:
                    print("❌ 0 veya pozitif bir sayı girin!")
            except:
                print("❌ Geçerli bir sayı girin!")

        print(f"\n✅ Döngüler arası bekleme: {self.wait_between_loops} saniye")

        for device_obj in self.device_objects:
            device_obj.wait_between_loops = self.wait_between_loops

        print("\n" + "="*60)
        print("SOL DEĞERİ GİRİN (her cihaz için ayrı)")
        print("="*60)
        for device_obj in self.device_objects:
            device_obj.collect_sol_value()

        print(f"\n🚀 {len(self.device_objects)} cihaz aynı anda başlatılıyor...")
        threads = []

        try:
            for device_obj in self.device_objects:
                t = threading.Thread(
                    target=self.run_device_thread,
                    args=(device_obj, loop_count),
                    name=f"Device-{device_obj.device_id}"
                )
                threads.append(t)
                t.start()
                time.sleep(2)

            print(f"\n⏳ Tüm cihazlar tamamlanana kadar bekleniyor...")
            for t in threads:
                t.join()

        except KeyboardInterrupt:
            print("\n⚠️ Kullanıcı tarafından durduruldu!")
            for t in threads:
                t.join(timeout=5)

        print("\n" + "=" * 60)
        print("🏁 TÜM CİHAZLAR TAMAMLANDI")
        print("=" * 60)
        for device_obj in self.device_objects:
            print(f"  Cihaz {device_obj.device_id}: {loop_count} döngü tamamlandı")
        print("=" * 60)

        if self.db_manager:
            self.db_manager.reset_all_devices()

        return True

    def run(self):
        print("=" * 60)
        print("SPINCOIN AUTOMATION - ÇOKLU CİHAZ + DASHBOARD")
        print("=" * 60)
        print("\nSeçenekler:")
        print("  [1] Bot'u çalıştır (Dashboard ile birlikte)")
        print("  [2] Sadece Dashboard'u başlat")
        print("  [3] Sadece Bot'u çalıştır (Dashboard olmadan)")

        while True:
            try:
                choice = int(input("\nSeçiminiz: ").strip())
                if choice in [1, 2, 3]:
                    break
            except:
                pass
            print("❌ Geçerli seçenek girin (1-3)!")

        if choice == 1:
            dashboard_thread = threading.Thread(
                target=self._run_dashboard,
                name="DashboardThread"
            )
            dashboard_thread.daemon = True
            dashboard_thread.start()
            print("\n✅ Dashboard arka planda başlatılıyor...")
            print("   🌐 http://localhost:5000 adresinden erişebilirsiniz")
            time.sleep(2)
            return self.run_bot()
        elif choice == 2:
            self._run_dashboard()
            return True
        else:
            return self.run_bot()

    def _run_dashboard(self):
        if not self.dashboard_app:
            self.setup_dashboard()
        self.dashboard_app.run(host='0.0.0.0', port=5000, debug=False)


# ============================================================================
# FLASK DASHBOARD
# ============================================================================

class SpinCoinDashboard:
    def __init__(self, db_manager):
        self.app = Flask(__name__)
        self.app.secret_key = 'spincoin_dashboard_secret_key_2026'
        self.db = db_manager
        self.setup_routes()
        self.setup_template_filters()

    def setup_template_filters(self):
        @self.app.template_filter('format_datetime')
        def format_datetime(value):
            if value:
                try:
                    dt = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
                    return dt.strftime("%d.%m.%Y %H:%M")
                except:
                    return value
            return value

        @self.app.template_filter('truncate')
        def truncate(value, length=50):
            if value and len(value) > length:
                return value[:length] + '...'
            return value

    def setup_routes(self):
        app = self.app

        def login_required(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if not session.get('logged_in'):
                    return redirect(url_for('login'))
                return f(*args, **kwargs)
            return decorated_function

        @app.route('/')
        @login_required
        def dashboard():
            return render_template('dashboard.html')

        @app.route('/login', methods=['GET', 'POST'])
        def login():
            if request.method == 'POST':
                username = request.form.get('username')
                password = request.form.get('password')
                if username == 'Admin' and password == '1968Hram':
                    session['logged_in'] = True
                    return jsonify({'success': True})
                return jsonify({'success': False, 'message': 'Geçersiz kullanıcı adı veya şifre!'})
            return render_template('login.html')

        @app.route('/logout')
        def logout():
            session.pop('logged_in', None)
            return redirect(url_for('login'))

        @app.route('/api/stats')
        @login_required
        def get_stats():
            period = request.args.get('period', 'daily')
            stats = self.db.get_stats_by_period(period)
            return jsonify(stats)

        @app.route('/api/logs')
        @login_required
        def get_logs():
            limit = 999999
            offset = request.args.get('offset', 0, type=int)
            date_filter = request.args.get('date', None)
            gmail_filter = request.args.get('gmail', None)
            logs = self.db.get_logs(limit, offset, date_filter, gmail_filter)
            return jsonify(logs)

        @app.route('/api/devices')
        @login_required
        def get_devices():
            devices = self.db.get_device_summary()
            return jsonify(devices)

        @app.route('/api/log/<int:log_id>')
        @login_required
        def get_log_detail(log_id):
            detail = self.db.get_log_detail(log_id)
            if detail:
                return jsonify(detail)
            return jsonify({'error': 'Log bulunamadı'}), 404

        @app.route('/api/dashboard-summary')
        @login_required
        def get_dashboard_summary():
            return jsonify(self.db.get_dashboard_summary())

        # ========== YENİ ROUTE'LAR ==========
        @app.route('/api/daily-last-logs')
        @login_required
        def get_daily_last_logs():
            logs = self.db.get_daily_last_logs()
            return jsonify(logs)

        @app.route('/api/account-logs/<gmail>')
        @login_required
        def get_account_logs(gmail):
            logs = self.db.get_account_logs(gmail)
            return jsonify(logs)
        # =====================================

        @app.route('/api/managed-devices', methods=['GET'])
        @login_required
        def get_managed_devices():
            devices = self.db.get_managed_devices()
            return jsonify(devices)

        @app.route('/api/managed-devices', methods=['POST'])
        @login_required
        def add_managed_device():
            data = request.get_json()
            gmail = data.get('gmail')
            auth = data.get('authorization')
            if not gmail or not auth:
                return jsonify({'success': False, 'message': 'Gmail ve Authorization gerekli'}), 400
            try:
                device_id = self.db.add_managed_device(gmail, auth)
                return jsonify({'success': True, 'id': device_id})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/managed-devices/<int:device_id>', methods=['PUT'])
        @login_required
        def update_managed_device(device_id):
            data = request.get_json()
            gmail = data.get('gmail')
            auth = data.get('authorization')
            if not gmail or not auth:
                return jsonify({'success': False, 'message': 'Gmail ve Authorization gerekli'}), 400
            try:
                updated = self.db.update_managed_device(device_id, gmail, auth)
                if updated:
                    return jsonify({'success': True})
                else:
                    return jsonify({'success': False, 'message': 'Cihaz bulunamadı'}), 404
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/managed-devices/<int:device_id>', methods=['DELETE'])
        @login_required
        def delete_managed_device(device_id):
            try:
                deleted = self.db.delete_managed_device(device_id)
                if deleted:
                    return jsonify({'success': True})
                else:
                    return jsonify({'success': False, 'message': 'Cihaz bulunamadı'}), 404
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

    def run(self, host='0.0.0.0', port=5000, debug=False):
        self.app.run(host=host, port=5000, debug=debug, use_reloader=False)


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

if __name__ == "__main__":
    db = DatabaseManager()
    bot = SpinCoinAutomation(db_manager=db)
    bot.run()
