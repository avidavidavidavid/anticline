; Inno Setup script for the Anticline Windows installer (2026-12-20).
;
; Build after PyInstaller (from the repo root):
;   uv run pyinstaller packaging/anticline.spec --noconfirm --distpath out/dist --workpath out/build
;   ISCC.exe /DAppVersion=0.1.0b1 packaging\anticline.iss
; The installer lands in out\dist\Anticline-<version>-setup-win64.exe.
;
; Installs per user by default (no admin prompt), with a choice to install for all
; users. Adds a Start-menu entry, an optional desktop shortcut, the .anticline file
; association and an uninstaller. Upgrades replace the previous version in place:
; AppId must never change. Research: docs/research/installer-and-signing.md.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

[Setup]
; Never change this AppId: Windows uses it to find and upgrade earlier installs.
AppId={{B4252B13-78A3-4C2F-AB79-C91F7EA6880F}
AppName=Anticline
AppVersion={#AppVersion}
AppVerName=Anticline {#AppVersion}
AppPublisher=Anticline contributors
AppPublisherURL=https://github.com/avidavidavidavid/anticline
AppSupportURL=https://github.com/avidavidavidavid/anticline/issues
AppUpdatesURL=https://github.com/avidavidavidavid/anticline/releases
DefaultDirName={autopf}\Anticline
DefaultGroupName=Anticline
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
LicenseFile=..\LICENSE
SetupIconFile=anticline.ico
UninstallDisplayIcon={app}\Anticline.exe
UninstallDisplayName=Anticline {#AppVersion}
WizardStyle=modern
OutputDir=..\out\dist
OutputBaseFilename=Anticline-{#AppVersion}-setup-win64
Compression=lzma2/normal
SolidCompression=yes
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "associate"; Description: "Open .anticline projects with Anticline"; GroupDescription: "File association:"

[Files]
Source: "..\out\dist\Anticline\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Anticline"; Filename: "{app}\Anticline.exe"
Name: "{group}\Uninstall Anticline"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Anticline"; Filename: "{app}\Anticline.exe"; Tasks: desktopicon

[Registry]
; HKA writes to the current user's classes for a per-user install, or the machine's
; for an all-users install. The "--" before "%1" makes sure a path is never read as
; an option (security review, 2026-12-20).
;
; for an all-users install. uninsdeletekey removes them again on uninstall.
Root: HKA; Subkey: "Software\Classes\.anticline"; ValueType: string; ValueName: ""; ValueData: "Anticline.Project"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: associate
Root: HKA; Subkey: "Software\Classes\Anticline.Project"; ValueType: string; ValueName: ""; ValueData: "Anticline project"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\Anticline.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\Anticline.exe,0"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\Anticline.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Anticline.exe"" -- ""%1"""; Tasks: associate

[Run]
Filename: "{app}\Anticline.exe"; Description: "{cm:LaunchProgram,Anticline}"; Flags: nowait postinstall skipifsilent
