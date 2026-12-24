; Celesta installer (NSIS 3). Payload is staged into release\Celesta before compiling.
Unicode true
SetCompressor /SOLID lzma
ManifestDPIAware true

!define APPNAME "Celesta"
!define VERSION "0.2.6"
!define PUBLISHER "Celesta"
!define APPEXE "Celesta.exe"
!define CLIENT "Software\Clients\StartMenuInternet\Celesta"

Name "${APPNAME}"
OutFile "..\Celesta-Setup-${VERSION}.exe"
InstallDir "$PROGRAMFILES64\${APPNAME}"
InstallDirRegKey HKLM "Software\${APPNAME}" "InstallDir"
RequestExecutionLevel admin
ShowInstDetails show
ShowUninstDetails show

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "Celesta" SecMain
  SetOutPath "$INSTDIR"
  File /r "Celesta\*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "Software\${APPNAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "Publisher" "${APPNAME}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayIcon" "$INSTDIR\Celesta.exe"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "UninstallString" "$INSTDIR\uninstall.exe"

  CreateShortcut "$DESKTOP\Celesta.lnk" "$INSTDIR\${APPEXE}"
  CreateDirectory "$SMPROGRAMS\Celesta"
  CreateShortcut "$SMPROGRAMS\Celesta\Celesta.lnk" "$INSTDIR\${APPEXE}"
  CreateShortcut "$SMPROGRAMS\Celesta\Uninstall Celesta.lnk" "$INSTDIR\Uninstall.exe"

  ; A browser Windows can offer as the default one (Settings > Apps > Default apps).
  ; ShellService.sys.mjs looks for CelestaURL to tell whether it is.
  SetRegView 64
  WriteRegStr HKLM "Software\Classes\CelestaURL" "" "Celesta URL"
  WriteRegStr HKLM "Software\Classes\CelestaURL" "URL Protocol" ""
  WriteRegStr HKLM "Software\Classes\CelestaURL\DefaultIcon" "" "$INSTDIR\${APPEXE},0"
  WriteRegStr HKLM "Software\Classes\CelestaURL\shell\open\command" "" '"$INSTDIR\${APPEXE}" -osint -url "%1"'
  WriteRegStr HKLM "Software\Classes\CelestaHTML" "" "Celesta Document"
  WriteRegStr HKLM "Software\Classes\CelestaHTML\DefaultIcon" "" "$INSTDIR\${APPEXE},0"
  WriteRegStr HKLM "Software\Classes\CelestaHTML\shell\open\command" "" '"$INSTDIR\${APPEXE}" -osint -url "%1"'
  WriteRegStr HKLM "${CLIENT}" "" "${APPNAME}"
  WriteRegStr HKLM "${CLIENT}\DefaultIcon" "" "$INSTDIR\${APPEXE},0"
  WriteRegStr HKLM "${CLIENT}\shell\open\command" "" '"$INSTDIR\${APPEXE}"'
  WriteRegStr HKLM "${CLIENT}\Capabilities" "ApplicationName" "${APPNAME}"
  WriteRegStr HKLM "${CLIENT}\Capabilities" "ApplicationDescription" "Celesta web browser"
  WriteRegStr HKLM "${CLIENT}\Capabilities" "ApplicationIcon" "$INSTDIR\${APPEXE},0"
  WriteRegStr HKLM "${CLIENT}\Capabilities\StartMenu" "StartMenuInternet" "${APPNAME}"
  WriteRegStr HKLM "${CLIENT}\Capabilities\URLAssociations" "http" "CelestaURL"
  WriteRegStr HKLM "${CLIENT}\Capabilities\URLAssociations" "https" "CelestaURL"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".htm" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".html" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".shtml" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".xht" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".xhtml" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".svg" "CelestaHTML"
  WriteRegStr HKLM "${CLIENT}\Capabilities\FileAssociations" ".pdf" "CelestaHTML"
  WriteRegStr HKLM "Software\RegisteredApplications" "${APPNAME}" "${CLIENT}\Capabilities"
  SetRegView 32
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'   ; associations changed
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\Celesta.lnk"
  RMDir /r "$SMPROGRAMS\Celesta"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"
  DeleteRegKey HKLM "Software\${APPNAME}"
  SetRegView 64
  DeleteRegKey HKLM "Software\Classes\CelestaURL"
  DeleteRegKey HKLM "Software\Classes\CelestaHTML"
  DeleteRegKey HKLM "${CLIENT}"
  DeleteRegValue HKLM "Software\RegisteredApplications" "${APPNAME}"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
