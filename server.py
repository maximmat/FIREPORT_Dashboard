import os
from dotenv import load_dotenv, set_key
import subprocess
import time
from flask import Flask, render_template, jsonify, request, redirect, url_for, session
from urllib.parse import urlparse, parse_qs
import logging


load_dotenv()

app = Flask(__name__)

log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

app.secret_key = os.getenv("FLASK_SECRET_KEY", "tajny-klic-fireport-dashboard")
ADMIN_PIN = os.getenv("ADMIN_PIN", "150")

# --- KONFIGURACE ---
TIMEOUT_SEKUND = int(os.getenv("ALARM_TIMEOUT", 120))
TIMEOUT_OFFLINE = 300

ENV_PATH = os.path.join(os.path.dirname(__file__), '.env')
MAPY_CZ_API_KEY = os.getenv("MAPY_CZ_API_KEY")

if not MAPY_CZ_API_KEY:
	print("VAROVÁNÍ: MAPY_CZ_API_KEY není nastaven v .env souboru!")

stav = {
	"aktivni": False,
	"offline": True,
	"last_update": 0,
	"last_ping": 0,
	"typ": "",
	"adresa": "",
	"popis": "",
	"technika": "",
	"mapa_overview": "", # URL pro horní mapu
	"mapa_detail": "",    # URL pro spodní mapu
	"zobrazovat_poplachy": True
}

def get_sys_info():
	try:
		uptime = subprocess.getoutput("uptime -p").replace("up ", "")
		temp = subprocess.getoutput("vcgencmd measure_temp").replace("temp=", "").replace("'C", "")
		
		# Získání využití RAM pomocí 'free -m'
		free_output = subprocess.getoutput("free -m")
		lines = free_output.split('\n')
		if len(lines) > 1:
			mem_info = lines[1].split()
			total_ram = int(mem_info[1])
			used_ram = int(mem_info[2])
			
			# Výpočet procent
			ram_usage = round((used_ram / total_ram) * 100, 1)
			
			# Výpočet absolutních hodnot v GB
			used_gb = used_ram / 1024
			total_gb = total_ram / 1024
			ram_text = f"{used_gb:.2f} GB / {total_gb:.2f} GB"
		else:
			ram_usage = "N/A"
			ram_text = "N/A"

	except Exception:
		uptime, temp, ram_usage, ram_text = "N/A", "N/A", "N/A", "N/A"
		
	return {
		"uptime": uptime,
		"cpu_temp": temp,
		"ram_usage": ram_usage,
		"ram_text": ram_text, # Nový klíč předávaný do šablony
		"telethon_connected": not stav["offline"],
		"maps_api_ok": bool(os.getenv("MAPY_CZ_API_KEY"))
	}

def get_logs_telegram():
	try:
		return subprocess.check_output(
			['journalctl', '-u', 'fireport-telegram.service', '-n', '50', '--no-pager'],
			text=True
		)
	except subprocess.CalledProcessError:
		return "Nelze načíst logy."
	except FileNotFoundError:
		return "Příkaz journalctl neexistuje."

def get_logs_gui():
	try:
		return subprocess.check_output(
			['journalctl', '-u', 'fireport_gui.service', '-n', '50', '--no-pager'],
			text=True
		)
	except subprocess.CalledProcessError:
		return "Nelze načíst logy."
	except FileNotFoundError:
		return "Příkaz journalctl neexistuje."

@app.route('/')
def index():
	return render_template('index.html')

@app.before_request
def check_auth():
	if request.path.startswith('/admin') and not session.get('logged_in'):
		return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
	error = None
	if request.method == 'POST':
		zadani_pin = request.form.get('pin')
		if zadani_pin == ADMIN_PIN:
			session['logged_in'] = True
			return redirect(url_for('admin'))
		else:
			error = "Neplatný PIN"
			
	return render_template('login.html', error=error)

@app.route('/logout')
def logout():
	session.pop('logged_in', None)
	return redirect(url_for('index'))

@app.route('/admin')
def admin():
	env_data = {
		"mapy_api_key": os.getenv("MAPY_CZ_API_KEY"),
	}

	config_data = {
		"alarm_timeout": TIMEOUT_SEKUND
	}

	return render_template(
		'admin.html',
		sys_info=get_sys_info(),
		env=env_data,
		config=config_data,
		logs_telegram=get_logs_telegram(),
		logs_gui=get_logs_gui(),
		zobrazovat_poplachy=stav["zobrazovat_poplachy"]
	)

@app.route('/admin/api/status')
def admin_api_status():
	if not session.get('logged_in'):
		return jsonify({"error": "Neautorizováno"}), 401
	
	return jsonify({
		"sys_info": get_sys_info(),
		"logs_telegram": get_logs_telegram(),
		"logs_gui": get_logs_gui()
	})

@app.route('/admin/toggle_alarms', methods=['POST'])
def toggle_alarms():
	global stav
	stav["zobrazovat_poplachy"] = not stav["zobrazovat_poplachy"]
	return redirect(url_for('admin'))

@app.route('/admin/config', methods=['POST'])
def save_config():
	global TIMEOUT_SEKUND

	set_key(ENV_PATH, "MAPY_CZ_API_KEY", request.form.get("mapy_api_key", ""))

	novy_timeout = request.form.get("alarm_timeout", "120")
	set_key(ENV_PATH, "ALARM_TIMEOUT", novy_timeout)

	try:
		TIMEOUT_SEKUND = int(novy_timeout)
	except ValueError:
		pass

	load_dotenv(override=True)

	return redirect(url_for('admin'))

@app.route('/admin/test_poplach', methods=['POST'])
def test_poplach():
	global stav

	url_vstup = request.form.get('mapa_url', '')
	current_api_key = os.getenv("MAPY_CZ_API_KEY")
	
	url_overview = ""
	url_detail = ""
	lat = ""
	lon = ""

	if url_vstup and current_api_key:
		try:
			# Rozložení URL na komponenty
			parsed_url = urlparse(url_vstup)
			# Extrakce parametrů za otazníkem (např. x=...&y=...) do slovníku
			query_params = parse_qs(parsed_url.query)
			
			if 'x' in query_params and 'y' in query_params:
				lon = query_params['x'][0] # Zeměpisná délka
				lat = query_params['y'][0] # Zeměpisná šířka
				
				# Sestavení validních odkazů pro Static Map API
				url_overview = (
					f"https://api.mapy.cz/v1/static/map"
					f"?apikey={current_api_key}"
					f"&lon={lon}&lat={lat}"
					f"&zoom=14"
					f"&width=800&height=500"
					f"&mapset=outdoor"
					f"&markers=color:red;size:normal;{lon},{lat}"
				)
				
				url_detail = (
					f"https://api.mapy.cz/v1/static/map"
					f"?apikey={current_api_key}"
					f"&lon={lon}&lat={lat}"
					f"&zoom=18"
					f"&width=800&height=500"
					f"&mapset=outdoor"
					f"&markers=color:red;size:normal;{lon},{lat}"
				)
		except Exception as e:
			print(f"Chyba při parsování zadané URL mapy: {e}")

	stav.update({
		"aktivni": True,
		"last_update": time.time(),
		"typ": request.form.get('typ', 'TEST'),
		"adresa": request.form.get('adresa', 'Testovací adresa'),
		"popis": request.form.get('popis', ''),
		"technika": request.form.get('technika', 'TEST'),
		"mapa_overview": url_overview,
		"mapa_detail": url_detail,
		"lat": lat,
		"lon": lon
	})

	return redirect(url_for('admin'))


@app.route('/admin/restart_service', methods=['POST'])
def restart_service():
	try:
		subprocess.Popen(['sudo', 'systemctl', 'restart', 'fireport-telegram.service'])
	except Exception as e:
		print(f"Chyba při restartu služby: {e}")
	return redirect(url_for('admin'))

@app.route('/admin/reboot_pi', methods=['POST'])
def reboot_pi():
	try:
		subprocess.Popen(['sudo', 'reboot'])
	except Exception as e:
		print(f"Chyba při rebootu: {e}")
	return redirect(url_for('admin'))

@app.route('/admin/test_connection', methods=['POST'])
def test_connection():
	print("--- ZAHÁJEN TEST SÍTĚ (PING api.mapy.cz) ---")
	try:
		result = subprocess.run(
			['ping', '-c', '3', '-W', '2', 'api.mapy.cz'], 
			capture_output=True, 
			text=True
		)
		
		if result.returncode == 0:
			print("VÝSLEDEK: OK")
			for line in result.stdout.split('\n'):
				if 'rtt' in line or 'packet loss' in line:
					print(line)
		else:
			print("VÝSLEDEK: SELHALO")
			print("Zkontrolujte připojení Raspberry Pi k internetu.")
			
	except Exception as e:
		print(f"CHYBA PŘI VYKONÁVÁNÍ PŘÍKAZU: {e}")
		
	print("--- KONEC TESTU SÍTĚ ---")
	
	return redirect(url_for('admin'))


@app.route('/novy-vyjezd', methods=['POST'])
def trigger_alarm():
	data = request.json
	if not data: return jsonify({"status": "error"}), 400

	lat = data.get('gps_lat', '')
	lon = data.get('gps_lon', '')
	kategorie = data.get('kategorie', '')

	url_overview = ""
	url_detail = ""
	
	if lat and lon: 
		# 1. HORNÍ MAPA
		url_overview = (
			f"https://api.mapy.cz/v1/static/map"
			f"?apikey={MAPY_CZ_API_KEY}"
			f"&lon={lon}&lat={lat}"
			f"&zoom=14"
			f"&width=800&height=500"
			f"&mapset=outdoor"
			f"&markers=color:red;size:normal;{lon},{lat}"
		)

		# 2. SPODNÍ MAPA
		url_detail = (
			f"https://api.mapy.cz/v1/static/map"
			f"?apikey={MAPY_CZ_API_KEY}"
			f"&lon={lon}&lat={lat}"
			f"&zoom=18"
			f"&width=800&height=500"
			f"&mapset=outdoor"
			f"&markers=color:red;size:normal;{lon},{lat}"
		)
		

	global stav
	stav.update({
		"aktivni": True,
		"last_update": time.time(),
		"typ": kategorie,
		"adresa": data.get('lokace', ''),
		"popis": data.get('dopres', ''),
		"technika": data.get('tech', ''),
		"mapa_overview": url_overview,
		"mapa_detail": url_detail,
		"lat": lat,
		"lon": lon
	})

	return jsonify({"status": "success"})

@app.route('/set-status', methods=['POST'])
def set_status():
	global stav
	data = request.json
	if not data: return jsonify({"status": "error"}), 400

	stav["offline"] = data.get("offline", True)
	
	if not stav["offline"]:
		stav["last_ping"] = time.time()

	return jsonify({"status": "success", "offline_state": stav["offline"]})

@app.route('/ping', methods=['POST'])
def ping():
	global stav
	stav["last_ping"] = time.time()

	if stav["offline"]:
		stav["offline"] = False

	return jsonify({"status": "success"})

@app.route('/status')
def get_status():
	global stav
	akt_cas = time.time()

	if stav["aktivni"] and (time.time() - stav["last_update"] > TIMEOUT_SEKUND):
		stav["aktivni"] = False

	if not stav["offline"] and (akt_cas - stav["last_ping"] > TIMEOUT_OFFLINE):
		stav["offline"] = True

	return jsonify(stav)

@app.route('/kancelar')
def kancelar():
	return render_template('kancelar.html')

if __name__ == '__main__':
	app.run(host='0.0.0.0', port=5000)
