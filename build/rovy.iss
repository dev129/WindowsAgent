; Friday installer (Inno Setup 6). Per-user, no admin, fixed folder %LOCALAPPDATA%\Programs\Friday.
; Build: ISCC /DSrcDir=<unzipped Friday portable folder> /DAppVer=0.7.0 /DOutDir=<out> build\rovy.iss
; The AppId never changes: winget finds the installed version by it (ProductCode = AppId + "_is1").
#ifndef AppVer
  #error Pass /DAppVer=x.y.z
#endif
#ifndef SrcDir
  #error Pass /DSrcDir=<portable folder>
#endif
#ifndef OutDir
  #define OutDir "out"
#endif

[Setup]
AppId={{A2176810-681A-4760-BFA5-7280AF1347B0}
AppName=Friday
AppVersion={#AppVer}
AppVerName=Friday {#AppVer}
AppPublisher=dev129
AppPublisherURL=https://github.com/dev129/open-friday
AppSupportURL=https://github.com/dev129/open-friday
DefaultDirName={localappdata}\Programs\Friday
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
OutputDir={#OutDir}
OutputBaseFilename=Friday-{#AppVer}-setup
Compression=lzma2/max
SolidCompression=yes
SetupIconFile={#SrcDir}\app\windowsagent\assets\icon.ico
UninstallDisplayIcon={app}\app\windowsagent\assets\icon.ico
UninstallDisplayName=Friday
CloseApplications=force
RestartApplications=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
VersionInfoVersion={#AppVer}
VersionInfoProductName=Friday

[InstallDelete]
; a new version brings a whole new app package; settings live in %APPDATA%\Friday and stay
Type: filesandordirs; Name: "{app}\app\windowsagent"

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Tasks]
; 0.7.0: asked during install (his ask), not done silently
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Friday with Windows (it waits in the tray)"; GroupDescription: "Start-up:"; Flags: unchecked

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Friday"; ValueData: """{app}\python\pythonw.exe"" ""{app}\app\run.pyw"" --background"; Tasks: autostart; Flags: uninsdeletevalue

[Icons]
Name: "{userdesktop}\Friday"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\run.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\windowsagent\assets\icon.ico"; Tasks: desktopicon
Name: "{userprograms}\Friday"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\run.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\windowsagent\assets\icon.ico"; Comment: "Hinglish voice assistant that works your laptop"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\run.pyw"""; WorkingDir: "{app}\app"; Description: "Start Friday now"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c reg delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v Friday /f"; Flags: runhidden; RunOnceId: "FridayAutostart"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
