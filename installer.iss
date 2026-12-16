; ============================================================================
;  NobuTelegramUploader  -  Inno Setup script
;  Nobuscimmia / artianova
;
;  Compila con Inno Setup Compiler (ISCC.exe):
;      ISCC.exe installer.iss
;  Prerequisito: aver gia' eseguito PyInstaller (cartella dist\NobuTelegramUploader)
; ============================================================================

#define MyAppName "NobuTelegramUploader"
#define MyAppVersion "3.0.0"
#define MyAppPublisher "Nobuscimmia / artianova"
#define MyAppURL "https://artianova.gumroad.com"
#define MyAppExeName "NobuTelegramUploader.exe"

[Setup]
; GUID valido e stabile: NON cambiarlo piu', e' l'identita' del programma
; usata da Windows per aggiornare/disinstallare l'installazione esistente.
AppId={{A7F2C1E4-9B3D-4E8A-B6F1-7C0D5E921A44}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Installazione per-utente (niente UAC). Per all-users metti "admin".
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=NobuTelegramUploader_Setup_v{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
; SetupIconFile=icon.ico
; UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; tutta la cartella prodotta da PyInstaller (modalita' --onedir / COLLECT)
Source: "dist\NobuTelegramUploader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; eventuali file extra
; Source: "README.txt"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; il file di config/sessione resta nel profilo utente: NON lo cancelliamo
; cosi' un reinstall mantiene il login. Per rimuoverlo decommenta:
; Type: files; Name: "{userprofile}\.nobu_tg_uploader.json"
