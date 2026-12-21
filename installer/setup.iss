; Build: ISCC.exe /DAppVersion=1.0.0 installer\setup.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "JalaliTaskbarClock"
#define AppExe AppName + ".exe"

[Setup]
AppId={{8C1437FE-FCD8-4267-89F8-C67CB66FE4BC}
AppName=Jalali Taskbar Clock
AppVersion={#AppVersion}
AppPublisher=Alireza Hosseinzadeh
AppPublisherURL=https://github.com/alireza-turk-oglan/Windows-Clock-Widget-App
AppSupportURL=https://github.com/alireza-turk-oglan/Windows-Clock-Widget-App/issues
AppUpdatesURL=https://github.com/alireza-turk-oglan/Windows-Clock-Widget-App/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex={#AppName}_Mutex
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=..\release
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
Compression=lzma2/ultra64
LZMAUseSeparateProcess=yes
SolidCompression=yes
WizardStyle=modern
#ifexist "..\icon.ico"
SetupIconFile=..\icon.ico
#endif

[Tasks]
Name: "autostart"; Description: "Start with Windows"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Jalali Taskbar Clock"; Filename: "{app}\{#AppExe}"

[Registry]
; Same value the app's "start with Windows" option uses; removed on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"""; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch Jalali Taskbar Clock"; Flags: nowait postinstall skipifsilent
