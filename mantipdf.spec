# -*- mode: python ; coding: utf-8 -*-
import os
import sys

block_cipher = None

# Determine the base path
base_path = os.getcwd()

# Set by the release workflow from the git tag
version = os.environ.get('MANTIPDF_VERSION', '0.0.0')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('resources', 'resources'),
        ('gui/icons', 'gui/icons'),
    ],
    hiddenimports=[
        'PyQt6.QtSvg',
        'PyQt6.QtPrintSupport',
        'fitz',
        'PIL',
        # Loaded dynamically, invisible to PyInstaller's analysis
        'langchain_community.vectorstores.faiss',
        'tiktoken_ext.openai_public',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MantiPDF',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='resources/icon.ico' if sys.platform == 'win32' else 'resources/icon.icns' if sys.platform == 'darwin' else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='MantiPDF',
)

# macOS app bundle
if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='MantiPDF.app',
        icon='resources/icon.icns',
        bundle_identifier='tr.gen.korkusuz.mantipdf',
        info_plist={
            'CFBundleName': 'MantiPDF',
            'CFBundleDisplayName': 'MantiPDF',
            'CFBundleGetInfoString': 'PDF Editor',
            'CFBundleIdentifier': 'tr.gen.korkusuz.mantipdf',
            'CFBundleVersion': version,
            'CFBundleShortVersionString': version,
            'NSHighResolutionCapable': True,
            'NSPrincipalClass': 'NSApplication',
            'NSAppleScriptEnabled': False,
            'CFBundleDocumentTypes': [
                {
                    'CFBundleTypeName': 'PDF Document',
                    'CFBundleTypeRole': 'Editor',
                    'LSHandlerRank': 'Alternate',
                    'CFBundleTypeExtensions': ['pdf'],
                    'CFBundleTypeIconFile': 'icon.icns',
                }
            ],
        },
    )
