# Hegel Control

**Français** | [English](README.en.md)

Application macOS de barre de menus permettant de piloter un amplificateur Hegel sur le réseau local via [`hegel-ip-client`](https://pypi.org/project/hegel-ip-client/) (port TCP `50001`).

**Modèles compatibles :** Hegel **H90**, **H95**, **H190**, **H190V** et **H390**.

<img src="docs/screenshot.jpg" width="420" alt="Hegel Control dans la barre de menus macOS" />

## Fonctionnalités

- **Barre de menus macOS (`Hegel Control.app`)** :
  - Affichage du volume (`0`–`99`) et de l'état muet (`🔇`) directement dans la barre de menus.
  - Contrôle via un curseur interactif, les actions `Volume +` / `Volume -`, la saisie directe (`Définir le volume…`) et `Mute`.
  - **Rafraîchissement périodique du volume toutes les 20 secondes** lorsque la connexion est active (en plus des mises à jour push de l'amplificateur).
  - **Radios favorites (UPnP/DLNA + annuaire Radio Browser)** : recherche directe dans la bibliothèque en ligne [Radio Browser](https://www.radio-browser.info/) (par nom, genre ou code pays) ou ajout manuel, suppression et lancement de stations sur le lecteur réseau Hegel (`SetAVTransportURI` / `Play` / `Stop`, avec résolution des playlists `.m3u` / `.pls`).
  - **Détection automatique de l'IP (Auto Discovery)** : recherche automatique via SSDP/UPnP (avec repli par sondage TCP sur le port `50001` du sous-réseau local) au démarrage si aucune IP n'est configurée, ou manuellement via `Configurer l'IP → Rechercher automatiquement…`.
  - **Multi-amplificateurs** : ajout de plusieurs couples nom / adresse IP, bascule rapide, suppression et historique sauvegardé dans `~/.hegel_control.json`.
  - **Interface multilingue** : détection automatique de la langue macOS et sélecteur dans le menu (Français, English, Español, Deutsch, Italiano, Svenska, Norsk, Polski, Nederlands).
- **API HTTP locale (`127.0.0.1:50002`)** :
  - Point d'entrée `GET http://127.0.0.1:50002/volume?level=<0-99>` pour automatiser le réglage du volume depuis macOS Raccourcis (Shortcuts), Spotlight ou des scripts.
- **Utilitaire en ligne de commande (`set_volume.py`)** :
  - Passe par l'API locale de l'application si elle est en cours d'exécution, ou se connecte directement à l'amplificateur configuré dans `~/.hegel_control.json` sinon.

## Fichiers du projet

- [`app.py`](app.py) — Application de barre de menus (`rumps` / AppKit), pont asyncio `HegelBridge` et serveur HTTP local.
- [`set_volume.py`](set_volume.py) — Script CLI pour fixer le volume (`set_volume.py <0-99>`).
- [`setup.py`](setup.py) — Configuration `py2app` pour générer `Hegel Control.app` (`LSUIElement: True`).
- [`requirements.txt`](requirements.txt) — Dépendances Python (`hegel-ip-client`, `rumps`).
- [`hegel_menubar.png`](hegel_menubar.png) & [`AppIcon.icns`](AppIcon.icns) — Icônes de barre de menus et d'application macOS.
- [`.github/workflows/build-macos.yml`](.github/workflows/build-macos.yml) — Compilation automatique du bundle macOS via GitHub Actions.

## Installation depuis GitHub Actions

1. Ouvrez l'onglet **Actions** du dépôt et sélectionnez la dernière exécution réussie de **Build macOS App**.
2. Téléchargez et décompressez l'artifact **`Hegel-Control-macOS`**.
3. Déplacez `Hegel Control.app` dans `/Applications`.
4. Si macOS Gatekeeper bloque le premier lancement (signature ad-hoc), faites clic droit → **Ouvrir** ou exécutez :
   ```bash
   xattr -cr "/Applications/Hegel Control.app"
   ```

## Compilation locale (macOS)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install "setuptools<80" wheel py2app
pip install -r requirements.txt
python setup.py py2app
```

L'application compilée est générée dans `dist/Hegel Control.app`.

## Utilisation en ligne de commande

```bash
python3 set_volume.py 35
```

Ou via l'API HTTP locale lorsque l'application est lancée :

```bash
curl "http://127.0.0.1:50002/volume?level=35"
```
