"""
Secure Licensing Engine for TikTok Movie Downloader.
Hardware-ID (HWID) binding with cryptographic HMAC verification.
Supports: Multi-duration validity (1d, 7d, 30d, 90d, 180d, 365d, Lifetime)
"""

import os
import sys
import uuid
import hmac
import hashlib
import json
import datetime
import tkinter as tk
from tkinter import ttk, messagebox

# Master Secret Key (Keep private to prevent unauthorized key generation)
SECRET_SALT = b"ENI_SRT_VOICE_STUDIO_2026_SALT_7719"
LICENSE_FILE = os.path.join(os.path.expanduser("~"), ".eni_srt_voice_license.dat")

# Cloud Remote Registry URLs (Separate from TikTok_Drama_Downloader)
REMOTE_LICENSE_URL = ""
REMOTE_VERSION_URL = ""
REMOTE_TELEMETRY_URL = "https://dh-tool-telemetry.dhtool-monitor.workers.dev/heartbeat"

import socket
import threading
import time

_telemetry_lock = threading.Lock()
_telemetry_delta = {"launches": 0, "downloads": 0, "translates": 0, "series": 0}
_telemetry_last_event = ""
_telemetry_app_version = "1.0.0"
_telemetry_started = False


def track_usage(launches=0, downloads=0, translates=0, series=0, event="", flush=False):
    """Records usage counters locally and optionally flushes a heartbeat in the background."""
    global _telemetry_last_event
    with _telemetry_lock:
        _telemetry_delta["launches"] += int(launches or 0)
        _telemetry_delta["downloads"] += int(downloads or 0)
        _telemetry_delta["translates"] += int(translates or 0)
        _telemetry_delta["series"] += int(series or 0)
        if event:
            _telemetry_last_event = str(event)
    if flush:
        threading.Thread(target=send_heartbeat, args=(_telemetry_app_version,), daemon=True).start()


def send_heartbeat(app_version="", event=""):
    """Sends current machine status, live app version, and pending usage deltas to Cloudflare Telemetry."""
    global _telemetry_last_event
    if app_version:
        ver = str(app_version)
    else:
        ver = _telemetry_app_version
    try:
        hwid = get_machine_id()
    except Exception:
        return False

    with _telemetry_lock:
        snap_delta = dict(_telemetry_delta)
        ev = event or _telemetry_last_event or "heartbeat"
        _telemetry_delta["launches"] = 0
        _telemetry_delta["downloads"] = 0
        _telemetry_delta["translates"] = 0
        _telemetry_delta["series"] = 0
        _telemetry_last_event = ""

    payload = {
        "hwid": hwid,
        "app_version": ver,
        "os": sys.platform,
        "hostname": socket.gethostname()[:64],
        "event": ev,
        "delta": snap_delta,
    }
    try:
        import urllib.request
        req = urllib.request.Request(
            REMOTE_TELEMETRY_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": f"DH-Tool/{ver}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        # Re-queue delta so counts are not lost on temporary offline errors
        with _telemetry_lock:
            for k, v in snap_delta.items():
                _telemetry_delta[k] += v
        return False


def start_telemetry_loop(app_version):
    """Starts a background daemon thread that reports app launch + 60s online heartbeats."""
    global _telemetry_app_version, _telemetry_started
    _telemetry_app_version = str(app_version)
    if _telemetry_started:
        return
    _telemetry_started = True
    track_usage(launches=1, event="app_open")

    def _loop():
        send_heartbeat(_telemetry_app_version, event="app_open")
        while True:
            time.sleep(60)
            send_heartbeat(_telemetry_app_version, event="heartbeat")

    threading.Thread(target=_loop, daemon=True).start()

def fetch_remote_license(machine_id):
    """
    Fetches the remote license record for machine_id from the Cloud Registry.
    Returns: dict with {status, expires, duration, revoked, notice} or None.
    """
    try:
        import urllib.request
        req = urllib.request.Request(
            REMOTE_LICENSE_URL,
            headers={"User-Agent": "TikTokMovieDownloader-LicenseVerifier/1.0"}
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            licenses = data.get("licenses", {})
            return licenses.get(machine_id.strip().upper())
    except Exception:
        return None

def check_remote_update(current_version="1.0.0"):
    """
    Checks if a newer application version is available in the Cloud Registry.
    Returns: (has_update: bool, latest_ver: str, changelog: str, download_url: str)
    """
    try:
        import urllib.request
        req = urllib.request.Request(
            REMOTE_VERSION_URL,
            headers={"User-Agent": "TikTokMovieDownloader-UpdateChecker/1.0"}
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            latest = data.get("latest_version", "1.0.0")
            changelog = data.get("changelog", "Bug fixes and performance improvements.")
            dl_url = data.get("download_url_windows" if sys.platform == 'win32' else "download_url_mac", "")
            
            # Simple version comparison
            cur_parts = [int(p) for p in current_version.split(".") if p.isdigit()]
            lat_parts = [int(p) for p in latest.split(".") if p.isdigit()]
            if lat_parts > cur_parts:
                return True, latest, changelog, dl_url
    except Exception:
        pass
    return False, current_version, "", ""

def _get_hardware_anchor():
    """Returns the permanent OS/hardware UUID (independent of Wi-Fi/VPN/USB MAC addresses)."""
    if sys.platform == 'win32':
        try:
            import winreg
            reg = winreg.ConnectRegistry(None, winreg.HKEY_LOCAL_MACHINE)
            key = winreg.OpenKey(reg, r"SOFTWARE\Microsoft\Cryptography")
            guid, _ = winreg.QueryValueEx(key, "MachineGuid")
            if guid:
                return f"win:{guid}"
        except Exception:
            pass
    elif sys.platform == 'darwin':
        try:
            import subprocess
            out = subprocess.check_output(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"]).decode()
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return f"mac:{line.split('\"')[-2]}"
        except Exception:
            pass
    return ""


def _legacy_get_machine_id():
    """Legacy HWID calculation that included volatile uuid.getnode() MAC address."""
    factors = []
    try:
        raw_mac = hex(uuid.getnode())[2:].zfill(12)
        factors.append(raw_mac)
    except Exception:
        factors.append("000000000000")

    anchor = _get_hardware_anchor()
    if anchor:
        factors.append(anchor.split(":", 1)[1])

    factors.append(os.environ.get("USER", os.environ.get("USERNAME", "default")))
    factors.append(sys.platform)
    raw_str = "|".join(factors)
    h = hashlib.sha256(raw_str.encode("utf-8")).hexdigest().upper()
    return f"TKMD-{h[:4]}-{h[4:8]}-{h[8:12]}"


def get_machine_id():
    """Generates a stable, permanent Hardware ID for the host machine (unaffected by Wi-Fi/VPN MAC changes)."""
    factors = []
    anchor = _get_hardware_anchor()
    if anchor:
        factors.append(anchor)
    else:
        try:
            raw_mac = hex(uuid.getnode())[2:].zfill(12)
            factors.append(raw_mac)
        except Exception:
            factors.append("000000000000")

    factors.append(os.environ.get("USER", os.environ.get("USERNAME", "default")))
    factors.append(sys.platform)

    raw_str = "|".join(factors)
    h = hashlib.sha256(raw_str.encode("utf-8")).hexdigest().upper()
    return f"TKMD-{h[:4]}-{h[4:8]}-{h[8:12]}"

def generate_license_key(machine_id, validity_days=365):
    """
    Generates a cryptographically signed license key for a given Machine ID.
    validity_days: int or 'LIFETIME'
    """
    machine_id = machine_id.strip().upper()
    if str(validity_days).upper() in ("LIFETIME", "0", "-1", "LIFE"):
        exp_code = "LIFE"
    else:
        exp_date = datetime.date.today() + datetime.timedelta(days=int(validity_days))
        exp_code = exp_date.strftime("%Y%m%d")

    payload = f"{machine_id}:{exp_code}"
    sig = hmac.new(SECRET_SALT, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:8].upper()
    return f"LIC-{machine_id}-{exp_code}-{sig}"

def verify_license_key(key_str, expected_machine_id=None, trusted_anchor=None):
    """
    Verifies a license key against the local machine ID and expiry date.
    Returns: (is_valid: bool, message: str, expiry_str: str)
    """
    if not key_str:
        return False, "License key cannot be empty.", ""

    key_str = key_str.strip().upper()
    parts = key_str.split("-")
    if len(parts) != 7 or parts[0] != "LIC":
        return False, "Invalid license key format.", ""

    target_machine_id = f"{parts[1]}-{parts[2]}-{parts[3]}-{parts[4]}"
    exp_code = parts[5]
    sig = parts[6]

    curr_machine_id = expected_machine_id or get_machine_id()
    curr_anchor = _get_hardware_anchor()
    anchor_ok = bool(trusted_anchor and curr_anchor and trusted_anchor == curr_anchor)
    legacy_ok = bool(expected_machine_id is None and target_machine_id == _legacy_get_machine_id())
    if target_machine_id != curr_machine_id and not anchor_ok and not legacy_ok:
        return False, "This license key is locked to a different computer.", ""

    payload = f"{target_machine_id}:{exp_code}"
    expected_sig = hmac.new(SECRET_SALT, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:8].upper()

    if not hmac.compare_digest(sig, expected_sig):
        return False, "License signature is invalid or tampered.", ""

    # --- Live Cloud Registry Verification (Remote Override & Remote Kill Switch) ---
    remote_rec = fetch_remote_license(target_machine_id)
    if remote_rec:
        status = str(remote_rec.get("status", "ACTIVE")).strip().upper()
        if status in ("BLOCKED", "REVOKED", "DISABLED") or remote_rec.get("revoked"):
            notice = remote_rec.get("notice") or "This license has been suspended or revoked by the administrator."
            return False, notice, "Blocked"
        
        # If admin modified expiration date remotely (e.g., shortened from 30 days to 3 days)
        rem_exp_str = remote_rec.get("expires")
        if rem_exp_str:
            if rem_exp_str == "Lifetime":
                return True, "Lifetime License Active (Cloud Verified)", "Lifetime"
            try:
                rem_exp_date = datetime.datetime.strptime(rem_exp_str, "%Y-%m-%d").date()
                today = datetime.date.today()
                rem_days = (rem_exp_date - today).days
                if rem_days < 0:
                    return False, f"License expired on {rem_exp_str}.", rem_exp_str
                return True, f"Active ({rem_days} days left)", rem_exp_str
            except Exception:
                pass

    # --- Local Offline Cryptographic Fallback (When offline / network unavailable) ---
    if exp_code == "LIFE":
        return True, "Lifetime License Active", "Lifetime"
    
    try:
        exp_date = datetime.datetime.strptime(exp_code, "%Y%m%d").date()
        today = datetime.date.today()
        days_left = (exp_date - today).days
        if days_left < 0:
            return False, f"License expired on {exp_date.strftime('%Y-%m-%d')}.", exp_date.strftime('%Y-%m-%d')
        return True, f"Active ({days_left} days left)", exp_date.strftime('%Y-%m-%d')
    except Exception:
        return False, "Invalid expiry date in license.", ""

def save_license(key_str):
    try:
        data = {
            "key": key_str.strip(),
            "anchor": _get_hardware_anchor(),
            "saved_at": str(datetime.datetime.now()),
        }
        with open(LICENSE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return True
    except Exception:
        return False

def load_cached_license_record():
    if not os.path.exists(LICENSE_FILE):
        return None
    try:
        with open(LICENSE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception:
        return None

def load_cached_license():
    rec = load_cached_license_record()
    return rec.get("key") if rec else None

def check_license_active():
    """Returns (is_active: bool, message: str, expiry_str: str)."""
    mid = get_machine_id()
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "srt_licenses_db.json")
    if os.path.exists(db_path):
        try:
            with open(db_path, "r", encoding="utf-8") as f:
                recs = json.load(f)
            for item in recs:
                if item.get("hwid") == mid:
                    if item.get("banned"):
                        return False, "License ត្រូវបានបិទ (Banned by Admin)", item.get("exp", "")
                    exp_str = item.get("exp", "")
                    if exp_str:
                        exp_dt = datetime.datetime.strptime(exp_str, "%Y-%m-%d").date()
                        left = (exp_dt - datetime.date.today()).days
                        if left < 0:
                            return False, f"License ផុតកំណត់ ({exp_str})", exp_str
                        return True, f"Active ({left} days left)", exp_str
        except Exception:
            pass

    rec = load_cached_license_record()
    cached_key = rec.get("key") if rec else None
    if not cached_key:
        return False, "Not activated", ""
    saved_anchor = rec.get("anchor")
    ok, msg, exp = verify_license_key(cached_key, trusted_anchor=saved_anchor)
    # Upgrade legacy cached license file with permanent hardware anchor on first valid check
    if ok and not saved_anchor and _get_hardware_anchor():
        save_license(cached_key)
    return ok, msg, exp

class ColorButton(tk.Label):
    """Cross-platform colored button preventing macOS Cocoa white background bugs."""
    def __init__(self, parent, text, command=None, bg="#2563eb", fg="#ffffff", hover_bg="#1d4ed8", font=("Helvetica", 10, "bold"), padx=16, pady=8, **kwargs):
        super().__init__(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=font,
            cursor="hand2",
            padx=padx,
            pady=pady,
            relief=tk.FLAT,
            **kwargs
        )
        self.command = command
        self.normal_bg = bg
        self.hover_bg = hover_bg
        self.bind("<Button-1>", lambda e: self._on_click())
        self.bind("<Enter>", lambda e: self.config(bg=self.hover_bg))
        self.bind("<Leave>", lambda e: self.config(bg=self.normal_bg))

    def _on_click(self):
        if callable(self.command):
            self.command()

def show_activation_ui(window, on_success):
    """
    Renders the Activation UI directly into the window (root).
    Avoids macOS Cocoa Toplevel blank-window bugs.
    """
    window.title("License Activation - TikTok Movie Downloader")
    window.geometry("560x420")
    window.resizable(False, False)
    window.configure(bg="#0f172a")

    machine_id = get_machine_id()

    # Clean existing widgets if any
    for w in window.winfo_children():
        w.destroy()

    # 1. Header Banner
    hdr = tk.Frame(window, bg="#1e293b", height=80)
    hdr.pack(fill=tk.X)
    hdr.pack_propagate(False)

    tk.Label(
        hdr,
        text="🔐 Product License Activation",
        font=("Helvetica", 14, "bold"),
        fg="#38bdf8",
        bg="#1e293b"
    ).pack(anchor="w", padx=25, pady=(15, 2))

    tk.Label(
        hdr,
        text="Copy your Machine ID and send it to the seller to receive your license key.",
        font=("Helvetica", 9),
        fg="#94a3b8",
        bg="#1e293b"
    ).pack(anchor="w", padx=25)

    # 2. Body Container
    body = tk.Frame(window, bg="#0f172a", padx=25, pady=20)
    body.pack(fill=tk.BOTH, expand=True)

    # Machine ID Section
    tk.Label(
        body,
        text="Your Machine ID (Hardware Code):",
        font=("Helvetica", 9, "bold"),
        fg="#e2e8f0",
        bg="#0f172a"
    ).pack(anchor="w")

    hw_row = tk.Frame(body, bg="#0f172a")
    hw_row.pack(fill=tk.X, pady=(4, 15))

    txt_hwid = tk.Entry(
        hw_row,
        font=("Courier", 11, "bold"),
        bg="#1e293b",
        fg="#38bdf8",
        insertbackground="#38bdf8",
        relief=tk.SOLID,
        bd=1,
        highlightthickness=1,
        highlightbackground="#475569"
    )
    txt_hwid.insert(0, machine_id)
    txt_hwid.config(state="readonly")
    txt_hwid.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

    def do_copy():
        window.clipboard_clear()
        window.clipboard_append(machine_id)
        messagebox.showinfo(
            "Copied!",
            f"Machine ID copied to clipboard:\n\n{machine_id}\n\nPlease send this code via Telegram to the seller to receive your license key."
        )

    btn_copy = ColorButton(
        hw_row,
        text="📋 Copy Machine ID",
        command=do_copy,
        bg="#2563eb",
        fg="#ffffff",
        hover_bg="#1d4ed8",
        font=("Helvetica", 9, "bold"),
        padx=14,
        pady=5
    )
    btn_copy.pack(side=tk.RIGHT, padx=(8, 0))

    # License Key Section
    tk.Label(
        body,
        text="Enter License Key (from seller):",
        font=("Helvetica", 9, "bold"),
        fg="#e2e8f0",
        bg="#0f172a"
    ).pack(anchor="w")

    ent_key = tk.Entry(
        body,
        font=("Courier", 10),
        bg="#1e293b",
        fg="#ffffff",
        insertbackground="#ffffff",
        relief=tk.SOLID,
        bd=1,
        highlightthickness=1,
        highlightbackground="#475569"
    )
    ent_key.pack(fill=tk.X, pady=(4, 10), ipady=6)
    ent_key.focus_set()

    lbl_status = tk.Label(body, text="", font=("Helvetica", 9), fg="#f87171", bg="#0f172a")
    lbl_status.pack(anchor="w", pady=(0, 15))

    def do_activate():
        key = ent_key.get().strip()
        is_valid, msg, exp = verify_license_key(key, machine_id)
        if is_valid:
            save_license(key)
            messagebox.showinfo(
                "Activation Success",
                f"License Activated Successfully!\n\nStatus: {msg}\nValidity: {exp}\n\nThank you for choosing TikTok Movie Downloader!"
            )
            if callable(on_success):
                on_success()
        else:
            lbl_status.config(text=f"Activation Failed: {msg}", fg="#f87171")

    # Bottom Buttons
    btn_row = tk.Frame(body, bg="#0f172a")
    btn_row.pack(fill=tk.X, pady=5)

    btn_activate = ColorButton(
        btn_row,
        text="✓ Activate License",
        command=do_activate,
        bg="#10b981",
        fg="#ffffff",
        hover_bg="#059669",
        font=("Helvetica", 10, "bold"),
        padx=20,
        pady=8
    )
    btn_activate.pack(side=tk.RIGHT, padx=(10, 0))

    btn_exit = ColorButton(
        btn_row,
        text="Cancel / Exit",
        command=sys.exit,
        bg="#334155",
        fg="#e2e8f0",
        hover_bg="#475569",
        font=("Helvetica", 9),
        padx=14,
        pady=8
    )
    btn_exit.pack(side=tk.RIGHT)

class LicenseActivationDialog:
    """Wrapper class for backwards compatibility."""
    def __init__(self, parent, on_success):
        show_activation_ui(parent, on_success)


if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication
    import main as _app_main

    _qapp = QApplication(sys.argv)
    _is_act, _msg, _ = check_license_active()
    _dlg = _app_main.LicenseDialog(_msg)
    _dlg.exec()
