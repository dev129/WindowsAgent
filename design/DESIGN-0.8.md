# Rovy 0.8: Flow Launcher style type bar (his pick: option A, built into Rovy)

Source studied: Flow Launcher (github.com/Flow-Launcher/Flow.Launcher, MIT, C#/WPF). Rovy re-implements the idea in
Python + the existing WebView bar; no Flow code or assets are copied.

## What he gets (requirements)
1. Alt+Space, type: results appear as he types (within ~50 ms for apps, ~200 ms for files).
2. Sources: Start menu apps (shortcuts + Store apps), Windows settings pages, files and folders (Windows Search
   index, names only), calculator, web search, Windows commands (lock, sleep, restart, Wi-Fi, Bluetooth).
3. Ranking: fuzzy match (prefix, word starts / acronym like "vsc" = Visual Studio Code, in-order letters) plus how
   often he picked that result (kept in %APPDATA%\Rovy\picks.json).
4. Keys: Up/Down move, Enter opens the selected row, Alt+1..9 opens row N, Ctrl+Enter opens the containing folder,
   Ctrl+C copies a path or answer, Tab = Ask Rovy, Esc closes.
5. Ask Rovy is always the last row; when the text reads like a request (a verb such as karo / bhejo / check / book,
   or 4+ words) or nothing matches, Ask Rovy is the first row, so Enter behaves as today.
6. Keywords: `=` calculator, `g` Google, `yt` YouTube, `f` files only, `>` command (Allow + admin prompt as today).
7. Safety unchanged: opening an app/file/setting is instant; restart/shutdown and `>` commands ask first.
8. Light on the i5-6300U / 8 GB: app list built once at start and refreshed every 30 min (~2-5 MB), no own file
   indexer (Windows Search index via its OLE DB provider), file queries only from 3 letters, 150 ms debounce,
   max 6 file rows. Nothing runs while the bar is closed.

## Design
- `launcher.py` (pure, tested on Linux): `Item`, `fuzzy_score`, `rank(query, items, picks)`, `parse_keyword`,
  `looks_like_request`, `calc` (safe arithmetic, no eval), `Picks` store.
- `launcher_win.py`: `start_menu_apps()` (shortcut folders + `Get-StartApps` once), `SETTINGS` (ms-settings pages
  with Hinglish/English names), `search_files(q)` (ADODB "Search.CollatorDSO", SystemIndex, `System.ItemNameDisplay
  LIKE`, TOP 6), `open_item`, `open_folder`.
- Bar page: a results list under the input; page sends `query` on each keystroke (debounced), Python answers
  `results`; Enter sends `open` with the row id, Tab sends `submit` (Ask Rovy).
- Bar size: 560 wide while results show (440 when empty), max 8 rows.
