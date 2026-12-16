#define Version GetFileVersion("..\dist\Orbit\Orbit.exe")
[Setup]
AppId=Orbit.Pop.Desktop
AppName=Orbit
AppVersion={#Version}
AppPublisher=Orbit
DefaultDirName={localappdata}\Programs\Orbit
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableWelcomePage=no
DisableDirPage=no
LicenseFile=..\LICENSE
SetupIconFile=..\build\Orbit.ico
UninstallDisplayIcon={app}\Orbit.exe
OutputDir=..\dist
OutputBaseFilename=Orbit-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion={#Version}
RestartApplications=no
[Tasks]
Name: "desktop"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start Orbit in the tray when I sign in"; Flags: unchecked
[Files]
Source: "..\dist\Orbit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\Orbit"; Filename: "{app}\Orbit.exe"
Name: "{userdesktop}\Orbit"; Filename: "{app}\Orbit.exe"; Tasks: desktop
Name: "{userstartup}\Orbit"; Filename: "{app}\Orbit.exe"; Parameters: "--mode tray"; Tasks: startup
[Run]
Filename: "{app}\Orbit.exe"; Description: "Launch Orbit"; Flags: nowait postinstall skipifsilent
[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Base: String;
begin
  if (Step <> usPostUninstall) or UninstallSilent then exit;
  if MsgBox('Delete local Orbit settings, chats, memories, tasks, workflows and audit history? Close Orbit first. Credentials remain in Windows Credential Manager.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then exit;
  Base := ExpandConstant('{localappdata}\Orbit\');
  DeleteFile(Base + 'settings.json');
  DeleteFile(Base + 'orbit.db');
  DeleteFile(Base + 'orbit.db-wal');
  DeleteFile(Base + 'orbit.db-shm');
  DeleteFile(Base + 'orbit.db-journal');
  if not RemoveDir(Base) and DirExists(Base) then
    MsgBox('Some files remain. Review ' + Base, mbInformation, MB_OK);
end;
