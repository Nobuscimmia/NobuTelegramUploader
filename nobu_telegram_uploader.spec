# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec  -  NobuTelegramUploader
# Build:  pyinstaller nobu_telegram_uploader.spec --clean --noconfirm

block_cipher = None

a = Analysis(
    ['nobu_telegram_uploader.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'telethon',
        'telethon.sessions',
        'telethon.tl.types',
        'telethon.network',
        # rsa/crypto usati da Telethon
        'rsa',
        'pyaes',
        # dipendenze opzionali v2 (drag&drop e cifratura config)
        'tkinterdnd2',
        'cryptography',
        'cryptography.fernet',
        'send2trash',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'numpy', 'scipy', 'pandas', 'PIL',
        'pytest', 'pip', 'setuptools',
    ],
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
    name='NobuTelegramUploader',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,                 # niente finestra console (GUI app)
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico' if __import__('os').path.exists('icon.ico') else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='NobuTelegramUploader',
)
