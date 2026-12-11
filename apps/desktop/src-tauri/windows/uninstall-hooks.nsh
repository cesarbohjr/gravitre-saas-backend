; Gravitre for desktop: Windows uninstaller hooks (bundle.windows.nsis.installerHooks).
;
; On uninstall, the saved sign-in session is always removed from Windows Credential Manager, whatever the person
; chooses for "Delete the application data" (the uninstaller's own checkbox, which governs only the non-sensitive
; local app data under %APPDATA% and %LOCALAPPDATA%). The app binary does the removal with the same credential-store
; key it signs in with, so only this app identity's entry is touched. Updates run the uninstaller with /UPDATE
; ($UpdateMode = 1): the session is kept then, so an update never signs the person out.

!macro NSIS_HOOK_PREUNINSTALL
  ${If} $UpdateMode <> 1
    DetailPrint "Removing the saved Gravitre sign-in from this Windows account"
    ; Fail closed: ExecWait leaves $0 unchanged and sets the error flag when the binary can't be started, so start
    ; from a failure code and only exit code 0 counts as removed.
    StrCpy $0 -1
    ClearErrors
    ExecWait '"$INSTDIR\${MAINBINARYNAME}.exe" --remove-saved-credentials' $0
    ${If} ${Errors}
    ${OrIf} $0 <> 0
      DetailPrint "Gravitre could not confirm that its saved sign-in was removed (exit code $0). Remove it in Credential Manager: Windows Credentials, session.${BUNDLEID}."
      MessageBox MB_ICONEXCLAMATION|MB_OK "Gravitre could not confirm that its saved sign-in was removed from this Windows account (exit code $0).$\r$\n$\r$\nTo remove it yourself, open Credential Manager, choose Windows Credentials and remove session.${BUNDLEID}." /SD IDOK
    ${EndIf}
  ${EndIf}
!macroend
