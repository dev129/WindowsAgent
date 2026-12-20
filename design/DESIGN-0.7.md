# Rovy 0.7.0 design (waiting for his OK on mockups)

| Piece | How |
|---|---|
| Edge glow | One more WebView window per screen edge? No: one full-screen, click-through (WS_EX_TRANSPARENT + WS_EX_LAYERED), excluded-from-capture frame whose page draws a 3-4 px animated gradient border (accent colours). Shown only while active. |
| Alt+Space bar | RegisterHotKey(MOD_ALT, VK_SPACE) takes it from Windows' window menu. Bar = the existing pill window turned into a type bar + answer area under it. |
| Main window | Settings window (existing glass settings) with header "Rovy 0.7.0 · up to date"; new History page; chat panel code removed from the default path. |
| System actions | New tools: delete_path, run_command (PowerShell/cmd), change_setting. Each goes through the gate (Allow card with the exact text), then runs via ShellExecute "runas" (UAC prompt). Output captured to a temp file and read back. Deletes use the Recycle Bin (SHFileOperation FOF_ALLOWUNDO). |
| Wake word | default phrases "hi rovy, hey rovy, ok rovy" (migration only if he never changed them). |
