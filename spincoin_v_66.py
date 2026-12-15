#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# spincoin_v_66.py → v66 (Ağ Reset Koruması Güçlendirildi — Tüm Ağ İşlemlerinde Kilit)
#
# v66 Değişiklikleri (v65 üzerine):
# 1. KRİTİK BUG FIX: Global ağ reset bayrağı artık sadece spin/hesap başında değil,
#    TÜM ağ kullanan işlemlerde kontrol ediliyor:
#       - Withdraw (çekim) 3-5 dk insanımsı bekleme içinde
#       - Login akışı başında ve kritik adımlarda
#       - send_earn_roll_requests (spin POST) döngüsünde her istek öncesi
#       - Token refresh öncesi
#       - Uzun countdown beklemelerinde
# 2. _countdown_wait → network-reset aware: bayrak kalkarsa bekleme kesilir, bayrak inene
#    kadar beklenir, sonra kalan süre devam eder (veya işlem güvenli noktaya çekilir).
# 3. _wait_if_network_reset_active güçlendirildi: daha sık log + kendi cihazı skip.
# 4. Withdraw sırasında uçak modu açılırsa diğer cihazlar artık çökmez; bekler.
# 5. ConnectionError / timeout durumlarında bayrak kontrolü yapılarak gereksiz exception
#    zinciri engellenir.
#
# v65'den gelenler:
# 1. GLOBAL AĞ RESET KİLİDİ (bayrak + MacroDroid senkron)
# 2. DatabaseManager set_network_reset / is_network_reset_active
# 3. _notify_and_wait_for_resume / _notify_and_wait_for_new_user
# 4. run_loops_with_recovery hesap + spin öncesi kontrol
#
# v64'den gelenler:
# 1. WITHDRAW DÜZELTİLDİ: withdrawn_emails / withdrawn_details her tur başında sıfırlanır.
# 2. max_consecutive_failures 3 → 1.
# 3. HEDEF BALANCE MODU: 1=Otomatik (+1000..1500), 2=Kullanıcı sabit delta.
# 4. Reklam izleme 3 aşamalı + tek deneme + 5x fail → MacroDroid.
# 5. UIAutomator2 + elements.json dinamik tıklama.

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

# UIAutomator2 Import
try:
    import uiautomator2 as u2
    U2_AVAILABLE = True
except ImportError:
    U2_AVAILABLE = False
    print("⚠️ UIAutomator2 kütüphanesi yüklü değil! 'pip install uiautomator2' komutunu çalıştırın.")

# SSL uyarılarını sustur
try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass


def normalize_bearer(token):
    """Her zaman 'Bearer xxx' formatında döner."""
    if not token:
        return ""
    token = token.strip()
    if token.startswith("Bearer "):
        return token
    return f"Bearer {token}"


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
            for col in ['in_use', 'locked_by', 'proxy_ip', 'proxy_port', 'user_agent',
                        'proxy_username', 'proxy_password', 'assigned_device_index']:
                if col not in columns:
                    if col in ('proxy_port', 'assigned_device_index'):
                        cursor.execute(f"ALTER TABLE devices ADD COLUMN {col} INTEGER")
                    else:
                        cursor.execute(f"ALTER TABLE devices ADD COLUMN {col} TEXT")
            
            cursor.execute("PRAGMA table_info(device_status)")
            status_cols = [col[1] for col in cursor.fetchall()]
            if 'last_user_email' not in status_cols:
                cursor.execute("ALTER TABLE device_status ADD COLUMN last_user_email TEXT")
            conn.commit()

    def init_database(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, gmail TEXT NOT NULL,
                authorization TEXT, start_time TEXT, end_time TEXT, duration TEXT,
                sol_value REAL, last_balance REAL, sol_amount REAL,
                loop_success INTEGER DEFAULT 0, loop_failed INTEGER DEFAULT 0,
                status TEXT, error_message TEXT, device_id TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            cursor.execute('''CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT, gmail TEXT UNIQUE,
                authorization TEXT, last_active TEXT,
                total_success INTEGER DEFAULT 0, total_failed INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, in_use INTEGER DEFAULT 0,
                locked_by TEXT, proxy_ip TEXT, proxy_port INTEGER, user_agent TEXT,
                proxy_username TEXT, proxy_password TEXT,
                assigned_device_index INTEGER DEFAULT NULL)''')
            cursor.execute('''CREATE TABLE IF NOT EXISTS daily_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT UNIQUE,
                total_balance REAL, total_sol REAL, total_success INTEGER,
                total_failed INTEGER, device_count INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            cursor.execute('''CREATE TABLE IF NOT EXISTS device_status (
                device_name TEXT PRIMARY KEY,
                status TEXT,
                last_user_email TEXT,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
            conn.commit()

    def migrate_legacy_data(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM devices")
            if cursor.fetchone()[0] > 0:
                self._normalize_all_tokens()
                return
            cursor.execute('''SELECT DISTINCT gmail, authorization FROM logs
                WHERE gmail IS NOT NULL AND gmail != '' ORDER BY id DESC''')
            rows = cursor.fetchall()
            for gmail, auth in rows:
                try:
                    cursor.execute("INSERT INTO devices (gmail, authorization) VALUES (?, ?)",
                                   (gmail, normalize_bearer(auth)))
                except sqlite3.IntegrityError:
                    continue
            conn.commit()
            if len(rows) > 0:
                print(f"✅ Migrasyon: {len(rows)} cihaz aktarıldı (Bearer normalize)")

    def _normalize_all_tokens(self):
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, authorization FROM devices WHERE authorization IS NOT NULL AND authorization != ''")
                rows = cursor.fetchall()
                updated = 0
                for row_id, auth in rows:
                    normalized = normalize_bearer(auth)
                    if normalized != auth:
                        cursor.execute("UPDATE devices SET authorization = ? WHERE id = ?",
                                       (normalized, row_id))
                        updated += 1
                if updated > 0:
                    conn.commit()
                    print(f"🔧 {updated} token Bearer formatına çevrildi")
        except Exception as e:
            print(f"⚠️ Token normalize hatası: {e}")

    def get_device_status(self, device_name):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status, last_user_email, updated_at FROM device_status WHERE device_name = ?", (device_name,))
            row = cursor.fetchone()
            if row:
                return {"status": row[0], "last_user_email": row[1], "updated_at": row[2]}
            return {"status": None, "last_user_email": None, "updated_at": None}

    def set_device_status(self, device_name, status, last_user_email=None):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            if last_user_email is None:
                cursor.execute('''INSERT INTO device_status (device_name, status, updated_at)
                    VALUES (?, ?, datetime('now'))
                    ON CONFLICT(device_name) DO UPDATE SET
                        status = excluded.status,
                        updated_at = datetime('now')''', (device_name, status))
            else:
                cursor.execute('''INSERT INTO device_status (device_name, status, last_user_email, updated_at)
                    VALUES (?, ?, ?, datetime('now'))
                    ON CONFLICT(device_name) DO UPDATE SET
                        status = excluded.status,
                        last_user_email = excluded.last_user_email,
                        updated_at = datetime('now')''', (device_name, status, last_user_email))
            conn.commit()
            return True

    def list_device_statuses(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT device_name, status, last_user_email, updated_at FROM device_status ORDER BY device_name")
            return [dict(row) for row in cursor.fetchall()]

    # ------------------------------------------------------------------
    # v65: Global ağ reset kilidi (çoklu cihaz senkronizasyonu)
    # Bir cihaz uçak modu (temiz IP) isterse diğerleri otomatik bekler.
    # ------------------------------------------------------------------
    def set_network_reset(self, active: bool, by_device: str = None):
        """Global ağ reset bayrağını aç/kapat."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS global_flags (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    updated_at TEXT
                )
            """)
            if active:
                cursor.execute("""
                    INSERT OR REPLACE INTO global_flags (key, value, updated_at)
                    VALUES ('network_reset', ?, datetime('now'))
                """, (by_device or 'unknown',))
            else:
                cursor.execute("DELETE FROM global_flags WHERE key = 'network_reset'")
            conn.commit()

    def is_network_reset_active(self):
        """Aktif ağ reseti varsa yapan cihaz adını, yoksa None döner."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("SELECT value FROM global_flags WHERE key = 'network_reset'")
                row = cursor.fetchone()
                return row[0] if row else None
            except sqlite3.OperationalError:
                # Tablo henüz yoksa reset yok demektir
                return None

    def save_log(self, log_data):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''INSERT INTO logs (gmail, authorization, start_time, end_time,
                duration, sol_value, last_balance, sol_amount, loop_success, loop_failed,
                status, error_message, device_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (log_data.get('gmail'), log_data.get('authorization'),
                 log_data.get('start_time'), log_data.get('end_time'),
                 log_data.get('duration'), log_data.get('sol_value'),
                 log_data.get('last_balance'), log_data.get('sol_amount'),
                 log_data.get('loop_success', 0), log_data.get('loop_failed', 0),
                 log_data.get('status', 'COMPLETED'), log_data.get('error_message'),
                 log_data.get('device_id')))
            conn.commit()

    def get_logs(self, limit=999999, offset=0, date_filter=None, gmail_filter=None):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            query = "SELECT * FROM logs WHERE 1=1"; params = []
            if date_filter: query += " AND date(start_time) = ?"; params.append(date_filter)
            if gmail_filter: query += " AND gmail = ?"; params.append(gmail_filter)
            query += " ORDER BY id DESC LIMIT ? OFFSET ?"; params.extend([limit, offset])
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_stats_by_period(self, period='daily'):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            if period == 'hourly':
                query = '''SELECT strftime('%Y-%m-%d %H:00:00', start_time) as period,
                    COUNT(*) as count, AVG(last_balance) as avg_balance, AVG(sol_amount) as avg_sol,
                    SUM(loop_success) as total_success, SUM(loop_failed) as total_failed
                    FROM logs WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period ORDER BY period DESC LIMIT 48'''
            elif period == 'daily':
                query = '''SELECT date(start_time) as period, COUNT(*) as count,
                    AVG(last_balance) as avg_balance, AVG(sol_amount) as avg_sol,
                    SUM(loop_success) as total_success, SUM(loop_failed) as total_failed
                    FROM logs WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period ORDER BY period DESC LIMIT 30'''
            else:
                query = '''SELECT strftime('%Y-%m', start_time) as period, COUNT(*) as count,
                    AVG(last_balance) as avg_balance, AVG(sol_amount) as avg_sol,
                    SUM(loop_success) as total_success, SUM(loop_failed) as total_failed
                    FROM logs WHERE last_balance IS NOT NULL AND start_time IS NOT NULL
                    GROUP BY period ORDER BY period DESC LIMIT 12'''
            cursor.execute(query)
            return [dict(row) for row in cursor.fetchall()]

    def get_device_summary(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            cursor.execute('''SELECT gmail, COUNT(*) as total_runs,
                SUM(loop_success) as total_success, SUM(loop_failed) as total_failed,
                AVG(last_balance) as avg_balance, AVG(sol_amount) as avg_sol,
                MAX(start_time) as last_run, MAX(end_time) as last_end
                FROM logs WHERE gmail IS NOT NULL GROUP BY gmail ORDER BY last_run DESC''')
            return [dict(row) for row in cursor.fetchall()]

    def get_log_detail(self, log_id):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            cursor.execute('SELECT * FROM logs WHERE id = ?', (log_id,))
            result = cursor.fetchone()
            return dict(result) if result else None

    def get_dashboard_summary(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) as total FROM logs'); total_logs = cursor.fetchone()['total']
            cursor.execute("SELECT COUNT(*) as total FROM logs WHERE status IN ('COMPLETED', 'RUNNING')")
            total_success = cursor.fetchone()['total'] or 0
            cursor.execute("SELECT COUNT(*) as total FROM logs WHERE status IN ('ERROR', 'CONNECTION_LOST', 'SETUP_FAILED', 'THREAD_ERROR', 'BANNED')")
            total_failed = cursor.fetchone()['total'] or 0
            cursor.execute("SELECT COUNT(*) as count FROM logs WHERE start_time > datetime('now', '-24 hours')")
            last_24h = cursor.fetchone()['count']
            cursor.execute('SELECT SUM(loop_success) as total FROM logs')
            tls = cursor.fetchone()['total'] or 0
            cursor.execute('SELECT SUM(loop_failed) as total FROM logs')
            tlf = cursor.fetchone()['total'] or 0
            # v3.1: Kayitli gmail hesap sayilari (Kazanç Özeti kartlari icin)
            cursor.execute('SELECT COUNT(*) FROM devices')
            total_accounts = cursor.fetchone()[0]
            cursor.execute('SELECT COUNT(*) FROM devices WHERE in_use = 1')
            in_use_accounts = cursor.fetchone()[0]
            available_accounts = total_accounts - in_use_accounts
            return {'total_logs': total_logs, 'total_success': total_success,
                    'total_failed': total_failed, 'last_24h': last_24h,
                    'total_loop_success': tls, 'total_loop_failed': tlf,
                    'total_accounts': total_accounts, 'in_use_accounts': in_use_accounts,
                    'available_accounts': available_accounts}

    def get_managed_devices(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            cursor.execute('''SELECT id, gmail, authorization, created_at, in_use, locked_by,
                proxy_ip, proxy_port, user_agent, proxy_username, proxy_password,
                assigned_device_index FROM devices ORDER BY id''')
            return [dict(row) for row in cursor.fetchall()]

    def add_managed_device(self, gmail, authorization, proxy_ip=None, proxy_port=None,
                            user_agent=None, proxy_username=None, proxy_password=None,
                            assigned_device_index=None):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''INSERT INTO devices (gmail, authorization, proxy_ip,
                proxy_port, user_agent, proxy_username, proxy_password, assigned_device_index)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (gmail, normalize_bearer(authorization), proxy_ip, proxy_port, user_agent,
                 proxy_username, proxy_password, assigned_device_index))
            conn.commit(); return cursor.lastrowid

    def update_managed_device(self, device_id, gmail, authorization, proxy_ip=None,
                                proxy_port=None, user_agent=None, proxy_username=None,
                                proxy_password=None, assigned_device_index=None):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''UPDATE devices SET gmail=?, authorization=?, proxy_ip=?,
                proxy_port=?, user_agent=?, proxy_username=?, proxy_password=?,
                assigned_device_index=? WHERE id=?''',
                (gmail, normalize_bearer(authorization), proxy_ip, proxy_port, user_agent,
                 proxy_username, proxy_password, assigned_device_index, device_id))
            conn.commit(); return cursor.rowcount > 0

    def delete_managed_device(self, device_id):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('DELETE FROM devices WHERE id=?', (device_id,))
            conn.commit(); return cursor.rowcount > 0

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
            print("🔓 Tüm hesaplar sıfırlandı")

    def get_total_device_count(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM devices')
            return cursor.fetchone()[0]

    def count_assigned_devices(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''SELECT assigned_device_index, COUNT(*) as cnt,
                SUM(in_use) as in_use_cnt FROM devices
                GROUP BY assigned_device_index ORDER BY assigned_device_index''')
            return [dict(zip(['assigned_device_index', 'count', 'in_use'], row))
                    for row in cursor.fetchall()]

    def acquire_account_for_device(self, device_index, device_id, exclude_emails=None):
        exclude_emails = exclude_emails or []
        with sqlite3.connect(self.db_path, timeout=30, isolation_level='IMMEDIATE') as conn:
            cursor = conn.cursor()
            exclude_clause = ""; exclude_params = []
            if exclude_emails:
                placeholders = ','.join('?' * len(exclude_emails))
                exclude_clause = f" AND gmail NOT IN ({placeholders})"
                exclude_params = list(exclude_emails)
            cursor.execute(f'''SELECT id, gmail, authorization, proxy_ip, proxy_port,
                user_agent, proxy_username, proxy_password, assigned_device_index
                FROM devices WHERE assigned_device_index = ? AND in_use = 0 {exclude_clause}
                ORDER BY id LIMIT 1''', [device_index] + exclude_params)
            row = cursor.fetchone()
            if not row:
                cursor.execute(f'''SELECT id, gmail, authorization, proxy_ip, proxy_port,
                    user_agent, proxy_username, proxy_password, assigned_device_index
                    FROM devices WHERE assigned_device_index IS NULL AND in_use = 0 {exclude_clause}
                    ORDER BY id LIMIT 1''', exclude_params)
                row = cursor.fetchone()
            if not row: return None
            target_id, gmail, auth, proxy_ip, proxy_port, ua, p_user, p_pass, assigned_idx = row
            cursor.execute('''UPDATE devices SET in_use = 1, locked_by = ?,
                last_active = datetime('now') WHERE id = ? AND in_use = 0''', (device_id, target_id))
            if cursor.rowcount == 0: return None
            conn.commit()
            return (gmail, normalize_bearer(auth), proxy_ip, proxy_port, ua, p_user, p_pass, assigned_idx)

    def update_device_token(self, gmail, new_token):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE devices SET authorization = ? WHERE gmail = ?',
                           (normalize_bearer(new_token), gmail))
            conn.commit()

    def release_device(self, gmail):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('UPDATE devices SET in_use=0, locked_by=NULL WHERE gmail=?', (gmail,))
            conn.commit()

    def get_backup_data(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row; cursor = conn.cursor()
            cursor.execute('''SELECT id, gmail, authorization, last_active, total_success,
                total_failed, created_at, in_use, locked_by, proxy_ip, proxy_port,
                user_agent, proxy_username, proxy_password, assigned_device_index
                FROM devices ORDER BY id''')
            kullanicilar = [dict(row) for row in cursor.fetchall()]
            cursor.execute('''SELECT id, gmail, authorization, start_time, end_time, duration,
                sol_value, last_balance, sol_amount, loop_success, loop_failed, status,
                error_message, device_id, created_at FROM logs
                WHERE start_time IS NOT NULL AND start_time != '' ORDER BY start_time ASC''')
            logs = [dict(row) for row in cursor.fetchall()]
            raporlar = {}
            for log in logs:
                st = log.get('start_time')
                if not st: continue
                try: dt = datetime.strptime(st[:19], "%Y-%m-%d %H:%M:%S")
                except:
                    try: dt = datetime.strptime(st[:10], "%Y-%m-%d")
                    except: continue
                raporlar.setdefault(str(dt.year), {}).setdefault(f"{dt.month:02d}", {}).setdefault(f"{dt.day:02d}", []).append(log)
            cursor.execute('''SELECT id, date, total_balance, total_sol, total_success,
                total_failed, device_count, created_at FROM daily_stats ORDER BY date ASC''')
            gunluk = [dict(row) for row in cursor.fetchall()]
            return {"export_info": {"version": "v66",
                "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "tables": ["kullanicilar", "raporlar", "gunluk_istatistikler"],
                "total_kullanicilar": len(kullanicilar), "total_raporlar": len(logs)},
                "kullanicilar": kullanicilar, "raporlar": raporlar,
                "gunluk_istatistikler": gunluk}

    def preview_backup(self, backup_data):
        if not isinstance(backup_data, dict): return []
        sections = []
        if "kullanicilar" in backup_data and isinstance(backup_data["kullanicilar"], list):
            sections.append({"key": "kullanicilar", "label": "Kullanıcılar (Hesaplar)",
                             "count": len(backup_data["kullanicilar"])})
        if "raporlar" in backup_data and isinstance(backup_data["raporlar"], dict):
            total = 0; yil_set = set()
            for yil, aylar in backup_data["raporlar"].items():
                if isinstance(aylar, dict):
                    for ay, gunler in aylar.items():
                        if isinstance(gunler, dict):
                            for gun, loglar in gunler.items():
                                if isinstance(loglar, list):
                                    total += len(loglar); yil_set.add(yil)
            sections.append({"key": "raporlar", "label": "Raporlar (Loglar)",
                             "count": total, "detail": f"{len(yil_set)} yıl" if yil_set else ""})
        if "gunluk_istatistikler" in backup_data and isinstance(backup_data["gunluk_istatistikler"], list):
            sections.append({"key": "gunluk_istatistikler", "label": "Günlük İstatistikler",
                             "count": len(backup_data["gunluk_istatistikler"])})
        return sections

    def import_backup(self, backup_data, sections):
        result = {"imported": {}}
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            if "kullanicilar" in sections:
                imported = 0
                for user in backup_data.get("kullanicilar", []):
                    try:
                        norm_auth = normalize_bearer(user.get('authorization'))
                        cursor.execute("SELECT id FROM devices WHERE gmail = ?", (user.get('gmail'),))
                        if cursor.fetchone():
                            cursor.execute('''UPDATE devices SET authorization=?, last_active=?,
                                total_success=?, total_failed=?, in_use=?, locked_by=?,
                                proxy_ip=?, proxy_port=?, user_agent=?, proxy_username=?,
                                proxy_password=?, assigned_device_index=? WHERE gmail=?''',
                                (norm_auth, user.get('last_active'),
                                 user.get('total_success', 0), user.get('total_failed', 0),
                                 user.get('in_use', 0), user.get('locked_by'),
                                 user.get('proxy_ip'), user.get('proxy_port'),
                                 user.get('user_agent'), user.get('proxy_username'),
                                 user.get('proxy_password'), user.get('assigned_device_index'),
                                 user.get('gmail')))
                        else:
                            cursor.execute('''INSERT INTO devices (id, gmail, authorization,
                                last_active, total_success, total_failed, created_at, in_use,
                                locked_by, proxy_ip, proxy_port, user_agent, proxy_username,
                                proxy_password, assigned_device_index)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                (user.get('id'), user.get('gmail'), norm_auth,
                                 user.get('last_active'), user.get('total_success', 0),
                                 user.get('total_failed', 0), user.get('created_at'),
                                 user.get('in_use', 0), user.get('locked_by'),
                                 user.get('proxy_ip'), user.get('proxy_port'),
                                 user.get('user_agent'), user.get('proxy_username'),
                                 user.get('proxy_password'), user.get('assigned_device_index')))
                        imported += 1
                    except Exception as e: print(f"⚠️ Kullanıcı import: {e}")
                result["imported"]["kullanicilar"] = imported
            if "raporlar" in sections:
                imported = 0
                for yil, aylar in backup_data.get("raporlar", {}).items():
                    if not isinstance(aylar, dict): continue
                    for ay, gunler in aylar.items():
                        if not isinstance(gunler, dict): continue
                        for gun, loglar in gunler.items():
                            if not isinstance(loglar, list): continue
                            for log in loglar:
                                try:
                                    cursor.execute('''INSERT OR REPLACE INTO logs
                                        (id, gmail, authorization, start_time, end_time, duration,
                                         sol_value, last_balance, sol_amount, loop_success,
                                         loop_failed, status, error_message, device_id, created_at)
                                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                        (log.get('id'), log.get('gmail'), log.get('authorization'),
                                         log.get('start_time'), log.get('end_time'),
                                         log.get('duration'), log.get('sol_value'),
                                         log.get('last_balance'), log.get('sol_amount'),
                                         log.get('loop_success', 0), log.get('loop_failed', 0),
                                         log.get('status'), log.get('error_message'),
                                         log.get('device_id'), log.get('created_at')))
                                    imported += 1
                                except: pass
                result["imported"]["raporlar"] = imported
            if "gunluk_istatistikler" in sections:
                imported = 0
                for stat in backup_data.get("gunluk_istatistikler", []):
                    try:
                        cursor.execute('''INSERT OR REPLACE INTO daily_stats (id, date,
                            total_balance, total_sol, total_success, total_failed,
                            device_count, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                            (stat.get('id'), stat.get('date'), stat.get('total_balance'),
                             stat.get('total_sol'), stat.get('total_success'),
                             stat.get('total_failed'), stat.get('device_count'),
                             stat.get('created_at')))
                        imported += 1
                    except: pass
                result["imported"]["gunluk_istatistikler"] = imported
            conn.commit()
        return result


# ============================================================================
# WITHDRAW CLIENT
# ============================================================================

class SpinCoinWithdrawClient:
    BASE_URL = "https://spincoin.appmobile.top"
    GRAPHQL_URL = f"{BASE_URL}/graphql"
    SIGNUP_URL = f"{BASE_URL}/api/v1/users/signupFaucetPay"
    WEBVIEW_UA = ("Mozilla/5.0 (Linux; Android 15; SM-A055F Build/AP3A.240905.015.A2; wv) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
                  "Chrome/153.0.8010.39 Mobile Safari/537.36")
    OKHTTP_UA = "okhttp/4.12.0"
    TYPE_WALLET = "FP"
    TOKEN_RECAPTCHA = "token_recaptcha"
    TARGET_SIGLA = "SOL"

    def __init__(self, verbose=True, proxy_ip=None, proxy_port=None,
                 proxy_username=None, proxy_password=None, user_agent=None, tag=""):
        self.token = None; self.user_email = None; self.user_id = None
        self.coin_id = None; self.address = None
        self.verbose = verbose; self.tag = tag
        self.session = requests.Session()
        ua = user_agent or self.WEBVIEW_UA
        self.user_agent = ua
        self.proxy_ip = proxy_ip; self.proxy_port = proxy_port
        self.proxy_username = proxy_username; self.proxy_password = proxy_password
        self.session.headers.update({
            "accept": "*/*", "content-type": "application/json", "user-agent": ua,
            "origin": self.BASE_URL, "referer": f"{self.BASE_URL}/dashboard",
            "x-requested-with": "com.spincoin.appmobile.top",
            "accept-language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"})
        if proxy_ip and proxy_port:
            if proxy_username and proxy_password:
                p = f"socks5://{proxy_username}:{proxy_password}@{proxy_ip}:{proxy_port}"
            else:
                p = f"socks5://{proxy_ip}:{proxy_port}"
            self.session.proxies = {"http": p, "https": p}

    def _log(self, *a):
        if self.verbose: print(f"[Withdraw{(' '+self.tag) if self.tag else ''}]", *a)

    def _gql(self, op, query, variables=None):
        r = self.session.post(self.GRAPHQL_URL,
            json={"operationName": op, "variables": variables or {}, "query": query}, timeout=30)
        if r.status_code == 429: raise RuntimeError("HTTP 429")
        r.raise_for_status()
        data = r.json()
        if "errors" in data: raise RuntimeError(f"GraphQL: {data['errors']}")
        return data

    def login(self, email, db_manager=None):
        self.user_email = email
        self._log(f"🔑 Lazy login: {email}")
        r = self.session.post(self.SIGNUP_URL, json={"email": email, "up": True},
            headers={"user-agent": self.OKHTTP_UA}, timeout=30)
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "success":
            raise RuntimeError(f"signupFaucetPay fail: {data}")
        self.user_id = data["data"]["user"]["_id"]
        query = """mutation register($input: UserInput) {
          register(input: $input) { token status refresh_token __typename } }"""
        variables = {"input": {"username": "username", "email": self.user_id,
            "password": "123", "ref": "", "token_recaptcha": self.TOKEN_RECAPTCHA,
            "last_url": "no-refe"}}
        data = self._gql("register", query, variables)
        self.token = data["data"]["register"]["token"]
        self.session.headers["authorization"] = normalize_bearer(self.token)
        if db_manager:
            db_manager.update_device_token(email, self.token)
            self._log("   💾 Token DB'ye Bearer'lı kaydedildi")
        return self.token

    def use_existing_token(self, email, token):
        self.user_email = email
        self.token = token
        self.session.headers["authorization"] = normalize_bearer(token)
        return self

    def discover_sol_id(self):
        query = "query getTypeCoinAll { getTypeCoinAll { id name sigla value id_coin __typename } }"
        data = self._gql("getTypeCoinAll", query)
        for c in data["data"]["getTypeCoinAll"]:
            if c["sigla"].upper() == self.TARGET_SIGLA:
                self.coin_id = c["id"]; return self.coin_id
        raise RuntimeError(f"{self.TARGET_SIGLA} bulunamadı")

    def fetch_user(self):
        query = """query getUser { getUser { id username email admin status balance credits
            address_fp xp level next_level total_earn __typename } }"""
        data = self._gql("getUser", query)
        u = data["data"]["getUser"]
        self.address = (u.get("address_fp") or "").strip() or self.user_email
        return u

    def withdraw(self, value):
        if not self.token or not self.coin_id or not self.address:
            raise RuntimeError("Eksik token/coin/address")
        if value <= 0: raise RuntimeError(f"value={value}")
        self._log(f"💸 Withdraw {value} → {self.address}")
        query = """mutation withdraw($input: WithdrawInput) { withdraw(input: $input) {
            id status createAt date_send value address currency type_wallet hash __typename } }"""
        variables = {"input": {"address": self.address, "value": value,
            "token_recaptcha": self.TOKEN_RECAPTCHA, "id": self.coin_id,
            "type_wallet": self.TYPE_WALLET}}
        data = self._gql("withdraw", query, variables)
        return data["data"]["withdraw"]


# ============================================================================
# SPINCOIN CİHAZ SINIFI
# ============================================================================

class SpinCoinDevice:
    isolated_until = {}
    login_lock = threading.RLock()

    def __init__(self, device_id, work_dir, img_dir, db_manager=None, device_count=1):
        self.device_id = device_id
        self.gmail = None; self.authorization = None
        self.work_dir = work_dir
        self.screen_dir = f"{work_dir}/screen_{device_id.replace(':', '_')}"
        self.img_dir = img_dir
        self.vm_shared_path = "/storage/emulated/0/SharedFolder"
        self.package_name = None
        self.loop_success = 0; self.loop_failed = 0
        self.is_connected = True
        self.db_manager = db_manager
        self.sol_value = None; self.start_time = None
        self.log_data = {}; self.last_balance = None; self.target_balance = None
        self.current_device_index = 0; self.total_devices = 0
        self.spin_failed = False; self.isolation_duration = 16
        self.first_spin_balance = None
        self.proxy_ip = None; self.proxy_port = None
        self.proxy_username = None; self.proxy_password = None
        self.user_agent = None; self.current_proxy = None
        self.device_count = device_count
        self.withdraw_threshold = 40000
        self.withdrawn_emails = set()
        self.withdrawn_details = {}
        # v64: Tüm turlar boyunca kalıcı çekim kaydı (tur başı sıfırlamadan etkilenmez)
        self.all_withdrawn_emails = set()
        self.all_withdrawn_details = {}
        self.last_withdraw_result = None
        self.last_withdraw_error = None
        self.status_url = None
        self.screen_width = 1080; self.screen_height = 2400
        self.rek_izle_fail_count = 0
        # v64: Hedef balance modu — 1=otomatik (rastgele +1000..+1500), 2=kullanıcı delta
        self.target_balance_mode = 1
        self.user_target_delta = None
        
        self.check_device_connection()
        
        if U2_AVAILABLE:
            try:
                self.d = u2.connect(self.device_id)
                print(f"[{self.device_id}] ✅ UIAutomator2 bağlandı.")
            except Exception as e:
                print(f"[{self.device_id}] ❌ UIAutomator2 bağlantı hatası: {e}")
                self.d = None
        else:
            self.d = None

        self.elements_path = os.path.join(self.work_dir, "elements.json")
        self.locators = self.load_elements()
        if not self.locators:
            print(f"[{self.device_id}] ⚠️ elements.json bulunamadı! Varsayılanlar yükleniyor.")
            self.locators = self.get_default_elements()

        if self.check_device_connection(): self.detect_screen_resolution()

    def get_default_elements(self):
        return {
            "getting_started_btn": {"type": "text", "value": "Getting Started"},
            "email_input": {"type": "text", "value": "Enter your email FaucetPay"},
            "login_btn": {"type": "text", "value": "Login"},
            "rek_izle_btn": {"type": "text", "value": "See an ad and win + 10 spins"},
            "logout_btn": {"type": "xpath", "value": "//*[@package='com.spincoin.appmobile.top' and @clickable='true' and @bounds='[855,1924][1053,2060]']"},
            "devam_btn": {"type": "text", "value": "Devam"},
            "close_btn": {"type": "text", "value": "Close"},
            "odul_verildi": {"type": "text", "value": "Ödül verildi"}
        }

    def load_elements(self):
        if os.path.exists(self.elements_path):
            try:
                with open(self.elements_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                print(f"[{self.device_id}] ❌ elements.json okuma hatası: {e}")
        return {}

    def auto_save_xml(self, prefix="error_state"):
        if not self.d: return
        try:
            xml_dir = os.path.join(self.work_dir, "xml_logs")
            os.makedirs(xml_dir, exist_ok=True)
            filename = f"{prefix}_{int(time.time())}.xml"
            filepath = os.path.join(xml_dir, filename)
            xml_content = self.d.dump_hierarchy()
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(xml_content)
            print(f"[{self.device_id}] 💾 Ekran XML'i kaydedildi: {filename}")
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ XML kaydetme hatası: {e}")

    def click_dynamic_element(self, element_key, timeout=10):
        if not self.d:
            print(f"[{self.device_id}] ❌ UIAutomator2 bağlantısı yok.")
            return False
        if element_key not in self.locators:
            print(f"[{self.device_id}] ⚠️ '{element_key}' JSON'da tanımlı değil!")
            return False

        locator = self.locators[element_key]
        loc_type = locator.get("type")
        val = locator.get("value")
        
        print(f"[{self.device_id}] 🔍 '{element_key}' aranıyor... ({loc_type}: {val})")
        
        try:
            element = None
            if loc_type == "text":
                if self.d(text=val).wait(timeout=timeout): element = self.d(text=val)
            elif loc_type == "resource_id":
                if self.d(resourceId=val).wait(timeout=timeout): element = self.d(resourceId=val)
            elif loc_type == "content_desc":
                if self.d(descriptionContains=val).wait(timeout=timeout): element = self.d(descriptionContains=val)
            elif loc_type == "xpath":
                if self.d.xpath(val).wait(timeout=timeout): element = self.d.xpath(val)
            
            if element:
                info = element.info
                bounds = info.get('bounds', {})
                clickable = info.get('clickable', False)

                # "Devam" metni tıklanabilir değil; sağındaki gerçek butona tıkla
                if element_key == "devam_btn" or (val and val.lower() in ("devam", "close") and not clickable):
                    # 1) Yakındaki tıklanabilir Button / View ara
                    clicked = self._click_nearby_ad_button(bounds)
                    if clicked:
                        self.random_sleep(1, 2)
                        return True
                    # 2) Metnin sağına offset ile tıkla (reklam X/Devam butonu genelde sağda)
                    if bounds:
                        left = bounds.get('left', 0)
                        right = bounds.get('right', 0)
                        top = bounds.get('top', 0)
                        bottom = bounds.get('bottom', 0)
                        # Sağa kaydır: metnin sağ kenarının biraz ötesi (tipik Close/Devam butonu)
                        cx = min(right + 40, (self.screen_width or 1080) - 20)
                        cy = top + (bottom - top) // 2
                        print(f"[{self.device_id}] 👆 '{element_key}' offset tıklama (X:{cx}, Y:{cy}) [metin tıklanabilir değil]")
                        self.d.click(cx, cy)
                        self.random_sleep(1, 2)
                        return True

                if bounds:
                    cx = bounds.get('left', 0) + (bounds.get('right', 0) - bounds.get('left', 0)) // 2
                    cy = bounds.get('top', 0) + (bounds.get('bottom', 0) - bounds.get('top', 0)) // 2
                    print(f"[{self.device_id}] 👆 '{element_key}' tıklanıyor (X:{cx}, Y:{cy})")
                    self.d.click(cx, cy)
                else:
                    print(f"[{self.device_id}] 👆 '{element_key}' tıklanıyor (Normal)")
                    element.click()
                
                self.random_sleep(1, 2)
                return True
                
            print(f"[{self.device_id}] ❌ '{element_key}' ekranda bulunamadı.")
            return False
        except Exception as e:
            print(f"[{self.device_id}] ❌ UIAutomator2 tıklama hatası ({element_key}): {e}")
            return False

    def _click_nearby_ad_button(self, text_bounds=None):
        """Reklam ekranındaki sağ üst tıklanabilir Close/Devam butonunu bulup tıklar."""
        if not self.d:
            return False
        try:
            # Öncelik: text="Close" olan Button
            if self.d(text="Close", clickable=True).exists:
                el = self.d(text="Close", clickable=True)
                b = el.info.get('bounds', {})
                if b:
                    cx = b.get('left', 0) + (b.get('right', 0) - b.get('left', 0)) // 2
                    cy = b.get('top', 0) + (b.get('bottom', 0) - b.get('top', 0)) // 2
                    print(f"[{self.device_id}] 👆 Yakın 'Close' Button tıklanıyor (X:{cx}, Y:{cy})")
                    self.d.click(cx, cy)
                    return True

            # Sağ üst bölgedeki tıklanabilir Button (genelde [980+, 20-120])
            w = self.screen_width or 1080
            h = self.screen_height or 2268
            # Sağ üst %15 x %8 alanındaki clickable elementler
            candidates = self.d(clickable=True)
            best = None
            best_score = -1
            if candidates.exists:
                count = min(candidates.count, 30)
                for i in range(count):
                    try:
                        info = candidates[i].info
                        b = info.get('bounds', {})
                        if not b:
                            continue
                        left, top, right, bottom = b.get('left', 0), b.get('top', 0), b.get('right', 0), b.get('bottom', 0)
                        cx = (left + right) // 2
                        cy = (top + bottom) // 2
                        # Sağ üst köşe tercihi
                        if cx < w * 0.75 or cy > h * 0.12:
                            continue
                        # Küçük butonlar (X / Close) tercih
                        area = (right - left) * (bottom - top)
                        if area > 80000:  # çok büyük alanlar (tüm ekran) atla
                            continue
                        score = cx + (h - cy)  # sağa ve üste yakın olanlar yüksek skor
                        if score > best_score:
                            best_score = score
                            best = (cx, cy)
                    except Exception:
                        continue
            if best:
                print(f"[{self.device_id}] 👆 Sağ üst tıklanabilir alan (X:{best[0]}, Y:{best[1]})")
                self.d.click(best[0], best[1])
                return True

            # Son çare: sabit sağ üst koordinat (1080 genişlikte ~1015, 66)
            cx = int(w * 0.94)
            cy = int(h * 0.029) if h > 1000 else 66
            print(f"[{self.device_id}] 👆 Sabit sağ üst koordinat (X:{cx}, Y:{cy})")
            self.d.click(cx, cy)
            return True
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ Yakın buton arama hatası: {e}")
            return False

    def detect_screen_resolution(self):
        try:
            res = subprocess.run(["adb", "-s", self.device_id, "shell", "wm", "size"],
                                 capture_output=True, text=True, timeout=20)
            if "Physical size" in res.stdout:
                match = re.search(r'(\d+)x(\d+)', res.stdout)
                if match:
                    self.screen_width = int(match.group(1))
                    self.screen_height = int(match.group(2))
                    print(f"[{self.device_id}] 📺 {self.screen_width}x{self.screen_height}")
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ Ekran: {e}"); return
        high_res_dir = f"{self.work_dir}/1080x2400"
        pixel1_dir = f"{self.work_dir}/Pixel_1"
        if self.screen_width >= 1080 and os.path.exists(high_res_dir):
            self.img_dir = high_res_dir
        elif os.path.exists(pixel1_dir):
            self.img_dir = pixel1_dir
        print(f"[{self.device_id}] 📂 Şablon: {os.path.basename(self.img_dir)}")

    def collect_withdraw_threshold(self):
        display_name = self.gmail if self.gmail else f"Cihaz {self.device_id}"
        print(f"\n{'='*60}")
        print(f"[{self.device_id}] 💰 ÇEKİM EŞİĞİ ({display_name})")
        print(f"{'='*60}")
        print("  Çekim öncesi 3-5 dk rastgele bekleme")
        print("  MEVCUT token (signup/register YOK)")
        print("  0 = withdraw devre dışı")
        while True:
            try:
                raw = input(f"  Min çekim puanı (Enter=40000, 0=devre dışı): ").strip()
                if raw == '':
                    self.withdraw_threshold = 40000
                    print(f"  ✅ 40000"); break
                val = int(raw)
                if val >= 0:
                    self.withdraw_threshold = val
                    print(f"  ✅ {val if val > 0 else 'DEVRE DIŞI'}"); break
                print("  ❌ 0 veya pozitif!")
            except ValueError: print("  ❌ Sayı!")

    def collect_target_balance_mode(self):
        """v64: Her döngüde oluşan hedef balance miktarı nasıl belirlensin?
           1 = Otomatik (first_balance + 1000..1500 rastgele)
           2 = Kullanıcı belirler (sabit delta)"""
        display_name = self.gmail if self.gmail else f"Cihaz {self.device_id}"
        print(f"\n{'='*60}")
        print(f"[{self.device_id}] 🎯 HEDEF BALANCE MODU ({display_name})")
        print(f"{'='*60}")
        print("  Her döngü (spin turu) başında hesaplanan hedef balance nasıl belirlensin?")
        print("  1 = Otomatik  → first_balance + 1000..1500 arası rastgele delta (v63 davranışı)")
        print("  2 = Kullanıcı belirler → first_balance + sabit delta (tüm cihazlar için aynı)")
        while True:
            raw = input(f"  Seçim (1=Otomatik, 2=Kullanıcı, Enter=1): ").strip()
            if raw == '':
                self.target_balance_mode = 1
                print(f"  ✅ Otomatik mod (rastgele +1000..+1500)"); return
            if raw in ('1', '2'):
                self.target_balance_mode = int(raw)
                if self.target_balance_mode == 1:
                    print(f"  ✅ Otomatik mod (rastgele +1000..+1500)"); return
                # Mod 2: kullanıcı delta ister
                while True:
                    try:
                        d_raw = input(f"  Hedef delta kaç puan eklesin? (örn. 1500, min=1): ").strip()
                        delta = int(d_raw)
                        if delta >= 1:
                            self.user_target_delta = delta
                            print(f"  ✅ Kullanıcı modu → first_balance + {delta}"); return
                        print("  ❌ 1 veya daha büyük!")
                    except ValueError:
                        print("  ❌ Sayı!")
                return
            print("  ❌ 1 veya 2!")

    @classmethod
    def get_isolated_emails(cls):
        now = datetime.now()
        expired = [g for g, t in cls.isolated_until.items() if t <= now]
        for g in expired: del cls.isolated_until[g]
        return list(cls.isolated_until.keys())

    def random_sleep(self, min_sec=2, max_sec=5):
        t = random.uniform(min_sec, max_sec); time.sleep(t); return t

    def random_sleep_long(self, min_sec=20, max_sec=45):
        t = random.uniform(min_sec, max_sec); time.sleep(t); return t

    def get_current_time(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def calculate_time_diff(self, start_str, end_str):
        try:
            start = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S")
            end = datetime.strptime(end_str, "%Y-%m-%d %H:%M:%S")
            return str(end - start)
        except: return "Hesaplanamadı"

    def _compute_dynamic_target(self, first_balance):
        first_balance = int(first_balance)
        # v64: Mod 2 → kullanıcı tarafından belirlenen sabit delta
        if self.target_balance_mode == 2 and self.user_target_delta is not None:
            delta = int(self.user_target_delta)
            target = first_balance + delta
            print(f"[{self.device_id}] 🎯 Hedef (KULLANICI): {first_balance} + {delta} = {target}")
            return target
        # v64: Mod 1 → otomatik rastgele delta (v63 davranışı)
        delta = random.randint(1000, 1500)
        target = first_balance + delta
        print(f"[{self.device_id}] 🎯 Hedef (OTOMATİK): {first_balance} + {delta} = {target}")
        return target

    def classify_activity(self, activity_string):
        if not activity_string: return 'unknown'
        s = activity_string.lower()
        ad_indicators = ["adactivity", "com.google.android.gms.ads", "com.android.vending",
            "transparentmainactivity", "hsdpalias", "googleads", "admob",
            "unityads", "applovin", "ironsource"]
        for ind in ad_indicators:
            if ind in s: return 'ad'
        if self.package_name:
            app_prefix = self.package_name.lower() + "/"
            if s.startswith(app_prefix): return 'app'
            if self.package_name.lower() in s: return 'app'
        return 'unknown'

    def isolate_account(self, gmail):
        if gmail not in SpinCoinDevice.isolated_until:
            release_time = datetime.now() + timedelta(minutes=self.isolation_duration)
            SpinCoinDevice.isolated_until[gmail] = release_time
            print(f"[{self.device_id}] 🚫 {gmail} İZOLE → {release_time.strftime('%H:%M:%S')}")
            self._close_app_gracefully(); return True
        return False

    def is_account_isolated(self, gmail):
        if gmail not in SpinCoinDevice.isolated_until: return False
        release_time = SpinCoinDevice.isolated_until[gmail]
        if datetime.now() >= release_time:
            del SpinCoinDevice.isolated_until[gmail]; return False
        remaining = int((release_time - datetime.now()).total_seconds() // 60)
        print(f"[{self.device_id}] ⏳ {gmail} izole, {remaining} dk.")
        return True

    def _close_app_gracefully(self):
        if not self.package_name: return
        try:
            for attempt in range(3):
                self.random_sleep(1, 3)
                screen = self.take_screenshot(f"logout_isolate_{attempt}.png")
                if screen:
                    found, _ = self.find_and_click_with_threshold(screen, "logout.png", threshold=0.7)
                    if found:
                        for _ in range(3):
                            self.random_sleep(1, 3)
                            subprocess.run(["adb", "-s", self.device_id, "shell", "input",
                                "keyevent", "KEYCODE_BACK"], capture_output=True, timeout=20)
                        break
            self.force_stop_app(self.package_name)
        except Exception as e: print(f"[{self.device_id}] ⚠️ Kapatma: {e}")

    def get_total_devices(self):
        if self.db_manager:
            self.total_devices = self.db_manager.get_total_device_count()
            return self.total_devices
        return 0

    def acquire_assigned_account(self, exclude_emails=None):
        if not self.db_manager:
            print(f"[{self.device_id}] ❌ DB yok!"); return False
        isolated = set(SpinCoinDevice.get_isolated_emails())
        combined_exclude = set(exclude_emails or []) | isolated
        result = self.db_manager.acquire_account_for_device(
            self.current_device_index, self.device_id, list(combined_exclude))
        if result:
            (self.gmail, self.authorization, self.proxy_ip, self.proxy_port,
             self.user_agent, self.proxy_username, self.proxy_password,
             assigned_idx) = result
            self.authorization = normalize_bearer(self.authorization)
            self.spin_failed = False
            self.rek_izle_fail_count = 0
            if self.is_account_isolated(self.gmail):
                self.release_account(); return False
            self.current_proxy = f"{self.proxy_ip}:{self.proxy_port}" if self.proxy_ip and self.proxy_port else None
            print(f"[{self.device_id}] ✅ Hesap: {self.gmail}")

            if self.status_url:
                try:
                    requests.post(self.status_url, json={"status": "hesap çalışıyor", "last_user_email": self.gmail},
                                  verify=False, timeout=5)
                except Exception:
                    pass
            return True
        print(f"[{self.device_id}] ❌ idx {self.current_device_index} hesap yok!")
        return False

    def release_account(self):
        if self.gmail and self.db_manager:
            self.db_manager.release_device(self.gmail)
            print(f"[{self.device_id}] 🔓 Bırakıldı: {self.gmail}")
            self.gmail = None; self.authorization = None
            self.proxy_ip = None; self.proxy_port = None
            self.proxy_username = None; self.proxy_password = None
            self.user_agent = None
            self.rek_izle_fail_count = 0

    def check_device_connection(self):
        try:
            result = subprocess.run(["adb", "-s", self.device_id, "shell", "echo", "test"],
                capture_output=True, text=True, timeout=20)
            if result.returncode == 0 and "test" in result.stdout:
                self.is_connected = True; return True
            self.is_connected = False; return False
        except: self.is_connected = False; return False

    def handle_connection_error(self):
        print(f"\n[{self.device_id}] ❌ BAĞLANTI HATASI!")
        if not self.log_data:
            self.log_data = {"gmail": self.gmail, "authorization": self.authorization,
                "start_time": self.start_time if self.start_time else self.get_current_time(),
                "sol_value": f"{self.sol_value:.8f}" if self.sol_value else None,
                "status": "CONNECTION_LOST", "device_id": self.device_id}
        else:
            self.log_data["status"] = "CONNECTION_LOST"
            self.log_data["error_message"] = f"Bağlantı kesildi"
        self.save_log_to_file(is_error=True)
        self.release_account()
        raise ConnectionError(f"[{self.device_id}] ADB koptu!")

    def ensure_connection(self):
        for attempt in range(3):
            if self.check_device_connection(): return True
            self.random_sleep(1, 3)
        self.handle_connection_error()
        return False

    def set_proxy(self):
        if not self.proxy_ip or not self.proxy_port:
            return True
        print(f"[{self.device_id}] 🌐 Proxy: {self.proxy_ip}:{self.proxy_port}")
        self.current_proxy = f"{self.proxy_ip}:{self.proxy_port}"
        return True

    def save_log_to_file(self, is_error=False):
        log_dir = f"{self.work_dir}/logs"
        os.makedirs(log_dir, exist_ok=True)
        log_file = f"{log_dir}/log_{datetime.now().strftime('%Y-%m-%d')}.json"
        self.log_data["end_time"] = self.get_current_time()
        self.log_data["duration"] = self.calculate_time_diff(
            self.log_data.get("start_time", ""), self.log_data.get("end_time", ""))
        self.log_data["authorization"] = self.authorization
        if self.sol_value and self.sol_value > 0:
            self.log_data["sol_value"] = f"{self.sol_value:.8f}"
        if isinstance(self.last_balance, (int, float)):
            self.log_data["last_balance"] = int(self.last_balance)
            if self.sol_value and self.sol_value > 0:
                try: self.log_data["sol_amount"] = f"{(self.last_balance/1000)*self.sol_value:.8f}"
                except: pass
        if is_error:
            self.log_data["status"] = "ERROR"
            self.log_data["error_time"] = self.get_current_time()
        existing_logs = []
        if os.path.exists(log_file):
            try:
                with open(log_file, 'r', encoding='utf-8') as f: existing_logs = json.load(f)
            except: existing_logs = []
        existing_logs.append(self.log_data)
        with open(log_file, 'w', encoding='utf-8') as f:
            json.dump(existing_logs, f, indent=2, ensure_ascii=False)
        if self.db_manager:
            try:
                db_log = self.log_data.copy()
                for key in ['sol_value', 'sol_amount', 'last_balance']:
                    if isinstance(db_log.get(key), str):
                        try: db_log[key] = float(db_log[key])
                        except: db_log[key] = None
                db_log['device_id'] = self.device_id
                self.db_manager.save_log(db_log)
            except Exception as e: print(f"[{self.device_id}] ⚠️ DB: {e}")

    def take_screenshot(self, filename="current_screen.png"):
        if not self.ensure_connection(): return None
        os.makedirs(self.screen_dir, exist_ok=True)
        paths = ["/storage/emulated/0", "/sdcard", "/mnt/sdcard"]
        vm_path = None
        for path in paths:
            check = subprocess.run(["adb", "-s", self.device_id, "shell", "test", "-d", path],
                                   capture_output=True, timeout=10)
            if check.returncode == 0:
                vm_path = f"{path}/SharedFolder"
                subprocess.run(["adb", "-s", self.device_id, "shell", "mkdir", "-p", vm_path],
                               capture_output=True, timeout=10)
                break
        if not vm_path: vm_path = self.vm_shared_path
        vm_file = f"{vm_path}/{filename}"
        local_file = f"{self.screen_dir}/{filename}"
        cap = subprocess.run(["adb", "-s", self.device_id, "shell", "screencap", "-p", vm_file],
                             capture_output=True, text=True, timeout=20)
        if cap.returncode != 0: return None
        pull = subprocess.run(["adb", "-s", self.device_id, "pull", vm_file, local_file],
                              capture_output=True, text=True, timeout=20)
        subprocess.run(["adb", "-s", self.device_id, "shell", "rm", "-f", vm_file],
                       capture_output=True, timeout=10)
        if pull.returncode == 0 and os.path.exists(local_file): return local_file
        return None

    def find_and_click_with_threshold(self, screen_path, template_name, threshold=0.75):
        if not self.ensure_connection(): return False, 0.0
        template_path = f"{self.img_dir}/{template_name}"
        if not os.path.exists(template_path): return False, 0.0
        src = cv2.imread(screen_path); tpl = cv2.imread(template_path)
        if src is None or tpl is None: return False, 0.0
        result = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        if max_val >= threshold:
            x, y = max_loc; tw, th = tpl.shape[1], tpl.shape[0]
            cx = x + (tw // 2); cy = y + (th // 2)
            tap = subprocess.run(["adb", "-s", self.device_id, "shell", "input", "tap",
                str(cx), str(cy)], capture_output=True, text=True, timeout=20)
            return (tap.returncode == 0), max_val
        return False, max_val

    def find_and_click(self, screen_path, template_name="get_started.png", threshold=0.75):
        success, _ = self.find_and_click_with_threshold(screen_path, template_name, threshold)
        return success

    def check_template_exists_on_screen(self, template_name="get_started.png", threshold=0.70):
        if not self.ensure_connection(): return False
        screen = self.take_screenshot(f"check_{template_name}.png")
        if not screen: return False
        template_path = f"{self.img_dir}/{template_name}"
        if not os.path.exists(template_path): return False
        src = cv2.imread(screen); tpl = cv2.imread(template_path)
        if src is None or tpl is None: return False
        result = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(result)
        return max_val >= threshold

    def wait_for_element(self, template_name, timeout=20, interval=2, threshold=0.65, click=False):
        start = time.time()
        while time.time() - start < timeout:
            screen = self.take_screenshot(f"wait_{template_name}.png")
            if not screen:
                self.random_sleep(0.5, 1.5); continue
            if self.check_template_exists_on_screen(template_name, threshold=threshold):
                if click: self.find_and_click(screen, template_name, threshold=threshold)
                return True
            self.random_sleep(0.5, 1.5)
        return False

    def get_current_activity(self):
        if not self.ensure_connection(): return None
        result = subprocess.run(["adb", "-s", self.device_id, "shell", "dumpsys",
            "activity", "activities"], capture_output=True, text=True, timeout=20)
        lines = result.stdout.split("\n")
        for line in lines:
            if "mResumedActivity" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match: return f"{match.group(1)}/{match.group(2)}"
        for line in lines:
            if "mFocusedWindow" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match: return f"{match.group(1)}/{match.group(2)}"
        result2 = subprocess.run(["adb", "-s", self.device_id, "shell", "dumpsys",
            "window", "windows"], capture_output=True, text=True, timeout=20)
        for line in result2.stdout.split("\n"):
            if "mCurrentFocus" in line:
                match = re.search(r'u0\s+([a-zA-Z0-9._]+)/([a-zA-Z0-9._]+)', line)
                if match: return f"{match.group(1)}/{match.group(2)}"
        return None

    def type_text_slow(self, text, delay=0.001):
        if not self.ensure_connection(): return
        print(f"[{self.device_id}] ⌨️ Yaz (ADB): {text}")
        time.sleep(1)
        for char in text:
            safe_char = '%s' if char == ' ' else char
            subprocess.run(["adb", "-s", self.device_id, "shell", "input", "text", safe_char],
                capture_output=True, timeout=20)
            time.sleep(delay + random.uniform(0.02, 0.12))

    def force_stop_app(self, package_name):
        if not self.ensure_connection(): return False
        subprocess.run(["adb", "-s", self.device_id, "shell", "am", "force-stop", package_name],
            capture_output=True, text=True, timeout=20)
        self.random_sleep(1, 2.5)
        subprocess.run(["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_APP_SWITCH"],
            capture_output=True, timeout=20)
        self.random_sleep(0.5, 1.5)
        subprocess.run(["adb", "-s", self.device_id, "shell", "input", "swipe",
            "500", "1000", "500", "100"], capture_output=True, timeout=20)
        self.random_sleep(0.5, 1.5)
        subprocess.run(["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_HOME"],
            capture_output=True, timeout=20)
        self.random_sleep(1, 2)
        return True

    def clear_app_data(self):
        if not self.package_name: return False
        if not self.ensure_connection(): return False
        subprocess.run(["adb", "-s", self.device_id, "shell", "pm", "clear", self.package_name],
            capture_output=True, text=True, timeout=20)
        return True

    def find_and_launch_app(self):
        if not self.ensure_connection(): return False
        result = subprocess.run(["adb", "-s", self.device_id, "shell", "pm", "list", "packages"],
            capture_output=True, text=True, timeout=20)
        packages = []
        for line in result.stdout.strip().split('\n'):
            if line.startswith('package:'):
                pkg = line.replace('package:', '').strip()
                if 'spincoin' in pkg.lower(): packages.append(pkg)
        if not packages:
            for line in result.stdout.strip().split('\n'):
                if line.startswith('package:'):
                    pkg = line.replace('package:', '').strip()
                    if 'spin' in pkg.lower() and 'coin' in pkg.lower(): packages.append(pkg)
        if not packages: return False
        selected = packages[0]; self.package_name = selected
        launch = subprocess.run(["adb", "-s", self.device_id, "shell", "monkey", "-p",
            selected, "-c", "android.intent.category.LAUNCHER", "1"],
            capture_output=True, text=True, timeout=20)
        if launch.returncode == 0:
            self.random_sleep(2, 4); return True
        launch2 = subprocess.run(["adb", "-s", self.device_id, "shell", "am", "start",
            "-n", f"{selected}/.MainActivity"], capture_output=True, text=True, timeout=20)
        if "Error" not in launch2.stderr:
            self.random_sleep(2, 4); return True
        return False

    def restart_app(self, package_name):
        if not self.ensure_connection(): return False
        self.force_stop_app(package_name)
        self.random_sleep(2, 4)
        result = subprocess.run(["adb", "-s", self.device_id, "shell", "monkey", "-p",
            package_name, "-c", "android.intent.category.LAUNCHER", "1"],
            capture_output=True, text=True, timeout=20)
        if result.returncode == 0:
            self.random_sleep(2, 4); return True
        result2 = subprocess.run(["adb", "-s", self.device_id, "shell", "am", "start",
            "-n", f"{package_name}/.MainActivity"], capture_output=True, text=True, timeout=20)
        if result2.returncode == 0:
            self.random_sleep(2, 4); return True
        return False

    def wait_for_rek_izle_login_success(self, timeout=10, interval=2):
        print(f"[{self.device_id}] ⏳ rek_izle ({timeout}s)...")
        start = time.time(); last_check = 0.0
        while time.time() - start < timeout:
            now = time.time(); elapsed = int(now - start)
            if now - last_check < interval: time.sleep(0.5); continue
            last_check = now
            if self.d and self.d(text="See an ad and win + 10 spins").exists:
                print(f"[{self.device_id}] ✅ [{elapsed}s] LOGIN OK")
                return True
        print(f"[{self.device_id}] ❌ {timeout}s FAIL")
        return False

    def perform_initial_setup_flow(self):
        if not self.ensure_connection():
            return False
        # v66: Login başlamadan önce ağ reset varsa bekle
        self._wait_if_network_reset_active(context="login-başlangıç")
        waited = False
        if not SpinCoinDevice.login_lock.acquire(blocking=False):
            waited = True
            print(f"\n[{self.device_id}] ⏳ Login sırası...")
            SpinCoinDevice.login_lock.acquire()
        try:
            max_attempts = 3
            for attempt in range(1, max_attempts + 1):
                # v66: Her login denemesi öncesi de kontrol
                self._wait_if_network_reset_active(context=f"login-deneme-{attempt}")
                print(f"\n[{self.device_id}] 🔄 LOGIN {attempt}/{max_attempts} - {self.gmail}")
                if attempt > 1 and self.package_name:
                    self.force_stop_app(self.package_name)
                    self.random_sleep(2, 4)
                    self.restart_app(self.package_name)
                    self.random_sleep(2, 4)
                if not self.find_and_launch_app():
                    self.random_sleep(2, 4); continue
                
                if self.d and self.d(text="See an ad and win + 10 spins").exists:
                    print(f"[{self.device_id}] ✅ Zaten login")
                    return True

                if not self.click_dynamic_element("getting_started_btn", timeout=15):
                    if self.d and self.d(text="See an ad and win + 10 spins").exists:
                        return True
                    self.random_sleep(2, 4); continue
                
                self.random_sleep(1, 2.5)
                
                if not self.click_dynamic_element("email_input", timeout=10):
                    self.random_sleep(2, 4); continue
                    
                print(f"[{self.device_id}] ⌨️ Klavyenin açılması bekleniyor...")
                self.random_sleep(2, 3) 
                
                self.type_text_slow(self.gmail, delay=0.001)
                self.random_sleep(2, 4)
                
                if self.screen_width < 1080:
                    subprocess.run(["adb", "-s", self.device_id, "shell", "input",
                        "keyevent", "KEYCODE_BACK"], capture_output=True, timeout=20)
                    self.random_sleep(1, 2)
                    
                if not self.click_dynamic_element("login_btn", timeout=15):
                    self.random_sleep(2, 4); continue
                    
                self.random_sleep(2, 4)
                
                if self.wait_for_rek_izle_login_success(timeout=15):
                    print(f"[{self.device_id}] ✅ LOGIN OK")
                    return True
                print(f"[{self.device_id}] ❌ Deneme {attempt} FAIL")
            return False
        finally:
            SpinCoinDevice.login_lock.release()
            print(f"[{self.device_id}] 🔓 Login kilidi bırakıldı")

    def wait_for_dashboard(self, timeout=30, interval=2):
        start = time.time()
        while time.time() - start < timeout:
            if self.d and self.d(text="See an ad and win + 10 spins").exists:
                return True
            if self.d and self.d(text="Getting Started").exists:
                return False
            self.random_sleep(0.5, 1.5)
        return False

    def _check_login_state_before_rek_izle(self):
        print(f"\n[{self.device_id}] 🔍 Login kontrol ({self.gmail})")
        if self.d and self.d(text="Getting Started").exists:
            print(f"[{self.device_id}] ⚠️ Oturum düşmüş! Login...")
            try: login_ok = self.perform_initial_setup_flow()
            except Exception as e:
                print(f"[{self.device_id}] ❌ Login hata: {e}")
                login_ok = False
            if not login_ok: return False
            self.wait_for_dashboard(timeout=30)
            return True
        return True

    def find_rek_izle_with_recovery(self, max_attempts=1, interval=5):
        # v63: TEK SEFER deneme. 3'lü loop kaldırıldı.
        # Bulunamazsa False döner → run_single_spin_attempt fail sayar + uygulamayı yeniden başlatır.
        # 5 kez üst üste fail olursa MacroDroid mekanizması (v57.6) devreye girer.
        if self.click_dynamic_element("rek_izle_btn", timeout=5):
            print(f"[{self.device_id}] ✅ 'Reklam İzle' tıklandı.")
            return True
        print(f"[{self.device_id}] ❌ 'Reklam İzle' butonu bulunamadı (tek deneme).")
        return False

    def watch_single_ad(self, wait_seconds=None):
        """
        Reklam izleme (v63):
        - En fazla 200 saniye boyunca çalışır
        - Her 15 saniyede bir sırayla: Devam → Close → BACK dener
        - Uygulamaya (app) erken dönülürse döngü hemen durur
        - 200s sonunda hâlâ reklamdaysa uygulama yeniden başlatılır
        """
        app_package = self.package_name
        total_timeout = 200 if wait_seconds is None else int(wait_seconds)
        interval = 15
        print(f"\n[{self.device_id}] 📺 REKLAM izleme başlıyor → max {total_timeout}s, her {interval}s: Devam → Close → BACK")

        # Reklamın yüklenmesi için kısa başlangıç beklemesi
        time.sleep(5)

        start_ts = time.time()
        cycle = 0

        while True:
            elapsed = time.time() - start_ts
            if elapsed >= total_timeout:
                print(f"[{self.device_id}] ⏰ {total_timeout}s doldu, reklam kapatma döngüsü sonlandı")
                break

            cycle += 1
            remaining = max(0, total_timeout - elapsed)
            print(f"[{self.device_id}] 🔄 Kontrol #{cycle} | geçen: {elapsed:.0f}s | kalan: {remaining:.0f}s")

            # Uygulamaya dönülmüş mü? (erken çıkış — ilk döngüden sonra daha güvenilir)
            if cycle > 1 or elapsed >= 12:
                try:
                    activity = self.get_current_activity()
                    if self.classify_activity(activity) == 'app':
                        print(f"[{self.device_id}] ✅ Uygulamaya dönüldü (erken çıkış, {elapsed:.0f}s)")
                        return True
                except Exception as e:
                    print(f"[{self.device_id}] ⚠️ Aktivite kontrolü: {e}")

            # 1) Devam
            try:
                if self.d and self.d(text="Devam").exists:
                    print(f"[{self.device_id}] 👁 'Devam' görüldü")
                    if self._click_nearby_ad_button():
                        print(f"[{self.device_id}] ✅ Sağ üst buton (Devam) tıklandı")
                    else:
                        if self.click_dynamic_element("devam_btn", timeout=2):
                            print(f"[{self.device_id}] ✅ 'Devam' tıklandı")
                    self.random_sleep(0.8, 1.5)
            except Exception as e:
                print(f"[{self.device_id}] ⚠️ Devam denemesi: {e}")

            # 2) Close / Ödül verildi
            try:
                if self.d and (self.d(text="Close").exists or self.d(text="Ödül verildi").exists):
                    print(f"[{self.device_id}] 👁 Close / Ödül verildi görüldü")
                    if self.click_dynamic_element("close_btn", timeout=2):
                        print(f"[{self.device_id}] ✅ 'Close' tıklandı")
                    else:
                        self._click_nearby_ad_button()
                    self.random_sleep(0.8, 1.5)
                else:
                    # Close metni yoksa yine de sağ üst dene (X butonu)
                    if self._click_nearby_ad_button():
                        print(f"[{self.device_id}] ✅ Sağ üst (Close/X) tıklandı")
                        self.random_sleep(0.6, 1.2)
            except Exception as e:
                print(f"[{self.device_id}] ⚠️ Close denemesi: {e}")

            # 3) BACK
            try:
                subprocess.run(
                    ["adb", "-s", self.device_id, "shell", "input", "keyevent", "KEYCODE_BACK"],
                    capture_output=True, timeout=10
                )
                print(f"[{self.device_id}] ⬅️ BACK basıldı")
            except Exception as e:
                print(f"[{self.device_id}] ⚠️ BACK hatası: {e}")

            # BACK sonrası uygulamada mıyız?
            self.random_sleep(1.0, 1.8)
            try:
                activity = self.get_current_activity()
                if self.classify_activity(activity) == 'app':
                    print(f"[{self.device_id}] ✅ Uygulamaya dönüldü (BACK sonrası, {time.time() - start_ts:.0f}s)")
                    return True
            except Exception:
                pass

            # Sonraki kontrole kadar bekle
            elapsed = time.time() - start_ts
            if elapsed >= total_timeout:
                break
            sleep_for = min(interval, max(1, total_timeout - elapsed))
            print(f"[{self.device_id}] ⏳ {sleep_for:.0f}s sonra tekrar kontrol...")
            time.sleep(sleep_for)

        # Süre bitti
        try:
            activity = self.get_current_activity()
            if self.classify_activity(activity) == 'app':
                print(f"[{self.device_id}] ✅ Uygulamada (süre sonu)")
                return True
        except Exception:
            pass

        print(f"[{self.device_id}] ⚠️ {total_timeout}s sonunda hâlâ reklam ekranı, uygulama yeniden başlatılıyor...")
        if app_package:
            self.force_stop_app(app_package)
            self.random_sleep(2, 4)
            self.restart_app(app_package)
        return False

    def check_and_click_logout(self):
        for attempt in range(3):
            self.random_sleep(3, 5)
            if self.click_dynamic_element("logout_btn", timeout=5):
                for _ in range(4):
                    self.random_sleep(1.5, 3)
                    subprocess.run(["adb", "-s", self.device_id, "shell", "input",
                        "keyevent", "KEYCODE_BACK"], capture_output=True, timeout=20)
                return True
            if attempt == 2:
                self.auto_save_xml("logout_bulunamadi")
        return False

    def _is_jwt_error(self, error_msg):
        if not error_msg: return False
        jwt_indicators = [
            "unauthorized", "invalid token", "jwt expired", "jwt malformed",
            "invalid signature", "authentication required", "token expired",
            "invalid jwt", "token invalid", "not authenticated", "user not found",
            "missing authorization", "bearer token", "invalid bearer"
        ]
        low = error_msg.lower()
        return any(ind in low for ind in jwt_indicators)

    def _refresh_token_if_needed(self, error_msg):
        if not self._is_jwt_error(error_msg):
            return False
        # v66: Token yenilemeden önce ağ reset varsa bekle
        self._wait_if_network_reset_active(context="token-refresh")
        print(f"\n[{self.device_id}] 🔑 JWT hatası: {error_msg}")
        print(f"[{self.device_id}] 🔄 Lazy refresh: {self.gmail}")
        try:
            client = SpinCoinWithdrawClient(verbose=False, tag=self.device_id)
            new_token = client.login(self.gmail, self.db_manager)
            self.authorization = normalize_bearer(new_token)
            print(f"[{self.device_id}] ✅ Token yenilendi (Bearer'lı)")
            return True
        except (requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as e:
            print(f"[{self.device_id}] ⚠️ Token yenileme ağ hatası: {e}")
            self._wait_if_network_reset_active(context="token-refresh-error")
            return False
        except Exception as e:
            print(f"[{self.device_id}] ❌ Yenileme FAIL: {e}")
            return False

    def send_earn_roll_requests(self):
        if not self.ensure_connection(): return False
        if not self.authorization:
            print(f"[{self.device_id}] ❌ Token yok → spin iptal")
            self.spin_failed = True
            return False
        auth_header = normalize_bearer(self.authorization)
        url = "https://spincoin.appmobile.top/graphql"
        payload = {"operationName": "earnRollGame", "variables": {"token": "token_recaptcha"},
            "query": "mutation earnRollGame($token: String) {\n  earnRollGame(token: $token) {\n    user {\n      id\n      balance\n      credits\n      username\n      email\n      admin\n      status\n      createAt\n      log\n      xp\n      level\n      next_level\n      bonus_level\n      address_fp\n      bonus_loyalty\n      total_earn\n      statistics_earn {\n        id\n        clicks\n        total\n        __typename\n      }\n      __typename\n    }\n    result\n    spin {\n      spinOne\n      spinTwo\n      __typename\n    }\n    notification\n    __typename\n  }\n}\n"}
        ua = self.user_agent if self.user_agent else "Mozilla/5.0 (Linux; Android 12; SM-A226B Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/101.0.4951.61 Mobile Safari/537.36"
        headers = {'User-Agent': ua, 'Accept-Encoding': "gzip, deflate",
            'Content-Type': "application/json", 'authorization': auth_header,
            'origin': "https://spincoin.appmobile.top",
            'x-requested-with': "com.spincoin.appmobile.top",
            'sec-fetch-site': "same-origin", 'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty", 'referer': "https://spincoin.appmobile.top/dashboard",
            'accept-language': "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"}
        proxies = {}
        if self.proxy_ip and self.proxy_port:
            if self.proxy_username and self.proxy_password:
                proxy_url = f"socks5://{self.proxy_username}:{self.proxy_password}@{self.proxy_ip}:{self.proxy_port}"
            else:
                proxy_url = f"socks5://{self.proxy_ip}:{self.proxy_port}"
            proxies = {"http": proxy_url, "https": proxy_url}
        print(f"\n[{self.device_id}] 📡 POST - {self.gmail}")
        success_count = 0; self.spin_failed = False
        token_refresh_done = False
        for i in range(11):
            # v66: Her spin POST öncesi ağ reset kontrolü — uçak modu varken istek atma
            self._wait_if_network_reset_active(context=f"spin-POST-{i+1}")
            try:
                response = requests.post(url, json=payload, headers=headers,
                                         proxies=proxies, timeout=30)
                if response.status_code in (401, 403):
                    if i == 0 and not token_refresh_done:
                        token_refresh_done = True
                        if self._refresh_token_if_needed("HTTP 401 Unauthorized"):
                            headers['authorization'] = normalize_bearer(self.authorization)
                            continue
                    print(f"[{self.device_id}] ❌ HTTP {response.status_code}")
                    self.spin_failed = True; return False
                if response.status_code == 200:
                    data = response.json()
                    if 'errors' in data and data['errors']:
                        error_msg = data['errors'][0].get('message', '')
                        if "deactivated" in error_msg.lower() or "disabled" in error_msg.lower():
                            print(f"[{self.device_id}] 🚫 BANLI! {error_msg}")
                            self.spin_failed = True; return False
                        if i == 0 and not token_refresh_done and self._is_jwt_error(error_msg):
                            token_refresh_done = True
                            if self._refresh_token_if_needed(error_msg):
                                headers['authorization'] = normalize_bearer(self.authorization)
                                continue
                            self.spin_failed = True; return False
                        if "no more spins" in error_msg.lower():
                            if success_count > 0:
                                print(f"[{self.device_id}] ℹ️ Spin bitti ({success_count})")
                                return True
                            else:
                                print(f"[{self.device_id}] ❌ Spin bitti, 0")
                                self.spin_failed = True; return False
                        else:
                            if success_count == 0: self.spin_failed = True
                            print(f"[{self.device_id}] ⚠️ {error_msg}")
                            continue
                    if data and 'data' in data and data['data']:
                        earn_data = data['data'].get('earnRollGame')
                        if earn_data:
                            result = earn_data.get('result')
                            if result is not False and result is not None:
                                success_count += 1
                                balance = earn_data.get('user', {}).get('balance')
                                if balance is not None:
                                    try:
                                        balance_int = int(float(balance))
                                        self.last_balance = balance_int
                                        if self.first_spin_balance is None:
                                            self.first_spin_balance = balance_int
                                            self.target_balance = self._compute_dynamic_target(balance_int)
                                        else:
                                            print(f"[{self.device_id}] ✅ Balance: {balance_int} ({success_count}/11)")
                                    except Exception: pass
                                if success_count >= 10: return True
                            else:
                                if success_count == 0: self.spin_failed = True
                                continue
                    else:
                        if success_count == 0: self.spin_failed = True
                        continue
                else:
                    if success_count == 0: self.spin_failed = True
                    continue
            except (requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout,
                    requests.exceptions.ProxyError) as e:
                # v66: Ağ kesintisi (uçak modu?) → bayrak kontrolü yap, çökme
                print(f"[{self.device_id}] ⚠️ Ağ hatası (spin POST): {e}")
                self._wait_if_network_reset_active(context="spin-POST-network-error")
                if success_count == 0:
                    self.spin_failed = True
            except Exception as e:
                print(f"[{self.device_id}] ❌ {e}")
                if success_count == 0:
                    self.spin_failed = True
            if i < 10:
                time.sleep(random.uniform(0.8, 2.0))
        return success_count >= 10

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
                    print(f"  ✅ {sol:.8f}")
                    break
                else: print("  ❌ Pozitif!")
            except: print("  ❌ Sayı!")

    def _countdown_wait(self, total_seconds, label="BEKLEME"):
        """v66: Ağ reset bayrağı kalkarsa bekleme durur, bayrak inene kadar bekler, sonra devam."""
        if total_seconds <= 0:
            return
        start_ts = time.time()
        end_ts = start_ts + total_seconds
        end_dt = datetime.fromtimestamp(end_ts)
        print(f"\n⏳ [{label}] {total_seconds // 60}dk {total_seconds % 60}s → {end_dt.strftime('%H:%M:%S')}")
        last_print = -1
        while True:
            # v66: Her saniye ağ reset kontrolü — uçak modu açılırsa hemen dur
            self._wait_if_network_reset_active(context=label)
            now = time.time()
            remaining = int(end_ts - now)
            if remaining <= 0:
                break
            if remaining != last_print and (remaining % 30 == 0 or remaining <= 10):
                elapsed = int(now - start_ts)
                print(f"⏳ [{label}] {elapsed}/{total_seconds}s | Kalan: {remaining // 60}dk {remaining % 60}s")
                last_print = remaining
            time.sleep(1)
        print(f"✅ [{label}] OK\n")

    def _do_withdraw_with_human_wait(self):
        if self.withdraw_threshold == 0:
            return False
        if not self.gmail or self.gmail in self.withdrawn_emails:
            return False
        if not isinstance(self.last_balance, (int, float)):
            return False
        if self.last_balance < self.withdraw_threshold:
            return False
        if not self.authorization:
            print(f"[{self.device_id}] ❌ Token yok → çekim atlandı")
            return False

        # v66: Çekim başlamadan önce ağ reset varsa bekle
        self._wait_if_network_reset_active(context="çekim-öncesi")

        auth_for_withdraw = normalize_bearer(self.authorization)
        amount = int(self.last_balance)
        sol_amount = None
        if self.sol_value and self.sol_value > 0:
            sol_amount = (amount / 1000.0) * self.sol_value
            print(f"\n[{self.device_id}] 💰 ÇEKİM: {self.gmail} | {amount} puan | {sol_amount:.8f} SOL")
        else:
            print(f"\n[{self.device_id}] 💰 ÇEKİM: {self.gmail} | {amount} puan | SOL değeri girilmemiş")
        wait_seconds = random.randint(180, 300)
        print(f"[{self.device_id}] ⏳ İnsansı bekleme: {wait_seconds // 60}dk {wait_seconds % 60}s")
        self._countdown_wait(wait_seconds, "ÇEKİM ÖNCESİ")

        # v66: Bekleme bittikten sonra tekrar kontrol (bekleme sırasında reset açılmış olabilir)
        self._wait_if_network_reset_active(context="çekim-API-öncesi")

        try:
            client = SpinCoinWithdrawClient(
                verbose=True,
                proxy_ip=self.proxy_ip, proxy_port=self.proxy_port,
                proxy_username=self.proxy_username, proxy_password=self.proxy_password,
                user_agent=self.user_agent, tag=self.device_id)
            client.use_existing_token(self.gmail, auth_for_withdraw)
            client.discover_sol_id()
            client.fetch_user()
            result = client.withdraw(amount)
            self.last_withdraw_result = result
            self.withdrawn_emails.add(self.gmail)
            # v64: kalıcı (tüm turlar) çekim kaydına da ekle
            self.all_withdrawn_emails.add(self.gmail)
            if sol_amount is not None:
                self.withdrawn_details[self.gmail] = {'points': amount, 'sol': sol_amount}
                # v64: aynı bilgiyi kalıcı dict'te de tut (aynı gmail birden fazla turda
                # çekilirse en son çekim geçerli olacak şekilde güncelle)
                self.all_withdrawn_details[self.gmail] = {'points': amount, 'sol': sol_amount}
            print(f"\n[{self.device_id}] ✅ ÇEKİM OK! {amount} puan → {sol_amount:.8f} SOL | hash={result.get('hash')}" if sol_amount is not None else f"\n[{self.device_id}] ✅ ÇEKİM OK! hash={result.get('hash')}")
            return True
        except Exception as e:
            self.last_withdraw_error = str(e)
            err = str(e).lower()
            if "unauthorized" in err or "401" in err or "jwt" in err:
                print(f"[{self.device_id}] ⚠️ Token hatası → çekim atlandı")
            else:
                print(f"[{self.device_id}] ❌ Çekim hata: {e}")
            return False

    def run_single_spin_attempt(self, skip_launch=False):
        if not self.ensure_connection():
            return False
        # v66: Spin denemesi başlamadan ağ reset kontrolü
        self._wait_if_network_reset_active(context="spin-attempt")
        if not skip_launch:
            if not self.find_and_launch_app():
                print(f"[{self.device_id}] ❌ App FAIL")
                return False
        if not self._check_login_state_before_rek_izle():
            return False
        
        # v63: Reklam butonu TEK SEFER aranır. Bulunamazsa hata sayılır + uygulama yeniden başlatılır.
        if not self.find_rek_izle_with_recovery(max_attempts=1, interval=5):
            self.rek_izle_fail_count += 1
            print(f"[{self.device_id}] ❌ rek_izle yok! ({self.rek_izle_fail_count}/5)")
            # Uygulamayı yeniden başlat (hata sonrası)
            if self.package_name:
                print(f"[{self.device_id}] 🔄 Hata sonrası uygulama yeniden başlatılıyor...")
                self.force_stop_app(self.package_name)
                self.random_sleep(1.5, 3)
                self.restart_app(self.package_name)
                self.random_sleep(2, 4)
            if self.rek_izle_fail_count >= 5:
                print(f"[{self.device_id}] 🚨 5 kez üst üste reklam izleme başarısız! MacroDroid'e bildiriliyor...")
                self.rek_izle_fail_count = 0
                if self.status_url:
                    self._notify_and_wait_for_resume()
            return False
        else:
            # Başarılı olursa sayaç sıfırlanır
            self.rek_izle_fail_count = 0
            
        if not self.watch_single_ad():
            print(f"[{self.device_id}] ⚠️ Reklam FAIL")
            return False
        time.sleep(random.uniform(0.8, 2.0))
        if self.package_name:
            self.force_stop_app(self.package_name)
            self.random_sleep(0.8, 2.0)
            if not self.restart_app(self.package_name):
                return False
        else: return False
        spin_result = self.send_earn_roll_requests()
        return spin_result

    def logout_and_cleanup(self):
        if not self.package_name: return False
        if not self.ensure_connection(): return False
        try:
            print(f"[{self.device_id}] 🚪 Logout...")
            self.force_stop_app(self.package_name)
            self.random_sleep(1, 3)
            self.restart_app(self.package_name)
            self.random_sleep(2, 4)
            self.check_and_click_logout()
            self.force_stop_app(self.package_name)
            self.random_sleep(1, 2)
            self.clear_app_data()
            self.random_sleep(1, 2)
            return True
        except Exception as e:
            print(f"[{self.device_id}] ⚠️ Logout: {e}")
            return False

    def _do_initial_login_setup(self):
        # v66: Login setup öncesi ağ reset kontrolü
        self._wait_if_network_reset_active(context="initial-login-setup")
        get_started_var = False
        for attempt in range(3):
            if not self.find_and_launch_app():
                self.random_sleep(1, 3)
                continue
            if self.d and self.d(text="Getting Started").exists:
                get_started_var = True
                break
            self.random_sleep(1, 3)
        if not get_started_var:
            for attempt in range(3):
                if self.d and self.d(text="See an ad and win + 10 spins").exists:
                    print(f"[{self.device_id}] ✅ Zaten login")
                    return True
                self.random_sleep(2, 3)
        print(f"[{self.device_id}] 🔐 Login akışı: {self.gmail}")
        if not self.perform_initial_setup_flow():
            print(f"[{self.device_id}] ❌ Login FAIL")
            return False
        return True

    def _notify_and_wait_for_new_user(self):
        """
        v65: Hesap bitti → Global ağ reset.
        1. Global bayrağı kaldır (diğer tüm cihazlar dursun)
        2. MacroDroid'e 'görevler bitti' gönder → uçak modu (temiz IP)
        3. 'yeni kullanıcı ver' gelince bayrağı indir + ekstra 15s bekle
        """
        if not self.status_url:
            return True

        # 1. Global bayrağı kaldır → diğer cihazlar bekleyecek
        if self.db_manager:
            self.db_manager.set_network_reset(True, by_device=self.device_id)
            print(f"[{self.device_id}] 🚩 Global ağ reset bayrağı KALDIRILDI (görevler bitti). Diğer cihazlar bekleyecek.")

        print(f"\n[{self.device_id}] 📤 POST 'görevler bitti' → {self.status_url}")
        try:
            r = requests.post(self.status_url,
                             json={"status": "görevler bitti", "last_user_email": self.gmail},
                             verify=False, timeout=10)
            print(f"[{self.device_id}]    ✅ HTTP {r.status_code}")
        except Exception as e:
            print(f"[{self.device_id}]    ⚠️ POST hata: {e}")
            if self.db_manager:
                self.db_manager.set_network_reset(False)
            return False

        print(f"[{self.device_id}] ⏳ MacroDroid uçak modu (25s+50s) + 'yeni kullanıcı ver' bekleniyor...")
        print(f"[{self.device_id}]    GET polling: her 50s, max 10 dk")

        max_wait = 600
        start = time.time()
        poll_interval = 15
        last_poll_elapsed = -poll_interval
        got_new_user = False

        while time.time() - start < max_wait:
            elapsed = time.time() - start
            if elapsed - last_poll_elapsed >= poll_interval:
                last_poll_elapsed = elapsed
                try:
                    r = requests.get(self.status_url, verify=False, timeout=10)
                    data = r.json()
                    status = (data.get('status') or '').lower()
                    print(f"[{self.device_id}] 🔍 [{int(elapsed)}s] Status: '{status}' (Son hesap: {data.get('last_user_email')})")
                    if 'yeni kullanıcı ver' in status or 'yeni kullanici ver' in status:
                        print(f"[{self.device_id}] ✅ 'yeni kullanıcı ver' alındı, devam!")
                        try:
                            requests.post(self.status_url,
                                         json={"status": "hesap çalışıyor", "last_user_email": self.gmail},
                                         verify=False, timeout=10)
                            print(f"[{self.device_id}]    🔄 Status reset: 'hesap çalışıyor'")
                        except Exception as e:
                            print(f"[{self.device_id}]    ⚠️ Reset hata: {e}")
                        got_new_user = True
                        break
                except requests.exceptions.ConnectionError:
                    print(f"[{self.device_id}] ⚠️ [{int(elapsed)}s] Bağlantı yok (uçak modu?)")
                except Exception as e:
                    print(f"[{self.device_id}] ⚠️ [{int(elapsed)}s] GET hata: {e}")
            time.sleep(1)

        if not got_new_user:
            print(f"[{self.device_id}] ⏰ 10dk timeout, sonraki hesaba geçiliyor")

        # Ağın tamamen oturması için ekstra bekleme
        print(f"[{self.device_id}] ⏳ Ağ oturması için ekstra 15s bekleniyor...")
        time.sleep(15)

        # 2. Global bayrağı indir → herkes devam edebilir
        if self.db_manager:
            self.db_manager.set_network_reset(False)
            print(f"[{self.device_id}] 🚩 Global ağ reset bayrağı İNDİRİLDİ (görevler bitti). Herkes devam edebilir.")

        return got_new_user

    def _notify_and_wait_for_resume(self):
        """
        v65: 5x reklam fail → Global ağ reset.
        1. Global bayrağı kaldır (diğer tüm cihazlar dursun)
        2. MacroDroid'e 'reklam izleme olmuyor' gönder → uçak modu (temiz IP)
        3. 'devam et' gelince bayrağı indir + ekstra 15s bekle
        """
        if not self.status_url:
            return True

        # 1. Global bayrağı kaldır → diğer cihazlar bekleyecek
        if self.db_manager:
            self.db_manager.set_network_reset(True, by_device=self.device_id)
            print(f"[{self.device_id}] 🚩 Global ağ reset bayrağı KALDIRILDI. Diğer cihazlar bekleyecek.")

        print(f"\n[{self.device_id}] 📤 POST 'reklam izleme olmuyor' → {self.status_url}")
        try:
            r = requests.post(self.status_url,
                             json={"status": "reklam izleme olmuyor", "last_user_email": self.gmail},
                             verify=False, timeout=10)
            print(f"[{self.device_id}]    ✅ HTTP {r.status_code}")
        except Exception as e:
            print(f"[{self.device_id}]    ⚠️ POST hata: {e}")
            # POST bile gidemediyse bile bayrağı temizlemeden çıkma; yine de temizleyelim
            if self.db_manager:
                self.db_manager.set_network_reset(False)
            return False

        print(f"[{self.device_id}] ⏳ MacroDroid uçak modu (25s+50s) + 'devam et' bekleniyor...")
        print(f"[{self.device_id}]    GET polling: her 50s, max 10 dk")

        max_wait = 600
        start = time.time()
        poll_interval = 15
        last_poll_elapsed = -poll_interval
        got_resume = False

        while time.time() - start < max_wait:
            elapsed = time.time() - start
            if elapsed - last_poll_elapsed >= poll_interval:
                last_poll_elapsed = elapsed
                try:
                    r = requests.get(self.status_url, verify=False, timeout=10)
                    data = r.json()
                    status = (data.get('status') or '').lower()
                    print(f"[{self.device_id}] 🔍 [{int(elapsed)}s] Status: '{status}' (Son hesap: {data.get('last_user_email')})")
                    if 'devam et' in status:
                        print(f"[{self.device_id}] ✅ 'devam et' alındı, kaldığı yerden devam ediliyor!")
                        try:
                            requests.post(self.status_url,
                                         json={"status": "hesap çalışıyor", "last_user_email": self.gmail},
                                         verify=False, timeout=10)
                            print(f"[{self.device_id}]    🔄 Status reset: 'hesap çalışıyor'")
                        except Exception as e:
                            print(f"[{self.device_id}]    ⚠️ Reset hata: {e}")
                        got_resume = True
                        break
                except requests.exceptions.ConnectionError:
                    print(f"[{self.device_id}] ⚠️ [{int(elapsed)}s] Bağlantı yok (uçak modu?)")
                except Exception as e:
                    print(f"[{self.device_id}] ⚠️ [{int(elapsed)}s] GET hata: {e}")
            time.sleep(1)

        if not got_resume:
            print(f"[{self.device_id}] ⏰ 10dk timeout, mevcut hesapta devam ediliyor")

        # Ağın tamamen oturması için ekstra bekleme
        print(f"[{self.device_id}] ⏳ Ağ oturması için ekstra 15s bekleniyor...")
        time.sleep(15)

        # 2. Global bayrağı indir → herkes devam edebilir
        if self.db_manager:
            self.db_manager.set_network_reset(False)
            print(f"[{self.device_id}] 🚩 Global ağ reset bayrağı İNDİRİLDİ. Herkes devam edebilir.")

        return got_resume

    def _wait_if_network_reset_active(self, context=""):
        """v66: Global ağ reseti varsa bu cihazı beklet (diğer cihaz uçak modunda).
        Tüm ağ kullanan işlemlerden ÖNCE çağrılmalı. context sadece log için."""
        if not self.db_manager:
            return
        waited = False
        while True:
            locked_by = self.db_manager.is_network_reset_active()
            if not locked_by:
                break
            # Kendi cihazımız reset yapıyorsa bekleme (zaten _notify içindeyiz)
            if locked_by == self.device_id:
                break
            waited = True
            ctx = f" [{context}]" if context else ""
            print(f"[{self.device_id}] ⏸️ Ağ reseti aktif (yapan: {locked_by}){ctx}. 8s bekleniyor...")
            time.sleep(8)
        if waited:
            print(f"[{self.device_id}] ▶️ Ağ reseti bitti, devam ediliyor{(' ['+context+']') if context else ''}.")

    def run_loops_with_recovery(self, cycle_count):
        self.total_devices = self.get_total_devices()
        if self.total_devices == 0:
            print(f"[{self.device_id}] ❌ DB'de hesap yok!"); return
        print(f"\n{'='*70}")
        print(f"[{self.device_id}] 📊 v66 TUR DÖNGÜSÜ (Global Ağ Reset Korumalı)")
        print(f"[{self.device_id}]    Toplam: {self.total_devices} | Tur: {cycle_count}")
        print(f"[{self.device_id}]    Çekim eşiği: {self.withdraw_threshold}")
        print(f"[{self.device_id}]    Çekim arası: 3-5 dk")
        print(f"[{self.device_id}]    Status URL: {self.status_url or '(devre dışı)'}")
        print(f"{'='*70}")
        total_accounts_processed = 0; total_withdraws_done = 0
        for cycle in range(1, cycle_count + 1):
            print(f"\n{'#'*70}\n[{self.device_id}] 🔁 TUR {cycle}/{cycle_count}\n{'#'*70}")
            # v64: Withdraw set'leri HER TUR BAŞINDA sıfırlanır.
            self.withdrawn_emails = set()
            self.withdrawn_details = {}
            print(f"[{self.device_id}] 🔄 Withdraw takip setleri sıfırlandı (tur başı)")
            completed_emails = set(); accounts_done_in_cycle = 0
            consecutive_failures = 0; max_consecutive_failures = 1  # v64: 3 → 1
            while True:
                # v65: Her yeni hesap denemesinden önce global ağ reset kontrolü
                self._wait_if_network_reset_active()

                print(f"\n{'━'*70}")
                print(f"[{self.device_id}] 🎯 TUR {cycle} | HESAP #{accounts_done_in_cycle + 1}")
                print(f"{'━'*70}")
                self.spin_failed = False
                if not self.acquire_assigned_account(exclude_emails=completed_emails):
                    consecutive_failures += 1
                    print(f"[{self.device_id}] ⚠️ Hesap yok ({consecutive_failures}/{max_consecutive_failures})")
                    if consecutive_failures >= max_consecutive_failures:
                        print(f"[{self.device_id}] ✅ TUR {cycle} bitti (hesap kalmadı)"); break
                    continue
                consecutive_failures = 0
                self.first_spin_balance = None; self.target_balance = None
                self.start_time = self.get_current_time(); self.last_balance = None
                print(f"\n[{self.device_id}] 👤 {self.gmail}")
                if not self.set_proxy():
                    print(f"[{self.device_id}] ❌ Proxy FAIL")
                    completed_emails.add(self.gmail); self.release_account()
                    self.random_sleep(5, 10); continue
                if not self._do_initial_login_setup():
                    print(f"[{self.device_id}] ❌ Login FAIL")
                    self.logout_and_cleanup()
                    completed_emails.add(self.gmail); self.release_account()
                    continue
                target_reached = False; spin_attempts = 0; first_spin_cycle = True
                while True:
                    # v65: Her spin öncesi de global ağ reset kontrolü
                    self._wait_if_network_reset_active()

                    spin_attempts += 1
                    cur = f"{int(self.last_balance)}" if isinstance(self.last_balance, (int, float)) else "?"
                    tgt = f"{int(self.target_balance)}" if self.target_balance is not None else "?"
                    print(f"\n[{self.device_id}] 🔄 SPIN {spin_attempts} | Mevcut: {cur} | Hedef: {tgt}")
                    self.run_single_spin_attempt(skip_launch=not first_spin_cycle)
                    first_spin_cycle = False
                    if (self.target_balance is not None
                            and isinstance(self.last_balance, (int, float))
                            and self.last_balance >= self.target_balance):
                        print(f"\n[{self.device_id}] 🎉 HEDEF! {int(self.last_balance)} >= {int(self.target_balance)}")
                        target_reached = True; break
                    time.sleep(random.uniform(0.8, 2.0))
                if target_reached and self.withdraw_threshold > 0:
                    if self._do_withdraw_with_human_wait(): total_withdraws_done += 1
                print(f"\n[{self.device_id}] 🚪 Logout...")
                self.logout_and_cleanup()
                log_entry = {
                    "gmail": self.gmail, "authorization": self.authorization,
                    "start_time": self.start_time, "end_time": self.get_current_time(),
                    "duration": self.calculate_time_diff(self.start_time, self.get_current_time()),
                    "loop_success": 1 if target_reached else 0,
                    "loop_failed": 0 if target_reached else 1,
                    "sol_value": f"{self.sol_value:.8f}" if self.sol_value else None,
                    "last_balance": int(self.last_balance) if isinstance(self.last_balance, (int, float)) else None,
                    "status": "COMPLETED" if target_reached else "ERROR",
                    "device_id": self.device_id,
                    "error_message": None if target_reached else f"Hedef ({self.target_balance}) ulaşılamadı",
                }
                if isinstance(self.last_balance, (int, float)) and self.sol_value:
                    try: log_entry["sol_amount"] = f"{(self.last_balance/1000)*self.sol_value:.8f}"
                    except: pass
                self.log_data = log_entry
                self.save_log_to_file()
                completed_emails.add(self.gmail); self.release_account()
                accounts_done_in_cycle += 1; total_accounts_processed += 1
                print(f"[{self.device_id}] ✅ Hesap #{accounts_done_in_cycle} ({self.gmail})")

                if self.status_url:
                    self._notify_and_wait_for_new_user()
                else:
                    wait_time = random.uniform(100, 200)
                    print(f"[{self.device_id}] ⏳ Sonraki hesap: {int(wait_time//60)}dk {int(wait_time%60)}s")
                    time.sleep(wait_time)

            print(f"\n[{self.device_id}] ✅ TUR {cycle} TAMAM | İşlenen: {accounts_done_in_cycle} | Çekim: {total_withdraws_done}")
            if cycle < cycle_count:
                time.sleep(random.uniform(60, 120))
        print(f"\n[{self.device_id}] 📊 v66 SONUÇ | Tur: {cycle_count} | İşlenen: {total_accounts_processed} | Çekim: {total_withdraws_done}")


# ============================================================================
# SPINCOIN OTOMASYON
# ============================================================================

class SpinCoinAutomation:
    def __init__(self, db_manager=None):
        self.work_dir = "/storage/emulated/0/Download/spincoin"
        self.img_dir = f"{self.work_dir}/Pixel_1"
        self.devices = []; self.device_objects = []
        self.wait_between_loops = 5
        self.db_manager = db_manager
        self.dashboard_app = None
        self.device_count = 0

    def interactive_token_refresh(self):
        print("\n" + "="*70)
        print("🔄 İNTERAKTİF JWT YENİLEME - HESAP SEÇMELİ")
        print("="*70)
        if not self.db_manager:
            print("❌ DB yok!"); return
        devices = self.db_manager.get_managed_devices()
        total = len(devices)
        if total == 0:
            print("❌ DB'de hesap yok!"); return
        while True:
            devices = self.db_manager.get_managed_devices()
            total = len(devices)
            print(f"\n📋 Veritabanındaki {total} hesap:\n")
            print(f"{'No':<4} {'Gmail':<38} {'Token (Bearer)'}")
            print("-" * 105)
            for i, d in enumerate(devices, 1):
                gmail = d.get('gmail') or '(yok)'
                auth = d.get('authorization') or '(yok)'
                auth_preview = (auth[:45] + "...") if len(auth) > 45 else auth
                marker = " 🔒" if d.get('in_use') else ""
                print(f"{i:<4} {gmail:<38} {auth_preview}{marker}")
            print("-" * 105)
            print(f"\nSeçim: 1-{total} arası numara  |  'q' = çıkış")
            raw = input("🔢 Hesap No: ").strip().lower()
            if raw in ('q', 'quit', 'exit'):
                print("👋 Çıkış yapılıyor"); return
            try:
                idx = int(raw)
                if not (1 <= idx <= total):
                    print(f"❌ Geçersiz! 1-{total} arası olmalı."); continue
            except ValueError:
                print("❌ Geçersiz giriş! Sayı girin."); continue
            selected = devices[idx - 1]
            gmail = selected.get('gmail')
            if not gmail:
                print("❌ Seçilen hesabın gmail'i yok!"); continue
            print(f"\n{'='*70}\n🔑 JWT YENİLENİYOR: {gmail}\n{'='*70}")
            try:
                client = SpinCoinWithdrawClient(verbose=True, tag=gmail.split('@')[0])
                new_token = client.login(gmail, self.db_manager)
                norm_new = normalize_bearer(new_token)
                print(f"\n✅ JWT YENİLENDİ: {gmail}")
                print(f"   Yeni token: {norm_new[:70]}...")
                print(f"   💾 DB güncellendi (Bearer formatı)")
            except Exception as e:
                print(f"\n❌ Yenileme HATASI: {e}")
            print(f"\n{'─'*70}")
            ans = input("Başka hesap yenilensin mi? (e/h): ").strip().lower()
            if ans != 'e':
                print("\n✅ JWT yenileme işlemi tamamlandı."); return

    def connect_adb(self):
        print("=" * 60)
        print("ADB BAĞLANTI (v66)")
        print("=" * 60)
        subprocess.run(["adb", "start-server"], capture_output=True, timeout=20)
        time.sleep(1)
        try:
            while True:
                ip = input("\n[1/3] IP adresi: ").strip()
                if self._validate_ip(ip): break
                print("❌ Geçersiz IP!")
            managed_count = self.db_manager.get_managed_device_count() if self.db_manager else 0
            if managed_count == 0:
                print("\n❌ DB'de cihaz yok!"); return False
            available = self.db_manager.get_available_device_count() if self.db_manager else 0
            print(f"\n📱 Toplam {managed_count} hesap, müsait: {available}")
            if self.db_manager:
                print(f"\n📊 Atama dağılımı:")
                for info in self.db_manager.count_assigned_devices():
                    idx = info['assigned_device_index']
                    label = "ATANMAMIŞ (NULL)" if idx is None else f"Cihaz {idx + 1}"
                    print(f"   {label} (idx={idx}) → {info['count']} hesap, kullanımda {info['in_use'] or 0}")
            while True:
                try:
                    count = int(input(f"\nKaç cihaz? (1-{managed_count}): ").strip())
                    if 1 <= count <= managed_count: break
                except ValueError:
                    pass
                print(f"❌ 1-{managed_count}!")
            self.device_count = count
            ports = []
            print(f"{count} adet port girin:")
            for i in range(count):
                while True:
                    try:
                        port = int(input(f"  Port {i+1}: ").strip())
                        if 1 <= port <= 65535: ports.append(port); break
                    except ValueError:
                        pass
                    print("    ❌!")
            print(f"\nBağlanıyor...")
            for port in ports:
                addr = f"{ip}:{port}"
                subprocess.run(["adb", "disconnect", addr], capture_output=True, timeout=20)
                time.sleep(0.5)
                result = subprocess.run(["adb", "connect", addr], capture_output=True, text=True, timeout=20)
                if "connected" in result.stdout.lower() or "already" in result.stdout.lower():
                    print(f"  ✅ {addr}")
                else:
                    print(f"  ❌ {addr}")
            time.sleep(2)
            devices_result = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=20)
            self.devices = []
            for line in devices_result.stdout.strip().split('\n')[1:]:
                if '\t' in line and 'device' in line:
                    self.devices.append(line.split('\t')[0].strip())
            print(f"\n📱 Bağlı: {len(self.devices)}")
            for d in self.devices: print(f"   - {d}")
            if len(self.devices) < count:
                print(f"❌ {count} gerekli, {len(self.devices)} var!"); return False
            print(f"\n✅ {count} cihaz bağlandı.")
            return True
        except KeyboardInterrupt:
            print("\n\n⚠️ ADB bağlantısı iptal edildi (Ctrl+C).")
            raise

    def _validate_ip(self, ip):
        parts = ip.split('.')
        if len(parts) != 4: return False
        try: return all(0 <= int(p) <= 255 for p in parts)
        except: return False

    def create_device_objects(self):
        for i, device_id in enumerate(self.devices[:self.device_count]):
            device_obj = SpinCoinDevice(
                device_id=device_id, work_dir=self.work_dir,
                img_dir=f"{self.work_dir}/Pixel_1",
                db_manager=self.db_manager, device_count=self.device_count)
            device_obj.current_device_index = i
            self.device_objects.append(device_obj)
        print(f"\n✅ {len(self.device_objects)} cihaz oluşturuldu.")
        for i, obj in enumerate(self.device_objects):
            print(f"   Cihaz {i+1}: {obj.device_id} | Şablon: {os.path.basename(obj.img_dir)}")

    def collect_status_endpoints(self):
        print("\n" + "="*70)
        print("📡 STATUS ENDPOINT AYARLARI (MacroDroid Entegrasyonu)")
        print("="*70)
        print("Bot her hesap bitince POST 'görevler bitti' atacak.")
        print("MacroDroid uçak modu sonrası POST 'yeni kullanıcı ver' atacak.")
        print("Bot 50s'de bir GET ile 'yeni kullanıcı ver' bekleyecek.")
        print("Cihaz adı boş bırakılırsa o cihaz için status devre dışı.\n")
        base = input("Base URL (Enter=http://localhost:5000/api/status): ").strip()
        if not base:
            base = "http://localhost:5000/api/status"
        if base.startswith("https://"):
            base = base.replace("https://", "http://", 1)
            print("⚠️ HTTPS girildi, HTTP'ye çevrildi (Flask dev sunucusu HTTP çalışır).")
        base = base.rstrip('/')
        print()
        for i, device_obj in enumerate(self.device_objects, 1):
            print(f"Cihaz {i}/{len(self.device_objects)}: {device_obj.device_id}")
            default_name = f"Hasan_{i}"
            name = input(f"  Cihaz Adı (Enter={default_name}, '-'=atla): ").strip()
            if name == '-':
                device_obj.status_url = None
                print(f"  ⏭️ Status devre dışı")
                continue
            if not name:
                name = default_name
            device_obj.status_url = f"{base}/{name}/"
            print(f"  ✅ {device_obj.status_url}")

    def run_device_thread(self, device_obj, cycle_count):
        try:
            print(f"[{device_obj.device_id}] 🕐 {device_obj.get_current_time()}")
            device_obj.total_devices = device_obj.get_total_devices()
            if device_obj.total_devices == 0:
                print(f"[{device_obj.device_id}] ❌ DB'de hesap yok!"); return
            device_obj.run_loops_with_recovery(cycle_count)
        except ConnectionError as e:
            print(f"[{device_obj.device_id}] 💥 Bağlantı: {e}")
        except Exception as e:
            print(f"[{device_obj.device_id}] 💥 Thread: {e}")
        finally:
            if device_obj.gmail: device_obj.release_account()

    def setup_dashboard(self):
        self.dashboard_app = SpinCoinDashboard(self.db_manager)
        return self.dashboard_app

    def run_bot(self):
        print("=" * 70)
        print("SPINCOIN AUTOMATION v66 - GLOBAL AĞ RESET KİLİDİ + ÇOKLU CİHAZ SENKRON")
        print("=" * 70)
        if self.db_manager:
            self.db_manager.reset_all_devices()
        try:
            if not self.connect_adb():
                print("❌ ADB başarısız!"); return False
            self.create_device_objects()
            while True:
                try:
                    cycle_count = int(input("\n🔁 Kaç TUR? (1+): ").strip())
                    if cycle_count >= 1: break
                except ValueError:
                    pass
                print("❌ 1+")
        except KeyboardInterrupt:
            print("\n\n⚠️ Kurulum iptal edildi (Ctrl+C). Çıkılıyor...")
            return False

        print("\n" + "="*70)
        print("1️⃣  SOL DEĞERİ")
        print("="*70)
        for device_obj in self.device_objects:
            device_obj.collect_sol_value()

        print("\n" + "="*70)
        print("2️⃣  ÇEKİM EŞİĞİ (0 = devre dışı)")
        print("   Çekim öncesi 3-5 dk, MEVCUT token")
        print("="*70)
        for device_obj in self.device_objects:
            device_obj.collect_withdraw_threshold()

        print("\n" + "="*70)
        print("3️⃣  HEDEF BALANCE MODU (v66)")
        print("   Her döngüde oluşan hedef balance nasıl belirlensin?")
        print("   1 = Otomatik (first_balance + 1000..1500 rastgele)")
        print("   2 = Kullanıcı belirler (sabit delta)")
        print("="*70)
        for device_obj in self.device_objects:
            device_obj.collect_target_balance_mode()

        print("\n" + "="*70)
        print("4️⃣  STATUS ENDPOINT (MacroDroid)")
        print("="*70)
        self.collect_status_endpoints()

        print("\n" + "="*70)
        print("📊 AYARLAR")
        print("="*70)
        for i, device_obj in enumerate(self.device_objects):
            print(f"  Cihaz {i+1} ({device_obj.device_id}):")
            print(f"    • 1000 puan = {device_obj.sol_value:.8f} SOL")
            if device_obj.withdraw_threshold == 0:
                print(f"    • 💰 Withdraw: DEVRE DIŞI")
            else:
                print(f"    • 💰 Min çekim: {device_obj.withdraw_threshold} puan")
            if device_obj.target_balance_mode == 2 and device_obj.user_target_delta is not None:
                print(f"    • 🎯 Hedef: KULLANICI (first_balance + {device_obj.user_target_delta})")
            else:
                print(f"    • 🎯 Hedef: OTOMATİK (first_balance + 1000..1500 rastgele)")
            print(f"    • 📡 Status: {device_obj.status_url or '(devre dışı)'}")

        print("\n" + "="*70)
        print("🔄 JWT YENİLEME (v66 - HESAP SEÇMELİ)")
        print("="*70)
        ans = input("  JWT yenileme? (e/h): ").strip().lower()
        if ans == 'e':
            self.interactive_token_refresh()
        else:
            print("  ⏭️ Atlandı (mevcut token'lar kullanılacak)")

        print(f"\n⚠️ v66 GÜVENLİK:")
        print(f"   ✅ UIAutomator2 + elements.json dinamik tıklama")
        print(f"   ✅ Reklam butonu TEK SEFER aranır (3'lü deneme kapalı)")
        print(f"   ✅ Bulunamazsa hata sayılır (1/5) + uygulama yeniden başlatılır")
        print(f"   ✅ 5 kez fail → MacroDroid 'reklam izleme olmuyor' + 'devam et'")
        print(f"   ✅ Reklam izleme: max 200s, her 15s Devam → Close → BACK")
        print(f"   ✅ Hata anında otomatik XML kaydı (xml_logs klasörü)")
        print(f"   ✅ Bearer normalize: DB'de her zaman 'Bearer xxx'")
        print(f"   ✅ Withdraw: MEVCUT token + 3-5 dk bekleme")
        print(f"   ✅ Status API: MacroDroid uçak modu entegrasyonu + last_user_email")
        print(f"   ✅ v64: Withdraw set'leri HER TUR BAŞINDA sıfırlanır")
        print(f"   ✅ v64: Hesap kalmadığında tur tek seferde sonlanır")
        print(f"   ✅ v64: Hedef balance modu — 1=Otomatik, 2=Kullanıcı belirler")
        print(f"   ✅ v66: GLOBAL AĞ RESET güçlendirildi — çekim/login/spin POST içinde de kontrol")
        print(f"   ✅ v66: _countdown_wait ağ-reset aware (çekim beklerken uçak modu → diğerleri durur)")
        print(f"   ✅ v66: ConnectionError anında bayrak kontrolü → çökme engellendi")
        print(f"   ✅ v66: Bir cihaz uçak moduna girince diğerleri TÜM işlemlerde bekler")

        threads = []
        try:
            for device_obj in self.device_objects:
                t = threading.Thread(target=self.run_device_thread,
                    args=(device_obj, cycle_count),
                    name=f"Device-{device_obj.device_id}")
                threads.append(t); t.start(); time.sleep(2)
            print(f"\n⏳ {cycle_count} tur tamamlanana kadar bekleniyor...")
            for t in threads: t.join()
        except KeyboardInterrupt:
            print("\n\n⚠️ ^C algılandı! İşlemler durduruluyor...")
            print("🔌 ADB bağlantıları kesiliyor...")
            try:
                subprocess.run(["adb", "disconnect"], capture_output=True, timeout=10)
                for dev in self.devices:
                    try:
                        subprocess.run(["adb", "disconnect", dev], capture_output=True, timeout=5)
                    except: pass
                print("   ✅ ADB bağlantıları kesildi")
            except Exception as e:
                print(f"   ⚠️ ADB disconnect hatası: {e}")

            print("\n" + "=" * 70)
            print("💰 YAPILAN ÇEKİMLER (SOL ile)")
            print("=" * 70)
            any_withdraw = False
            for device_obj in self.device_objects:
                # v64: tur-başı sıfırlanan set yerine kalıcı kaydı kullan
                if device_obj.all_withdrawn_emails:
                    any_withdraw = True
                    print(f"\n  Cihaz {device_obj.device_id}:")
                    for g in device_obj.all_withdrawn_emails:
                        detail = device_obj.all_withdrawn_details.get(g)
                        if detail:
                            print(f"    - {g} | {detail['points']} puan → {detail['sol']:.8f} SOL")
                        else:
                            print(f"    - {g}")
            if not any_withdraw:
                print("  (Henüz çekim yapılmamış)")

            print("\n🛑 Thread'ler durduruluyor...")
            for t in threads:
                if t.is_alive():
                    t.daemon = True
            print("   ✅ Thread'ler işaretlendi, program sonlandırılıyor...")
            import os
            os._exit(0)

        print("\n" + "=" * 70)
        print("🏁 TAMAMLANDI")
        print("=" * 70)
        for device_obj in self.device_objects:
            print(f"  Cihaz {device_obj.device_id}: {cycle_count} tur")
            # v64: tur-başı sıfırlanan set yerine kalıcı kaydı kullan
            if device_obj.all_withdrawn_emails:
                print(f"    💰 Çekim ({len(device_obj.all_withdrawn_emails)}):")
                for g in device_obj.all_withdrawn_emails:
                    detail = device_obj.all_withdrawn_details.get(g)
                    if detail:
                        print(f"      - {g} | {detail['points']} puan → {detail['sol']:.8f} SOL")
                    else:
                        print(f"      - {g}")
        if self.db_manager:
            self.db_manager.reset_all_devices()
        return True

    def full_rest_post(self):
        print("\n" + "=" * 70)
        print("🎰 v66 - BÜTÜN HESAPLARA SPIN (MEVCUT TOKEN)")
        print("=" * 70)
        if not self.db_manager: print("❌ DB yok!"); return False
        devices = self.db_manager.get_managed_devices()
        if not devices: print("❌ DB'de hesap yok!"); return False
        valid = [d for d in devices if (d.get('gmail') or '').strip() and (d.get('authorization') or '').strip()]
        if not valid: print("❌ Geçerli hesap yok!"); return False
        print(f"\n📋 {len(valid)} geçerli hesap:")
        for i, d in enumerate(valid, 1):
            auth_short = d['authorization'][:55] + "..." if len(d['authorization']) > 55 else d['authorization']
            print(f"  [{i}] {d['gmail']} | Token: {auth_short}")
        choice = input("\n[A] TÜMÜ  [sayı] Tek: ").strip().upper()
        if choice == 'A': selected = valid
        elif choice.isdigit() and 0 < int(choice) <= len(valid): selected = [valid[int(choice) - 1]]
        else: print("❌ Geçersiz!"); return False
        url = "https://spincoin.appmobile.top/graphql"
        payload = {"operationName": "earnRollGame", "variables": {"token": "token_recaptcha"},
            "query": "mutation earnRollGame($token: String) {\n  earnRollGame(token: $token) {\n    user {\n      id\n      balance\n      credits\n      username\n      email\n      admin\n      status\n      createAt\n      log\n      xp\n      level\n      next_level\n      bonus_level\n      address_fp\n      bonus_loyalty\n      total_earn\n      statistics_earn {\n        id\n        clicks\n        total\n        __typename\n      }\n      __typename\n    }\n    result\n    spin {\n      spinOne\n      spinTwo\n      __typename\n    }\n    notification\n    __typename\n  }\n}\n"}
        default_ua = "Mozilla/5.0 (Linux; Android 12; SM-A226B Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/101.0.4951.61 Mobile Safari/537.36"
        total_success = 0; total_failed = 0
        for idx, acc in enumerate(selected, 1):
            gmail = acc['gmail']; auth = normalize_bearer(acc['authorization'])
            ua = acc.get('user_agent') or default_ua
            print(f"\n🎰 {idx}/{len(selected)}: {gmail}")
            headers = {'User-Agent': ua, 'Content-Type': "application/json",
                'authorization': auth, 'origin': "https://spincoin.appmobile.top",
                'x-requested-with': "com.spincoin.appmobile.top",
                'referer': "https://spincoin.appmobile.top/dashboard"}
            acc_success = 0; acc_failed = 0; last_bal = None
            for spin_no in range(1, 12):
                try:
                    r = requests.post(url, json=payload, headers=headers, timeout=30)
                    if r.status_code == 200:
                        data = r.json()
                        if 'errors' in data and data['errors']:
                            err = data['errors'][0].get('message', '') or ''
                            if "no more spins" in err.lower():
                                print(f"   [{spin_no:>2}/11] ⏹️ ({acc_success})"); break
                            print(f"   [{spin_no:>2}/11] ⚠️ {err}")
                            acc_failed += 1; continue
                        ed = data.get('data', {}).get('earnRollGame') if data.get('data') else None
                        if ed and ed.get('result') is not None:
                            acc_success += 1
                            bal = ed.get('user', {}).get('balance')
                            if bal is not None:
                                try: last_bal = int(float(bal))
                                except: pass
                            print(f"   [{spin_no:>2}/11] ✅ Balance: {bal}")
                        else: acc_failed += 1
                    else: acc_failed += 1; print(f"   [{spin_no:>2}/11] ⚠️ HTTP {r.status_code}")
                except Exception as e:
                    acc_failed += 1; print(f"   [{spin_no:>2}/11] ❌ {e}")
                if spin_no < 11: time.sleep(random.uniform(0.8, 2.0))
            total_success += acc_success; total_failed += acc_failed
            print(f"\n   ÖZET: ✅{acc_success} ❌{acc_failed} | Son: {last_bal}")
            if idx < len(selected):
                gap = random.uniform(100, 200)
                print(f"   ⏳ {int(gap//60)}dk {int(gap%60)}s..."); time.sleep(gap)
        print(f"\n✅ TAMAM | ✅{total_success} ❌{total_failed}\n")
        return True

    def run(self):
        print("=" * 70)
        print("SPINCOIN AUTOMATION v66")
        print("=" * 70)
        print("\nSeçenekler:")
        print("  [1] Bot'u çalıştır (Dashboard ile)")
        print("  [2] Sadece Dashboard")
        print("  [3] Sadece Bot")
        print("  [4] Bütün Hesaplara Spin At")
        print("  [5] JWT Yenileme (hesap seçmeli)")
        while True:
            try:
                choice = int(input("\nSeçiminiz: ").strip())
                if choice in [1, 2, 3, 4, 5]: break
            except: pass
            print("❌ 1-5!")
        if choice == 1:
            dashboard_thread = threading.Thread(target=self._run_dashboard, name="DashboardThread")
            dashboard_thread.daemon = True
            dashboard_thread.start()
            print("\n✅ Dashboard: http://localhost:5000")
            time.sleep(2)
            return self.run_bot()
        elif choice == 2:
            self._run_dashboard(); return True
        elif choice == 3:
            return self.run_bot()
        elif choice == 4:
            return self.full_rest_post()
        elif choice == 5:
            self.interactive_token_refresh()
            return True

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
        
        try:
            self.app.json.ensure_ascii = False
        except AttributeError:
            self.app.config['JSON_AS_ASCII'] = False
        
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
                except: return value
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
        def dashboard(): return render_template('dashboard.html')

        @app.route('/login', methods=['GET', 'POST'])
        def login():
            if request.method == 'POST':
                if request.form.get('username') == 'Admin' and request.form.get('password') == '1968Hram':
                    session['logged_in'] = True
                    return jsonify({'success': True})
                return jsonify({'success': False, 'message': 'Geçersiz!'})
            return render_template('login.html')

        @app.route('/logout')
        def logout():
            session.pop('logged_in', None); return redirect(url_for('login'))

        @app.route('/api/status/<device_name>', methods=['GET', 'POST'], strict_slashes=False)
        def device_status_endpoint(device_name):
            if request.method == 'GET':
                data = self.db.get_device_status(device_name)
                return jsonify({
                    'device_name': device_name,
                    'status': data.get('status') or 'bilinmiyor',
                    'last_user_email': data.get('last_user_email') or '',
                    'updated_at': data.get('updated_at')
                })
            else:
                new_status = None
                last_user_email = None
                try:
                    body = request.get_json(silent=True)
                    if body and isinstance(body, dict):
                        new_status = body.get('status')
                        last_user_email = body.get('last_user_email')
                except Exception:
                    pass
                if not new_status:
                    try:
                        raw = request.data.decode('utf-8', errors='ignore').strip()
                        if raw: new_status = raw
                    except Exception:
                        pass
                if not new_status:
                    new_status = 'bilinmiyor'
                self.db.set_device_status(device_name, new_status, last_user_email)
                return jsonify({
                    'success': True,
                    'device_name': device_name,
                    'status': new_status,
                    'last_user_email': last_user_email
                })

        @app.route('/api/status', methods=['GET'])
        def list_device_statuses():
            return jsonify({'statuses': self.db.list_device_statuses()})

        @app.route('/api/stats')
        @login_required
        def get_stats():
            return jsonify(self.db.get_stats_by_period(request.args.get('period', 'daily')))

        @app.route('/api/logs')
        @login_required
        def get_logs():
            return jsonify(self.db.get_logs(999999, request.args.get('offset', 0, type=int),
                request.args.get('date'), request.args.get('gmail')))

        @app.route('/api/devices')
        @login_required
        def get_devices(): return jsonify(self.db.get_device_summary())

        @app.route('/api/log/<int:log_id>')
        @login_required
        def get_log_detail(log_id):
            detail = self.db.get_log_detail(log_id)
            if detail: return jsonify(detail)
            return jsonify({'error': 'Bulunamadı'}), 404

        @app.route('/api/dashboard-summary')
        @login_required
        def get_dashboard_summary(): return jsonify(self.db.get_dashboard_summary())

        @app.route('/api/managed-devices', methods=['GET'])
        @login_required
        def get_managed_devices(): return jsonify(self.db.get_managed_devices())

        @app.route('/api/managed-devices', methods=['POST'])
        @login_required
        def add_managed_device():
            data = request.get_json()
            gmail = data.get('gmail'); auth = data.get('authorization')
            if not gmail or not auth:
                return jsonify({'success': False, 'message': 'Gmail ve Auth zorunlu'}), 400
            try:
                pp = int(data['proxy_port']) if data.get('proxy_port') else None
                adi = int(data['assigned_device_index']) if data.get('assigned_device_index') not in (None, '') else None
                did = self.db.add_managed_device(gmail, auth, data.get('proxy_ip'), pp,
                    data.get('user_agent'), data.get('proxy_username'),
                    data.get('proxy_password'), adi)
                return jsonify({'success': True, 'id': did})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/managed-devices/<int:device_id>', methods=['PUT'])
        @login_required
        def update_managed_device(device_id):
            data = request.get_json()
            gmail = data.get('gmail'); auth = data.get('authorization')
            if not gmail or not auth:
                return jsonify({'success': False, 'message': 'Gmail ve Auth zorunlu'}), 400
            try:
                pp = int(data['proxy_port']) if data.get('proxy_port') else None
                adi = int(data['assigned_device_index']) if data.get('assigned_device_index') not in (None, '') else None
                updated = self.db.update_managed_device(device_id, gmail, auth,
                    data.get('proxy_ip'), pp, data.get('user_agent'),
                    data.get('proxy_username'), data.get('proxy_password'), adi)
                if updated: return jsonify({'success': True})
                return jsonify({'success': False, 'message': 'Bulunamadı'}), 404
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/managed-devices/<int:device_id>', methods=['DELETE'])
        @login_required
        def delete_managed_device(device_id):
            try:
                if self.db.delete_managed_device(device_id):
                    return jsonify({'success': True})
                return jsonify({'success': False, 'message': 'Bulunamadı'}), 404
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/debug/device-distribution', methods=['GET'])
        @login_required
        def debug_device_distribution():
            try:
                return jsonify({'success': True, 'distribution': self.db.count_assigned_devices()})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/backup/export', methods=['GET'])
        @login_required
        def export_backup():
            try:
                return jsonify({'success': True, 'backup': self.db.get_backup_data()})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/backup/preview', methods=['POST'])
        @login_required
        def preview_backup():
            data = request.get_json() or {}
            backup = data.get('backup')
            if not backup: return jsonify({'success': False, 'message': 'Yedek yok'}), 400
            try:
                return jsonify({'success': True, 'sections': self.db.preview_backup(backup)})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

        @app.route('/api/backup/import', methods=['POST'])
        @login_required
        def import_backup():
            data = request.get_json() or {}
            backup = data.get('backup'); sections = data.get('sections', [])
            if not backup or not sections:
                return jsonify({'success': False, 'message': 'Eksik'}), 400
            try:
                return jsonify({'success': True, 'result': self.db.import_backup(backup, sections)})
            except Exception as e:
                return jsonify({'success': False, 'message': str(e)}), 500

    def run(self, host='0.0.0.0', port=5000, debug=False):
        self.app.run(host=host, port=port, debug=debug, use_reloader=False)


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

if __name__ == "__main__":
    try:
        db = DatabaseManager()
        bot = SpinCoinAutomation(db_manager=db)
        bot.run()
    except KeyboardInterrupt:
        print("\n\n⚠️ Kullanıcı tarafından durduruldu (Ctrl+C). Çıkılıyor...")
        try:
            subprocess.run(["adb", "disconnect"], capture_output=True, timeout=5)
        except Exception:
            pass
        # Temiz çıkış — traceback gösterme
        import sys
        sys.exit(0)
