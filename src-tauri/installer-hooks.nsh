; An update replaces the app's own folders instead of copying over them: the installer only ever adds files, so each
; update kept whatever the new version no longer has (18 Dec: 612 files, 108 MB, after one update), old Python modules
; included. Nothing of the user's is in these two folders: their data is in %APPDATA%\com.oculiz.app.
!macro NSIS_HOOK_PREINSTALL
  !insertmacro CheckIfAppIsRunning "${MAINBINARYNAME}.exe" "${PRODUCTNAME}"
  ${If} ${FileExists} "$INSTDIR\backend-bin\oculiz-backend.exe"
    nsis_tauri_utils::KillProcessCurrentUser "oculiz-backend.exe" ; it ends with the app, but can take a moment
    Pop $R0
    StrCpy $R1 0
    ${Do}
      ClearErrors
      Delete "$INSTDIR\backend-bin\oculiz-backend.exe"
      ${IfNot} ${Errors}
        RMDir /r "$INSTDIR\backend-bin"
        RMDir /r "$INSTDIR\frontend"
        ${ExitDo}
      ${EndIf}
      Sleep 500
      IntOp $R1 $R1 + 1
    ${LoopUntil} $R1 >= 20
    ClearErrors
  ${EndIf}
!macroend
