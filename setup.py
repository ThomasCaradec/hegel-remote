"""py2app build script for Hegel Control."""
from setuptools import setup

APP = ["app.py"]
DATA_FILES = ["hegel_menubar.png"]
OPTIONS = {
    "argv_emulation": False,
    "iconfile": "AppIcon.icns",
    "plist": {
        "CFBundleName": "Hegel Control",
        "CFBundleDisplayName": "Hegel Control",
        "CFBundleIdentifier": "local.hegel.control",
        "CFBundleVersion": "1.0.0",
        "CFBundleShortVersionString": "1.0.0",
        "LSUIElement": True,
    },
    "packages": ["rumps", "hegel_ip_client"],
}

setup(
    name="Hegel Control",
    app=APP,
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
