# 🚒 FIREPORT Dashboard (Raspberry Pi)

Informační tabule pro hasičské zbrojnice postavená na Raspberry Pi a Flasku. Systém přijímá informace o výjezdu z navázaného Telegram listeneru ([FireportTelegram](https://github.com/maximmat/FireportTelegram)), zobrazuje detaily události s odpočtem času do výjezdu, generuje dvě mapy pomocí API Mapy.cz a nabízí samostatný pohled pro kancelář i PINem chráněnou webovou administraci.

---

## ✨ Klíčové vlastnosti

* **Hlavní výjezdový dashboard (`/`):**
  * Velká, kontrastní typografie optimalizovaná pro TV obrazovku v garáži/šatně.
  * **Odpočet výjezdu (05:00):** Automaticky běží od času vyhlášení poplachu a mění barvu podle zbývajícího času (zelená → žlutá pod 60 s → blikající červená po překročení limitu do záporných hodnot).
  * **Klidový režim a watchdog stavy:** Zobrazuje digitální hodiny, aktuální stav systému (`PŘIPRAVEN`, `OFFLINE`, `MANUÁLNĚ VYPNUTO`, nebo `OFFLINE (CHYBA SPOJENÍ)`) a decentní **ČHMÚ panel** se stavem vybraného vodního toku (včetně grafu naměřené hladiny, modelové předpovědi a limitů SPA) a aktuálními výstrahami pro zvolené ORP.
* **Dvojitá mapa (Turistická – Mapy.cz Static Map API):**
  * **Horní:** Přehledová mapa příjezdových tras (`zoom=14`).
  * **Dolní:** Detailní mapa místa zásahu (`zoom=18`).
  * Obě mapy využívají podklad `outdoor` (turistický) pro dobrou čitelnost ulic i čísel popisných a obsahují fallback hlášku, pokud souřadnice nejsou k dispozici.
* **Pohled pro kancelář (`/kancelar`):**
  * Udržuje poplach zobrazený po dobu **10 minut (600 s)** od vyhlášení nezávisle na `ALARM_TIMEOUT`.
  * Zobrazuje **Čas vyhlášení** (`HH:MM`) vedle odpočtu **Do výjezdu**.
  * Obě mapy jsou klikací a otevírají interaktivní `mapy.cz/turisticka` v novém okně se špendlíkem přímo na souřadnicích události; v klidovém režimu jsou klikací i **vodní tok** (detail stanice na `hydro.chmi.cz`) a **výstrahy** (`vystrahy-cr.chmi.cz`).
* **PINem chráněná administrace (`/admin`, přihlášení `/login`):**
  * Živý přehled stavu Raspberry Pi (uptime, teplota CPU přes `vcgencmd`, využití RAM v % i GB), stavu připojení Telethon klienta a dostupnosti klíče Mapy.cz API (aktualizace každých 5 s přes `/admin/api/status`).
  * Živé logy obou služeb (`fireport-telegram.service` a `fireport_gui.service`) přímo z `journalctl`.
  * Správa `.env` konfigurace (`ALARM_TIMEOUT`, `MAPY_CZ_API_KEY`) a nastavení **ČHMÚ** (výběr vodního toku z živého číselníku hlásných profilů a výběr oblasti ORP pro výstrahy s okamžitým propsáním na obrazovky).
  * Přepínač **Poplachy ZAPNUTY / VYPNUTY**, tlačítko **Refresh displejů** (vzdálený reload všech otevřených obrazovek), formulář pro **Cvičný poplach** (včetně parsování `x`/`y` souřadnic z URL Mapy.cz), test konektivity (`ping api.mapy.cz`), restart služby `fireport-telegram.service` a vzdálený reboot Raspberry Pi.
* **Watchdog připojení Telegram klienta (`/set-status`, `/ping`):**
  * Sleduje pravidelné 60s pingy z `FireportTelegram`. Pokud nedorazí déle než 300 s (`TIMEOUT_OFFLINE`), dashboard automaticky přejde do stavu `OFFLINE`.

---

## 🛠 Požadavky

### Hardware
* Raspberry Pi 3B+ / 4 / 5
* Televize nebo monitor v garáži (pro hlavní dashboard `/`)
* Volitelně PC v síti (pro pohled `/kancelar` a `/admin`)

### Software
* Raspberry Pi OS
* Python 3
* Python balíčky: `flask`, `python-dotenv`
* Pro kiosk mód na RPi: `chromium-browser` (případně grafické prostředí / X server)
* Pro systémovou diagnostiku v `/admin`: `vcgencmd`, `systemd` (`journalctl`, `systemctl`)

---

## 📁 Struktura projektu

```text
/home/pi/FIREPORT_GUI/
├── server.py                      # Hlavní Flask backend, API a administrace
├── chmi_service.py                # Stahování a cacheování otevřených dat ČHMÚ (voda + výstrahy)
├── .env                           # Konfigurace a tajné klíče (viz .env.example)
└── templates/
    ├── index.html                 # Hlavní dashboard pro TV (/)
    ├── kancelar.html              # Rozšířený dashboard s prokliky map a ČHMÚ (/kancelar)
    ├── _chmi_idle_widget.html     # ČHMÚ widget pro klidový režim (graf vody + výstrahy)
    ├── admin.html                 # Webová administrace a diagnostika (/admin)
    └── login.html                 # Přihlášení pomocí PINu (/login)
```

---

## 🚀 Instalace a nastavení

### 1. Příprava složky a závislostí

```bash
mkdir -p /home/pi/FIREPORT_GUI
cd /home/pi/FIREPORT_GUI
pip3 install flask python-dotenv
```

*(Případně lze `flask` a `python-dotenv` nainstalovat systémově přes `apt`: `sudo apt-get install python3-flask python3-dotenv`.)*

### 2. Konfigurace `.env`

Zkopírujte `.env.example` do `.env` a vyplňte vlastní hodnoty:

```bash
cp .env.example .env
nano .env
```

Proměnné v `.env`:
* `MAPY_CZ_API_KEY` – API klíč z portálu [Mapy.cz Developer](https://developer.mapy.com/) pro Static Map API.
* `ALARM_TIMEOUT` – doba zobrazení poplachu na `/` v sekundách (výchozí `120`).
* `FLASK_SECRET_KEY` – tajný klíč Flasku pro podepisování session cookies (doporučeno změnit na vlastní náhodný řetězec).
* `ADMIN_PIN` – PIN pro vstup do `/admin` (výchozí hodnota v kódu je `150`).
* `CHMI_HYDRO_ENABLED`, `CHMI_HYDRO_DBC` – zapnutí stavu vody a kód hlásného profilu ČHMÚ (např. `320000` – Lužická Nisa, Hrádek nad Nisou; nevyžaduje API klíč).
* `CHMI_ALERTS_ENABLED`, `CHMI_ORP_CODE`, `CHMI_ORP_NAME` – zapnutí výstrah ČHMÚ, CISORP kód oblasti (např. `5105` – ORP Liberec) a zobrazovaný název.

---

## ⚙️ Automatické spouštění (Systemd a Kiosk mód)

### 1. Systemd služba pro Backend (`fireport_gui.service`)

Vytvořte soubor `/etc/systemd/system/fireport_gui.service`:

```ini
[Unit]
Description=Fireport Backend Server
After=network.target

[Service]
User=pi
WorkingDirectory=/home/pi
ExecStart=/usr/bin/python3 /home/pi/FIREPORT_GUI/server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Povolte a spusťte službu:

```bash
sudo systemctl daemon-reload
sudo systemctl enable fireport_gui.service
sudo systemctl start fireport_gui.service
```

*(Pokud chcete v administraci používat tlačítka **Restartovat službu** a **Reboot systému**, musí mít uživatel `pi` povolené spuštění `sudo systemctl restart fireport-telegram.service` a `sudo reboot` bez hesla v `/etc/sudoers`.)*

### 2. Autostart prohlížeče (Kiosk mód na TV)

Upravte autostart grafického prostředí (cesta se může lišit podle verze OS, např. `/etc/xdg/lxsession/LXDE-pi/autostart` nebo konfigurace Wayfire/Labwc):

```bash
@xset s off
@xset -dpms
@xset s noblank
@chromium-browser --noerrdialogs --disable-infobars --kiosk http://localhost:5000
```

---

## 🌐 Přehled endpointů

| Metoda | Cesta | Popis |
| :--- | :--- | :--- |
| `GET` | `/` | Hlavní dashboard pro TV (`index.html`) |
| `GET` | `/kancelar` | Dashboard pro PC s 10min výdrží a klikacími mapami (`kancelar.html`) |
| `GET, POST` | `/login` | Přihlášení do administrace pomocí `ADMIN_PIN` |
| `GET` | `/logout` | Odhlášení z administrace |
| `GET` | `/admin` | Administrační panel (vyžaduje přihlášení) |
| `GET` | `/admin/api/status` | JSON API pro živou aktualizaci metrik a logů v administraci |
| `POST` | `/admin/config` | Uložení `MAPY_CZ_API_KEY` a `ALARM_TIMEOUT` do `.env` |
| `POST` | `/admin/chmi_config` | Uložení nastavení ČHMÚ (stanice, ORP) do `.env` a refresh cache |
| `GET` | `/admin/api/chmi_stations` | Živý číselník hlásných profilů ČHMÚ pro výběr v administraci |
| `POST` | `/admin/refresh_displays` | Vynucený reload všech otevřených dashboardů (`/` a `/kancelar`) |
| `POST` | `/admin/toggle_alarms` | Zapnutí/vypnutí zobrazování poplachů na dashboardech |
| `POST` | `/admin/test_poplach` | Vyhlášení cvičného poplachu z formuláře |
| `POST` | `/admin/test_connection` | Ping test (`api.mapy.cz`) do logu služby |
| `POST` | `/admin/restart_service` | Restart `fireport-telegram.service` |
| `POST` | `/admin/reboot_pi` | Reboot Raspberry Pi |
| `GET` | `/api/chmi` | Aktuální kešovaná data ČHMÚ (stav vody, graf, předpověď, výstrahy) |
| `POST` | `/novy-vyjezd` | Příjem nového poplachu z Telegram listeneru |
| `POST` | `/set-status` | Nastavení stavu `offline` (`{"offline": true\|false}`) |
| `POST` | `/ping` | Watchdog heartbeat od Telegram listeneru |
| `GET` | `/status` | Aktuální JSON stav poplachu a watchdoga |

---

## 📡 Integrace dat (FireportTelegram)

Telegram listener posílá data o novém výjezdu požadavkem `POST http://<ip-rpi>:5000/novy-vyjezd` v JSON formátu:

```json
{
  "fireport": "poplach",
  "kategorie": "POŽÁR, LESNÍ POROST",
  "lokace": "Hrádek nad Nisou, U Koupaliště",
  "dopres": "Hoří tráva 50x50m | Oznamovatel na místě",
  "tech": "CAS 20, CAS 30",
  "gps_lat": "50.853561",
  "gps_lon": "14.826439"
}
```

Pravidelný watchdog posílá každých 60 s `POST /ping` a při startu či pádu klienta volá `POST /set-status` s tělem `{"offline": false}` nebo `{"offline": true}`.

---

## 🙌 Poděkování (a stížnosti)

Speciální „poděkování“ patří **Matymu**.

Děkuji mu za jeho neutuchající proud „geniálních nápadů“ a vět začínajících slovy *„Hele a nešlo by tam ještě...“*. Díky jeho kreativitě se projekt, který mohl být hotový za pár desítek minut, protáhl na několik hodin ladění detailů, překopávání map a řešení pixelů.

Maty, bez tebe by to bylo hotové dřív a já bych se vyspal. Ale aspoň to teď vypadá k světu. Díky (asi).

---

## 👨‍💻 Autor

**Maxim Matouš**
* Web: [maxim-matous.cz](https://maxim-matous.cz/)
* GitHub: [@maximmat](https://github.com/maximmat)

