; Inno Setup 6 script. Installs for the current user by default, so no administrator password is needed.
#define App "Waraq PDF"
#ifndef Version
  #define Version "1.0.0"
#endif
[Setup]
AppId={{6E0B2F2C-8C0B-4B0E-9E55-4C8B1D7A52F1}
AppName={#App}
AppVersion={#Version}
AppPublisher=Waraq PDF
DefaultDirName={autopf}\{#App}
DefaultGroupName={#App}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=WaraqPDF-Setup-{#Version}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#App}.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"
Name: openwith; Description: "Offer {#App} in the 'Open with' menu for PDF files"

[Files]
Source: "..\dist\{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#App}"; Filename: "{app}\{#App}.exe"
Name: "{autodesktop}\{#App}"; Filename: "{app}\{#App}.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\WaraqPDF.Document"; ValueType: string; ValueData: "PDF document"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\WaraqPDF.Document\DefaultIcon"; ValueType: string; ValueData: "{app}\{#App}.exe,0"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\WaraqPDF.Document\shell\open\command"; ValueType: string; ValueData: """{app}\{#App}.exe"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "WaraqPDF.Document"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith

[Run]
Filename: "{app}\{#App}.exe"; Description: "Start {#App}"; Flags: nowait postinstall skipifsilent

[Code]
function HasWebView2: Boolean;
var V: String; K: String;
begin
  K := 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\' + K, 'pv', V) or RegQueryStringValue(HKCU, 'Software\' + K, 'pv', V);
  Result := Result and (V <> '') and (V <> '0.0.0.0');
end;
function InitializeSetup: Boolean;
begin
  Result := True;
  if not HasWebView2 then
    Result := MsgBox('This computer does not have the Microsoft Edge WebView2 Runtime, which draws the application window. ' +
      'Windows 11 includes it, and most Windows 10 computers receive it through Windows Update.' + #13#10#13#10 +
      'Install it from microsoft.com (search for "WebView2 Runtime") before starting the app.' + #13#10#13#10 + 'Continue with setup?',
      mbConfirmation, MB_YESNO) = IDYES;
end;
