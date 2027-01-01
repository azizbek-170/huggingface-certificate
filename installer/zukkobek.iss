; Zukkobek-Setup.exe ni yig'ish: ISCC.exe /DAppFiles=<yig'ilgan papka> installer\zukkobek.iss
; Administrator huquqi kerak emas: faqat joriy foydalanuvchi uchun o'rnatiladi.
#define Version "1.4.0"
#ifndef AppFiles
  #define AppFiles "..\dist\Zukkobek"
#endif

[Setup]
AppId={{7D0C6A7E-52B4-4B0E-9B63-5B7E5E7A2F41}
AppName=Zukkobek
AppVersion={#Version}
AppPublisher=azizbek-170
AppPublisherURL=https://github.com/azizbek-170/zukkobek-ai-agent-huggingface-certificate1
DefaultDirName={autopf}\Zukkobek
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=ZukkobekApp
SetupIconFile=zukkobek.ico
UninstallDisplayIcon={app}\Zukkobek.exe
OutputBaseFilename=Zukkobek-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Messages]
SetupWindowTitle=%1 ni o'rnatish
WelcomeLabel1=[name] ni o'rnatamiz
ReadyLabel1=[name] o'rnatishga tayyor.
ReadyLabel2a=Davom etish uchun "O'rnatish" tugmasini bosing.
ReadyLabel2b=Davom etish uchun "O'rnatish" tugmasini bosing.
WizardReady=O'rnatishga tayyor
WizardInstalling=O'rnatilmoqda
InstallingLabel=[name] o'rnatilguncha kuting.
WizardSelectTasks=Qo'shimcha amallar
SelectTasksDesc=Yana nima qilinsin?
SelectTasksLabel2=Kerakli belgini qo'ying va "Keyingi" tugmasini bosing.
FinishedHeadingLabel=[name] o'rnatildi
FinishedLabel=Dasturni Boshlash menyusidan ochasiz.
FinishedLabelNoIcons=[name] o'rnatildi.
ClickFinish=Yopish uchun "Tayyor" tugmasini bosing.
ButtonNext=&Keyingi
ButtonBack=&Orqaga
ButtonInstall=&O'rnatish
ButtonCancel=Bekor qilish
ButtonFinish=&Tayyor
SetupAppRunningError=Zukkobek hozir ochiq.%n%nUni Sozlamalar sahifasidagi "Zukkobekni yopish" tugmasi bilan yoping va OK ni bosing.
UninstallAppRunningError=Zukkobek hozir ochiq.%n%nUni Sozlamalar sahifasidagi "Zukkobekni yopish" tugmasi bilan yoping va OK ni bosing.
ConfirmUninstall=%1 kompyuterdan olib tashlansinmi?
UninstalledAll=%1 olib tashlandi.

[Tasks]
Name: desktopicon; Description: "Ish stoliga belgi qo'yish"

[InstallDelete]
; Yangilashda eski kutubxonalar qolib ketmasin. Shaxsiy ma'lumotlar bu papkada emas.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppFiles}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Zukkobek"; Filename: "{app}\Zukkobek.exe"
Name: "{autodesktop}\Zukkobek"; Filename: "{app}\Zukkobek.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Zukkobek.exe"; Description: "Zukkobekni ochish"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{userstartup}\ZukkobekApp.lnk"

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\Zukkobek')) then
    if SuppressibleMsgBox('Vazifa, eslatma, suhbat va AI kalitingiz ham o''chirilsinmi?' + #13#10 +
        'Keyin qayta o''rnatmoqchi bo''lsangiz, "Yo''q" ni bosing.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{localappdata}\Zukkobek'), True, True, True);
end;
