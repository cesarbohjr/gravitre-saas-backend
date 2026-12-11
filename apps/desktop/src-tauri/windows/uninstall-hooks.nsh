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
    ExecWait '"$INSTDIR\${MAINBINARYNAME}.exe" --remove-saved-credentials' $0
    ${If} $0 <> 0
      DetailPrint "Gravitre could not remove its saved sign-in (exit code $0). Remove it in Credential Manager: Windows Credentials, session.${BUNDLEID}."
    ${EndIf}
  ${EndIf}
!macroend
