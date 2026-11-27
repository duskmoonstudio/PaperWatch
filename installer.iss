; Inno Setup script for Paper Watch. "Build PaperWatch.exe.bat" compiles it into PaperWatch-Setup-<version>.exe
; (it needs the PaperWatch\ folder made by PyInstaller first).
#include ".app_version.iss"
; Arch: x64compatible (default) or arm64 (GitHub passes /DArch=arm64 for the ARM64 installer)
#ifndef Arch
  #define Arch "x64compatible"
#endif
#ifndef OldFolder
  #define OldFolder ""
#endif

[Setup]
AppId={{7D3F2B61-5C4E-4E8A-9B1D-2A6C8F0E4B57}
AppName=Paper Watch
AppVersion={#AppVersion}
AppVerName=Paper Watch {#AppVersion}
AppPublisher=Arun V T
AppCopyright=Copyright (C) 2026 Arun V T
AppComments=Journal alerts and paper summaries
VersionInfoVersion={#AppVersionNum}
VersionInfoCompany=Arun V T
VersionInfoDescription=Paper Watch setup
VersionInfoCopyright=Copyright (C) 2026 Arun V T
; installs for the current user only: no administrator password needed
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DefaultDirName={autopf}\Paper Watch
DefaultGroupName=Paper Watch
DisableProgramGroupPage=yes
ArchitecturesAllowed={#Arch}
ArchitecturesInstallIn64BitMode={#Arch}
OutputDir=.
OutputBaseFilename=PaperWatch-Setup-{#AppVersion}
SetupIconFile=static\icon.ico
UninstallDisplayIcon={app}\PaperWatch.exe
UninstallDisplayName=Paper Watch
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Put Paper Watch on the &Desktop"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Paper Watch in the tray when I sign in (so scheduled checks run)"; GroupDescription: "Shortcuts:"; Flags: unchecked

[InstallDelete]
; shortcuts left by the older, unpackaged Paper Watch (they pointed at python)
Type: files; Name: "{userdesktop}\Paper Watch.lnk"
Type: files; Name: "{userprograms}\Paper Watch.lnk"
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "PaperWatch\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "installer_marker.txt"; DestDir: "{app}"; DestName: "installed.txt"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Paper Watch"; Filename: "{app}\PaperWatch.exe"; Comment: "Journal alerts and paper summaries"
Name: "{autoprograms}\Paper Watch - troubleshoot"; Filename: "{app}\PaperWatch.exe"; Parameters: "--diagnose"; Comment: "Checks the installation and shows Paper Watch's messages"
Name: "{autodesktop}\Paper Watch"; Filename: "{app}\PaperWatch.exe"; Tasks: desktopicon
Name: "{userstartup}\Paper Watch"; Filename: "{app}\PaperWatch.exe"; Parameters: "--hidden"; Tasks: autostart

[Run]
Filename: "{app}\PaperWatch.exe"; Description: "Start Paper Watch now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /t /im PaperWatch.exe"; Flags: runhidden; RunOnceId: "StopPaperWatch"

[UninstallDelete]
; "Start with Windows" can also be switched on from the tray icon, which makes this shortcut
Type: files; Name: "{userstartup}\Paper Watch.lnk"

[Code]
var
  DataPage: TInputQueryWizardPage;

function UserData(): String;
begin
  Result := ExpandConstant('{localappdata}\PaperWatch\data');
end;

{ the folder that holds papers.db: either the folder itself or its "data" sub-folder }
function OldDataDir(Folder: String): String;
begin
  Result := '';
  Folder := RemoveBackslashUnlessRoot(Trim(Folder));
  if Folder = '' then exit;
  if FileExists(AddBackslash(Folder) + 'data\papers.db') then
    Result := AddBackslash(Folder) + 'data'
  else if FileExists(AddBackslash(Folder) + 'papers.db') then
    Result := Folder;
end;

procedure BrowseClick(Sender: TObject);
var
  Dir: String;
begin
  Dir := DataPage.Values[0];
  if BrowseForFolder('Choose the Paper Watch folder you used before (the one that contains "data"):', Dir, False) then
    DataPage.Values[0] := Dir;
end;

procedure InitializeWizard;
var
  Btn: TNewButton;
begin
  DataPage := CreateInputQueryPage(wpSelectTasks,
    'Bring your existing papers',
    'Did you use Paper Watch from a folder on this computer before?',
    'If so, choose that Paper Watch folder. Its papers, summaries, PDFs and settings are copied into the ' +
    'installed Paper Watch; the old folder is left as it is. Leave the box empty to start fresh.');
  DataPage.Add('Old Paper Watch folder (optional):', False);
  if OldDataDir('{#OldFolder}') <> '' then
    DataPage.Values[0] := RemoveBackslashUnlessRoot(ExpandFileName('{#OldFolder}'));
  Btn := TNewButton.Create(DataPage);
  Btn.Parent := DataPage.Surface;
  Btn.Caption := 'Browse...';
  Btn.Left := DataPage.Edits[0].Left;
  Btn.Top := DataPage.Edits[0].Top + DataPage.Edits[0].Height + ScaleY(8);
  Btn.Width := ScaleX(90);
  Btn.Height := ScaleY(24);
  Btn.OnClick := @BrowseClick;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { an update: the installed Paper Watch already has its data }
  Result := (PageID = DataPage.ID) and FileExists(UserData() + '\papers.db');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and (Trim(DataPage.Values[0]) <> '') and (OldDataDir(DataPage.Values[0]) = '') then
  begin
    MsgBox('No Paper Watch data was found in that folder.'#13#10#13#10 +
           'Choose the folder that contains the "data" folder (with papers.db inside), or leave the box empty.',
           mbError, MB_OK);
    Result := False;
  end;
end;

{ close a running Paper Watch (old or new) so its files can be replaced }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  RC: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -Method Post ' +
       'http://127.0.0.1:5055/api/desktop/quit -TimeoutSec 3 | Out-Null } catch {}"',
       '', SW_HIDE, ewWaitUntilTerminated, RC);
  Sleep(1500);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im PaperWatch.exe', '', SW_HIDE, ewWaitUntilTerminated, RC);
  Result := '';
end;

{ Paper Watch's own window needs Microsoft's WebView2 component. Windows 10/11 normally have it;
  if not, fetch Microsoft's small installer and run it silently. Without it Paper Watch uses an Edge window. }
function HasWebView2(): Boolean;
var
  V: String;
  K: String;
begin
  K := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := (RegQueryStringValue(HKLM32, K, 'pv', V) and (V <> '') and (V <> '0.0.0.0')) or
            (RegQueryStringValue(HKLM64, K, 'pv', V) and (V <> '') and (V <> '0.0.0.0')) or
            (RegQueryStringValue(HKCU, K, 'pv', V) and (V <> '') and (V <> '0.0.0.0'));
end;

procedure EnsureWebView2();
var
  RC: Integer;
begin
  if HasWebView2() then exit;
  WizardForm.StatusLabel.Caption := 'Adding Microsoft WebView2 (for Paper Watch''s own window)...';
  try
    DownloadTemporaryFile('https://go.microsoft.com/fwlink/p/?LinkId=2124703', 'MicrosoftEdgeWebview2Setup.exe', '', nil);
    Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, RC);
  except
    Log('WebView2 could not be installed: ' + GetExceptionMessage);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Src: String;
  RC: Integer;
begin
  if CurStep <> ssPostInstall then exit;
  EnsureWebView2();
  Src := OldDataDir(DataPage.Values[0]);
  if (Src = '') or FileExists(UserData() + '\papers.db') then exit;
  WizardForm.StatusLabel.Caption := 'Copying your papers, summaries and PDFs...';
  { robocopy: exit codes below 8 mean success }
  Exec(ExpandConstant('{sys}\robocopy.exe'),
       '"' + Src + '" "' + UserData() + '" /E /R:1 /W:1 /XD window-profile /NFL /NDL /NJH /NJS /NP',
       '', SW_HIDE, ewWaitUntilTerminated, RC);
  if RC >= 8 then
    MsgBox('Some of your old Paper Watch data could not be copied (robocopy code ' + IntToStr(RC) + ').'#13#10 +
           'Copy the folder yourself:'#13#10 + Src + #13#10'to'#13#10 + UserData(), mbError, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dir: String;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  Dir := ExpandConstant('{localappdata}\PaperWatch');
  if DirExists(Dir) and not UninstallSilent() then
    if MsgBox('Paper Watch has been removed.'#13#10#13#10 +
              'Also delete your paper list, summaries and settings in this folder?'#13#10#13#10 +
              Dir + #13#10#13#10 +
              'Choose No to keep them: installing Paper Watch again picks them up.'#13#10 +
              'Your PDFs (in Documents\Paper Watch library, or the folder set in Settings) are never deleted.',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Dir, True, True, True);
end;
