<div align="center">

<img src="docs/assets/img/screenshots/app-icon.png" width="112" alt="Orbit">

# Orbit

**GitHub, at full speed.** A free, open-source GitHub accelerator,<br>
a little star-spirit robot living on your desktop, and a set of calm focus tools.

[![Version](https://img.shields.io/badge/version-0.1.6-5B6CF9?style=flat-square)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-GPL--3.0-8C94FF?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-FF7AD9?style=flat-square)](#download)
[![Python](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)](v0.1.6/requirements.txt)

English · [中文](README.md) · [Website](docs/index.html) · [Changelog](CHANGELOG.md) · [Docs](docs/docs.html)

<img src="docs/assets/img/hero.png" width="780" alt="Orbit hero artwork">

</div>

---

## What is Orbit?

**Orbit** is a desktop app that makes GitHub faster — and makes the wait a little more fun with an original **star-spirit robot** desktop pet, an achievement badge wall, and five focus tools.

Its interface is modelled after **macOS System Settings**: a frameless rounded window, traffic-light buttons, a frosted sidebar, and a star blue-violet accent (`#5B6CF9 → #8C94FF`), following the system between light and dark themes. **Simple, clear, beautiful, never bloated** — the whole app is just five pages.

> This project is a **from-scratch rewrite** (Python 3.13 + PySide6) of the original `ghx v2.1.1` accelerator — not a fork. All code, artwork and copy are original; only the core feature ideas were kept.

---

## Highlights

| | |
| --- | --- |
| 🚀 **Five acceleration modes** | hosts, DNS, PAC, system proxy and local forward proxy, plus Auto that decides from privileges and certificate trust |
| 🌐 **Smart line switching** | Auto-discovers GitHub CDN nodes, scores them with TCP + TLS probes, cools down failures and switches to the fastest healthy line; when no line meets the latency target it falls back to the best slower working line, and asset / avatar hosts may borrow a shared line |
| 🔐 **Safe fallback** | Without a trusted root certificate Orbit only tunnels raw TCP (no HTTPS decryption); with trust it enables full acceleration |
| 🧹 **Self-healing** | Stopping, quitting, or launching again after a crash restores hosts / PAC / system proxy / DNS |
| 🩺 **Checkup & diagnosis** | One click audits leftover system settings, certificates, line authenticity (strict certificate-domain + HTTP check) and end-to-end reachability; repairs leftovers and exports a diagnostic bundle |
| 👾 **Star-spirit pet** | An original vector robot drawn purely by code; transparent, always on top, never steals focus; expressions follow state; click, drag, right-click |
| 🏆 **Achievements** | A four-tier badge wall (bronze / silver / gold / diamond) plus hidden achievements, fully data-driven and celebrated on unlock; only the unlocked count is shown |
| ⏱ **Five focus tools** | Pomodoro, stopwatch, countdown, world clock (five cities) and alarms — chimes are synthesised at runtime |
| 💻 **Three platforms** | Windows fully tested (installer + portable), macOS / Linux adapted with build scripts; GitHub Actions builds all three |
| 🔌 **Local API** | `127.0.0.1:38458` with bearer-token auth for scripts, widgets and shortcuts |

---

## Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/dashboard-light.png" alt="Home · light"><br><sub>Home — one big button for everything</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/dashboard-dark.png" alt="Home · dark"><br><sub>Home · dark — follows the system</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/lines-light.png" alt="Lines"><br><sub>Lines — probe, score, toggle each line</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/achievements-light.png" alt="Achievements"><br><sub>Achievements — badge wall and progress</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/tools-pomodoro-light.png" alt="Pomodoro"><br><sub>Tools — Pomodoro</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/tools-clock-dark.png" alt="Clock"><br><sub>Tools · dark — world clock</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/assets/img/screenshots/settings-light.png" alt="Settings"><br><sub>Settings — macOS System Settings style</sub></td>
    <td align="center"><img src="docs/assets/img/screenshots/pet-light.png" alt="Star-spirit pet"><br><sub>The star-spirit robot — original pet</sub></td>
  </tr>
</table>

More screenshots and feature details live on the website: [docs/index.html](docs/index.html).

---

## Download

### Windows 10 / 11 x64 installer

- Installer (~**29 MB**, per-user install, desktop icon and uninstall entry included):
  **`Orbit-Setup-0.1.6-x64.exe`**
- Releases page: <https://github.com/ANIMfefvv/orbit/releases>
- The local build lands in `v0.1.6/build/dist-installer/Orbit-Setup-0.1.6-x64.exe` (not committed; distributed via Releases).

### macOS / Linux

Build scripts are included (macOS `.zip/.app`, Linux `.tar.gz` with a desktop launcher). Pushing a `v*` tag also makes GitHub Actions build and publish all three platforms to Releases.

---

## Run from source

Requires **Python 3.11+** (3.13 recommended) and Git.

```bash
git clone https://github.com/ANIMfefvv/orbit.git
cd orbit/v0.1.6

python -m venv .venv
# Windows
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
# macOS / Linux
# .venv/bin/python -m pip install -r requirements.txt && .venv/bin/python run.py
```

Options:

```bash
python run.py            # normal launch with the main window
python run.py --hidden   # tray + pet only (this is how autostart runs it)
python -m orbit.core.selftest --online   # online self-test: DNS / probing / certificate / proxy
```

---

## Building

| Platform | Command | Output |
| --- | --- | --- |
| Windows | `powershell v0.1.6/build/build_windows.ps1` | `Orbit-Setup-0.1.6-x64.exe` + `dist/Orbit/Orbit.exe` |
| macOS | `bash v0.1.6/build/build_macos.sh` | `orbit-0.1.6-macos-<arch>.zip` |
| Linux | `bash v0.1.6/build/build_linux.sh` | `orbit-0.1.6-linux-<arch>.tar.gz` |

Windows building needs [Inno Setup 6](https://jrsoftware.org/isinfo.php) (located automatically). Install dev dependencies first: `pip install -r requirements-dev.txt`.

---

## Repository layout

```text
orbit/
├── README.md / README.en.md      # Chinese & English readmes
├── LICENSE                       # GPL-3.0
├── CHANGELOG.md                  # Release notes
├── .github/workflows/build.yml   # Test + build all platforms + release
├── docs/                         # Apple-style bilingual website (GitHub Pages)
│   ├── index.html  features.html  download.html  changelog.html  docs.html
│   └── assets/{css,js,img}
└── v0.1.6/                       # One folder per release
    ├── run.py                    # Entry point
    ├── requirements.txt / requirements-dev.txt
    ├── orbit/
    │   ├── app.py                # Wiring: engine / API / achievements / theme / tray / pet
    │   ├── core/                 # UI-free core: engine, lines, certificates, system config, achievements, API, self-test
    │   └── ui/                   # PySide6 UI: main window, pages, pet, tray, theme, sound
    └── build/                    # PyInstaller spec, Inno Setup script, build scripts, icon generator
```

---

## Local API cheat sheet

Enable it and copy the token in Settings → Advanced · Local API. Every request carries `Authorization: Bearer <token>`:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/status` | Acceleration state, mode, active line, traffic stats |
| POST | `/start` · `/stop` | Start / stop acceleration |
| GET | `/lines` | Line list with probe results |
| GET | `/achievements` | Achievement metrics and unlocks |
| GET | `/pet` | Pet state and speech |
| WS | `/events` | Event stream |

---

## Docs & website

- Website (GitHub Pages → `docs/`): `https://animfefvv.github.io/orbit/` (once Pages is enabled)
- User guide: [docs/docs.html](docs/docs.html)
- Changelog: [CHANGELOG.md](CHANGELOG.md)

---

## Contributing

Issues and pull requests are welcome! Please read [CONTRIBUTING](.github/CONTRIBUTING.md) and pick the matching issue template first. Please do not file public issues for security problems.

---

## License

[GPL-3.0](LICENSE) © 2026 ANIM

Orbit is not affiliated with GitHub, Inc.