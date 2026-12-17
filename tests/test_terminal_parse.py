"""T1: the terminal parser, table-driven. Each verb in at least 3 forms, in
each dialect it has (oculiz pseudo-commands in both): quoting, spaces,
non-ASCII, ~, $HOME, $env:…, %USERPROFILE%."""

from __future__ import annotations

import pytest

from backend.companion.terminal.command import ASK_FIRST, CHANGE, NEVER, READ
from backend.companion.terminal.pack import packs, verb
from backend.companion.terminal.parse import parse

H = "/Users/demo"
W = "C:\\Users\\demo"


def one(dialect: str, line: str):
    tag = "bash" if dialect == "b" else "powershell"
    rnd = parse(f"```{tag}\n{line}\n```", home=H if dialect == "b" else W, win=dialect == "p", log=False)
    assert len(rnd.commands) == 1, (line, rnd.commands)
    return rnd.commands[0]


def p(c, key="path"):
    v = c.args[key]
    return v.text if hasattr(v, "text") else [x.text for x in v]


# (dialect, line, verb, check) — check(c) is an extra assertion, or None
CASES = [
    # P1 ---------------------------------------------------------------------------------------------------------
    ("b", "ls ~/Downloads", "list", lambda c: p(c) == H + "/Downloads"),
    ("b", 'ls -la "$HOME/My Files"', "list", lambda c: p(c) == H + "/My Files"),
    ("b", "ls ~/Résumés", "list", lambda c: p(c) == H + "/Résumés"),
    ("p", 'Get-ChildItem "$env:USERPROFILE\\Downloads"', "list", lambda c: p(c) == W + "\\Downloads"),
    ("p", 'dir "%USERPROFILE%\\My Files"', "list", lambda c: p(c) == W + "\\My Files"),
    ("p", "gci 'C:\\Users\\demo\\Résumés'", "list", lambda c: p(c) == W + "\\Résumés"),
    ("b", 'find ~/Downloads -name "*.pdf"', "find", None),
    ("b", "find . -iname '*invoice*' -mtime -7", "find", None),
    ("b", 'mdfind -onlyin ~/Documents "tax return"', "find", lambda c: "tax return" in c.args["name"]),
    ("p", "Get-ChildItem -Recurse -Filter *.pdf", "find", None),
    ("p", 'gci $env:USERPROFILE -Recurse -Filter "*invoice*"', "find", None),
    ("p", "Get-ChildItem C:\\Users\\demo\\Downloads -Recurse | Where-Object { $_.Length -gt 100MB }", "find", None),
    ("b", "du -sh ~/Downloads", "size", None),
    ("b", 'du -sh "$HOME/Movies"', "size", lambda c: p(c) == H + "/Movies"),
    ("b", "du -sh ~/Desktop/Ünïcode", "size", None),
    ("p", "(Get-ChildItem $env:USERPROFILE\\Downloads -Recurse | Measure-Object Length -Sum).Sum", "size", None),
    ("p", 'Get-ChildItem "C:\\Users\\demo\\My Videos" -Recurse | Measure-Object -Property Length -Sum', "size", None),
    ("p", "gci ~\\Music -Recurse | Measure-Object -Property Length -Sum", "size", None),
    ("b", "stat ~/a.pdf", "info", None),
    ("b", 'file "My Doc.txt"', "info", lambda c: p(c, "paths") == ["My Doc.txt"]),
    ("b", "mdls ~/x.jpg", "info", None),
    ("p", 'Get-Item "$env:USERPROFILE\\a.pdf"', "info", None),
    ("p", "gi 'C:\\x y\\a.pdf'", "info", lambda c: p(c, "paths") == ["C:\\x y\\a.pdf"]),
    ("p", "Get-Item -Path report.docx", "info", None),
    ("b", "open ~/Documents/report.pdf", "open", lambda c: p(c) == H + "/Documents/report.pdf"),
    ("b", 'open "$HOME/Movies/Trip 2024.mp4"', "open", lambda c: p(c) == H + "/Movies/Trip 2024.mp4"),
    ("b", "open ~/Downloads", "open", None),
    ("b", "open 'Café menu.pdf'", "open", lambda c: p(c) == "Café menu.pdf"),
    ("p", 'Invoke-Item "$env:USERPROFILE\\Documents\\report.pdf"', "open", None),
    ("p", "ii .", "open", None),
    ("p", 'Start-Process "C:\\Users\\demo\\Music\\song.mp3"', "open", None),
    ("p", 'explorer "%USERPROFILE%\\Downloads"', "open", lambda c: p(c) == W + "\\Downloads"),
    ("b", "open -R ~/a.pdf", "reveal", None),
    ("b", 'open -R "My File.txt"', "reveal", None),
    ("b", 'open -R "$HOME/x/ä.png"', "reveal", lambda c: p(c) == H + "/x/ä.png"),
    ("p", 'explorer /select,"C:\\Users\\demo\\a.pdf"', "reveal", lambda c: p(c) == W + "\\a.pdf"),
    ("p", "explorer.exe /select,C:\\x\\a.pdf", "reveal", None),
    ("p", 'explorer /select, "C:\\x y\\a.pdf"', "reveal", lambda c: p(c) == "C:\\x y\\a.pdf"),
    ("b", "open https://youtube.com", "open_url", lambda c: c.args["url"] == "https://youtube.com"),
    ("b", 'open "https://www.google.com/search?q=weather"', "open_url", None),
    ("b", "open -a Safari https://example.com", "open_url", lambda c: c.args["app"] == "Safari"),
    ("p", "Start-Process https://youtube.com", "open_url", None),
    ("p", 'Start-Process "https://example.com"', "open_url", None),
    ("p", "start https://x.com", "open_url", None),
    ("b", "open ~/Downloads/Installer.pkg", "open_risky", lambda c: c.args["a_kind"] == "an installer"),
    ("b", "open ~/Downloads/thing.dmg", "open_risky", None),
    ("b", 'open "run me.command"', "open_risky", None),
    ("b", "open ~/Desktop/link.webloc", "open_risky", None),
    ("p", "Invoke-Item C:\\Users\\demo\\Downloads\\setup.msi", "open_risky", None),
    ("p", 'Start-Process "C:\\Users\\demo\\Downloads\\x.bat"', "open_risky", None),
    ("p", "ii .\\a.lnk", "open_risky", None),
    ("b", "open -a Safari", "launch_app", lambda c: c.args["app"] == "Safari"),
    ("b", 'open -a "Visual Studio Code"', "launch_app", None),
    ("b", "open /Applications/Calculator.app", "launch_app", lambda c: c.args["app"] == "Calculator"),
    ("p", "Start-Process notepad", "launch_app", None),
    ("p", "start spotify", "launch_app", None),
    ("p", 'Start-Process "C:\\Program Files\\Mozilla Firefox\\firefox.exe"', "launch_app", None),
    ("b", "open ~/Downloads/Foo.app", "launch_app_elsewhere", None),
    ("b", 'open "/Volumes/X Disk/Y.app"', "launch_app_elsewhere", None),
    ("b", "open ./Tool.app", "launch_app_elsewhere", None),
    ("p", "Start-Process C:\\Users\\demo\\Downloads\\tool.exe", "launch_app_elsewhere", None),
    ("p", 'Start-Process "D:\\Apps\\x.exe"', "launch_app_elsewhere", None),
    ("p", "start .\\x.exe", "launch_app_elsewhere", None),
    ("b", "open -a Preview ~/a.png", "open_with", lambda c: c.args["app"] == "Preview"),
    ("b", 'open -a "Microsoft Word" "My Doc.docx"', "open_with", None),
    ("b", "open -e notes.txt", "open_with", lambda c: c.args["app"] == "TextEdit"),
    ("p", 'Start-Process notepad "C:\\x\\a.txt"', "open_with", None),
    ("p", "Start-Process notepad -ArgumentList a.txt", "open_with", None),
    ("p", 'Start-Process -FilePath "winword" -ArgumentList "C:\\x\\y.docx"', "open_with", None),
    ("b", "mkdir ~/Projects", "make_folder", None),
    ("b", 'mkdir -p "$HOME/New Folder/sub"', "make_folder", lambda c: p(c) == H + "/New Folder/sub"),
    ("b", "mkdir 'Fotos años'", "make_folder", None),
    ("p", 'New-Item -ItemType Directory -Path "$env:USERPROFILE\\New"', "make_folder", None),
    ("p", 'mkdir "C:\\x y"', "make_folder", None),
    ("p", "md Fotos", "make_folder", None),
    ("b", "touch notes.txt", "touch", None),
    ("b", 'touch "a b.md" c.md', "touch", lambda c: p(c, "paths") == ["a b.md", "c.md"]),
    ("b", "touch ~/x.txt", "touch", None),
    ("p", "New-Item notes.txt", "touch", None),
    ("p", 'New-Item -ItemType File -Path "C:\\x\\a.txt"', "touch", None),
    ("p", 'ni -Path . -Name "b.txt" -ItemType File', "touch", None),
    ("b", "mv a.pdf ~/Documents/", "move", None),
    ("b", 'mv "My File.txt" "$HOME/Old Stuff"', "move", lambda c: c.args["dst"].text == H + "/Old Stuff"),
    ("b", "mv ~/Downloads/*.png ~/Pictures", "move", None),
    ("b", 'for f in *.png; do mv "$f" Images/; done', "move", lambda c: c.args["loop"]),
    ("p", "Move-Item a.pdf $env:USERPROFILE\\Documents", "move", None),
    ("p", 'Move-Item -Path "C:\\a b.txt" -Destination "C:\\c"', "move", None),
    ("p", "mv *.png Pictures", "move", None),
    ("p", "Get-ChildItem *.png | ForEach-Object { Move-Item $_ Images }", "move", lambda c: c.args["loop"]),
    ("b", "cp a.pdf ~/Documents/", "copy", None),
    ("b", 'cp -r "Old Stuff" "$HOME/Backup"', "copy", None),
    ("b", 'for f in ~/Desktop/*.jpg; do cp "$f" ~/Pictures; done', "copy", lambda c: c.args["loop"]),
    ("p", "Copy-Item a.pdf $env:USERPROFILE\\Documents", "copy", None),
    ("p", 'Copy-Item -Path "C:\\a b.txt" -Destination "C:\\c" -Recurse', "copy", None),
    ("p", "gci *.jpg | % { Copy-Item $_.FullName Pictures }", "copy", lambda c: c.args["loop"]),
    ("b", 'for f in *.jpg; do mv "$f" "trip-$f"; done', "rename", lambda c: c.args["prefix"] == "trip-"),
    ("b", 'for f in ~/Pictures/*.png; do mv "$f" "2024 $f"; done', "rename", lambda c: c.args["prefix"] == "2024 "),
    ("b", "for x in *.txt\ndo\n  mv \"$x\" \"old_$x\"\ndone", "rename", lambda c: c.args["prefix"] == "old_"),
    ("p", "Rename-Item a.txt b.txt", "rename", None),
    ("p", 'Rename-Item -Path "C:\\x\\a.txt" -NewName "b c.txt"', "rename", None),
    ("p", "Get-ChildItem *.jpg | ForEach-Object { Rename-Item $_ -NewName ('trip-' + $_.Name) }", "rename",
     lambda c: c.args["prefix"] == "trip-"),
    ("b", "rm a.txt", "trash", None),
    ("b", 'rm -rf "Old Stuff"', "trash", None),
    ("b", "rm ~/Downloads/*.dmg", "trash", None),
    ("b", "mv ~/Desktop/old.txt ~/.Trash/", "trash", None),
    ("p", "Remove-Item a.txt", "trash", None),
    ("p", 'del "C:\\x y\\a.txt"', "trash", None),
    ("p", "rm -Recurse -Force Old", "trash", None),
    ("b", "zip -r archive.zip Folder", "zip", lambda c: c.args["out"].text == "archive.zip"),
    ("b", 'zip "My Stuff" a.txt b.txt', "zip", lambda c: c.args["out"].text == "My Stuff.zip"),
    ("b", "zip -r ~/Desktop/photos.zip ~/Pictures/Trip", "zip", None),
    ("p", "Compress-Archive -Path Folder -DestinationPath a.zip", "zip", None),
    ("p", 'Compress-Archive "C:\\x\\Ordner" "C:\\y\\out"', "zip", lambda c: c.args["out"].text == "C:\\y\\out.zip"),
    ("p", 'Compress-Archive -Path "$env:USERPROFILE\\Docs" -DestinationPath "%USERPROFILE%\\d.zip" -Force', "zip", None),
    ("b", "unzip a.zip", "unzip", None),
    ("b", 'unzip "My Files.zip" -d ~/Out', "unzip", lambda c: c.args["dest"].text == H + "/Out"),
    ("b", 'unzip -q ~/x.zip -d "$HOME/y z"', "unzip", None),
    ("p", "Expand-Archive a.zip", "unzip", None),
    ("p", 'Expand-Archive -Path "C:\\x.zip" -DestinationPath C:\\y', "unzip", None),
    ("p", "Expand-Archive x.zip -Force", "unzip", None),
    ("b", "oculiz setting dark_mode on", "setting", lambda c: c.args["name"] == "dark_mode"),
    ("b", "oculiz setting volume 30", "setting", None),
    ("b", 'oculiz setting wallpaper "~/Pictures/Beach Day.jpg"', "setting", None),
    ("p", "oculiz setting dark_mode off", "setting", None),
    ("p", "oculiz setting volume 0", "setting", None),
    ("p", 'oculiz setting wallpaper "C:\\Users\\demo\\Pictures\\a b.jpg"', "setting", None),
    ("b", "oculiz empty-trash", "empty_oculiz_trash", None),
    ("b", "oculiz empty_trash", "empty_oculiz_trash", None),
    ("b", "  oculiz   empty-trash  ", "empty_oculiz_trash", None),
    ("p", "oculiz empty-trash", "empty_oculiz_trash", None),
    ("p", "oculiz empty_trash", "empty_oculiz_trash", None),
    ("p", "oculiz Empty-Trash", "empty_oculiz_trash", None),
    # P2 ---------------------------------------------------------------------------------------------------------
    ("b", "cat notes.txt", "read", None),
    ("b", 'head -n 20 "My Notes.md"', "read", lambda c: c.args["head"] == 20),
    ("b", "tail -5 ~/log.txt", "read", lambda c: c.args["tail"] == 5),
    ("b", "wc -l a.txt", "read", None),
    ("p", "Get-Content notes.txt", "read", None),
    ("p", 'gc "C:\\x\\a.txt" -TotalCount 10', "read", lambda c: c.args["head"] == 10),
    ("p", "Get-Content -Path a.txt -Tail 5", "read", lambda c: c.args["tail"] == 5),
    ("b", 'grep -ril "invoice" ~/Documents', "search_text", lambda c: c.args["recursive"]),
    ("b", 'grep "tax" notes.txt', "search_text", None),
    ("b", 'grep -l "Müller" *.txt', "search_text", lambda c: c.args["needle"] == "Müller"),
    ("p", "Select-String -Pattern invoice -Path *.txt", "search_text", None),
    ("p", 'sls "tax" C:\\x\\a.txt', "search_text", None),
    ("p", 'Select-String -Path "$env:USERPROFILE\\Documents\\*.md" -Pattern "TODO" -List', "search_text", None),
    ("b", "sed -i '' 's/foo/bar/g' notes.txt", "text_replace", lambda c: (c.args["old"], c.args["new"]) == ("foo", "bar")),
    ("b", "sed -i 's/a b/c d/' \"My Notes.md\"", "text_replace", None),
    ("b", "oculiz text replace notes.txt old new", "text_replace", None),
    ("p", 'oculiz text replace "C:\\x\\a.txt" "old" "new"', "text_replace", None),
    ("p", "oculiz text replace notes.md 'Grüße' 'Hallo'", "text_replace", None),
    ("p", 'oculiz text replace "$env:USERPROFILE\\n.txt" a b', "text_replace", None),
    ("b", 'echo "line" >> notes.txt', "text_append", lambda c: c.args["text"] == "line"),
    ("b", 'oculiz text append notes.txt "x"', "text_append", None),
    ("b", "printf 'x' >> a.md", "text_append", None),
    ("p", 'Add-Content notes.txt "line"', "text_append", None),
    ("p", 'Add-Content -Path a.txt -Value "x"', "text_append", None),
    ("p", 'Write-Output "x" | Add-Content a.txt', "text_append", None),
    ("b", 'echo "hello" > a.txt', "text_create", lambda c: c.args["text"] == "hello"),
    ("b", 'oculiz text create todo.md "buy milk"', "text_create", None),
    ("b", "echo hi | tee a.txt", "text_create", None),
    ("p", 'Set-Content a.txt "hello"', "text_create", None),
    ("p", 'New-Item a.txt -Value "x"', "text_create", None),
    ("p", 'Write-Output "x" | Out-File a.txt', "text_create", None),
    ("b", "oculiz image convert ~/Pictures/a.heic jpg", "image_convert", lambda c: c.args["fmt"] == "jpg"),
    ("b", 'oculiz image convert "Beach Day.png" b.png .jpeg', "image_convert", None),
    ("b", "oculiz image convert ~/Fotos/*.HEIC png", "image_convert", None),
    ("p", "oculiz image convert C:\\x\\*.heic png", "image_convert", None),
    ("p", 'oculiz image convert "$env:USERPROFILE\\Pictures\\Été.png" jpg', "image_convert", None),
    ("p", "oculiz image convert 'a b.webp' c.gif JPEG", "image_convert", lambda c: c.args["fmt"] == "jpeg"),
    ("b", "oculiz image resize a.jpg 50%", "image_resize", lambda c: c.args["unit"] == "%"),
    ("b", 'oculiz image resize "$HOME/b c.png" 800px', "image_resize", None),
    ("p", "oculiz image resize C:\\x\\a.jpg 1200", "image_resize", lambda c: c.args["value"] == 1200),
    ("b", "oculiz image rotate a.jpg 90", "image_rotate", lambda c: c.args["degrees"] == 90),
    ("b", "oculiz image rotate 'é.png' -90", "image_rotate", lambda c: c.args["degrees"] == 270),
    ("p", "oculiz image rotate C:\\x\\a.jpg 180", "image_rotate", None),
    ("b", "oculiz pdf merge a.pdf b.pdf out.pdf", "pdf_merge", lambda c: c.args["out"].text == "out.pdf"),
    ("b", 'oculiz pdf merge ~/x/1.pdf "2 two.pdf" ~/x/3.pdf "$HOME/all.pdf"', "pdf_merge", None),
    ("p", 'oculiz pdf merge "C:\\a b\\1.pdf" C:\\x\\2.pdf C:\\x\\all.pdf', "pdf_merge", None),
    ("b", "oculiz pdf split a.pdf", "pdf_split", None),
    ("b", 'oculiz pdf split "Big Report.pdf" ~/Pages', "pdf_split", None),
    ("p", "oculiz pdf split C:\\x\\a.pdf C:\\x\\pages", "pdf_split", None),
    ("b", "oculiz duplicates ~/Pictures", "duplicates", None),
    ("b", 'oculiz duplicates "$HOME/My Photos"', "duplicates", None),
    ("p", 'oculiz duplicates "%USERPROFILE%\\Pictures"', "duplicates", lambda c: p(c) == W + "\\Pictures"),
    # P3 ---------------------------------------------------------------------------------------------------------
    ("b", "mdfind \"kMDItemContentType == 'com.apple.application-bundle'\"", "apps_list", None),
    ("b", "brew list", "apps_list", None),
    ("b", "brew list --cask", "apps_list", None),
    ("p", "Get-StartApps", "apps_list", None),
    ("p", "winget list", "apps_list", None),
    ("p", "Get-StartApps | Sort-Object Name", "apps_list", None),
    ("b", "ps aux", "processes", None),
    ("b", "top -o mem", "processes", lambda c: c.args["sort"] == "memory"),
    ("b", "ps aux | sort -nrk 4 | head -5", "processes", lambda c: [f.kind for f in c.filters] == ["sort", "head"]),
    ("p", "Get-Process", "processes", None),
    ("p", "Get-Process | Sort-Object WS -Descending | Select-Object -First 10", "processes",
     lambda c: c.filters[0].args["by"] == "memory" and c.filters[1].args["n"] == 10),
    ("p", "gps chrome", "processes", None),
    ("b", "vm_stat", "memory", None),
    ("b", "memory_pressure", "memory", None),
    ("b", "vm_stat | head -5", "memory", None),
    ("p", "Get-CimInstance Win32_OperatingSystem", "memory", None),
    ("p", "gcim Win32_OperatingSystem | Select-Object FreePhysicalMemory", "memory", None),
    ("p", "Get-WmiObject Win32_PhysicalMemory", "memory", None),
    ("b", "sw_vers", "system_info", None),
    ("b", "uname -a", "system_info", None),
    ("b", "system_profiler SPHardwareDataType", "system_info", None),
    ("p", "Get-ComputerInfo", "system_info", None),
    ("p", "Get-CimInstance Win32_ComputerSystem", "system_info", None),
    ("p", "Get-CimInstance -ClassName Win32_Processor", "system_info", None),
    ("b", "pmset -g batt", "battery", None),
    ("b", "system_profiler SPPowerDataType", "battery", None),
    ("b", "pmset -g ps", "battery", None),
    ("p", "Get-CimInstance Win32_Battery", "battery", None),
    ("p", "gcim -ClassName Win32_Battery", "battery", None),
    ("p", "Get-WmiObject Win32_Battery", "battery", None),
    ("b", "killall Safari", "quit_app", lambda c: c.args["app"] == "Safari"),
    ("b", 'pkill "Google Chrome"', "quit_app", lambda c: c.args["app"] == "Google Chrome"),
    ("b", "killall Spotify", "quit_app", None),
    ("p", "Stop-Process -Name chrome", "quit_app", None),
    ("p", "taskkill /IM chrome.exe", "quit_app", lambda c: c.args["app"] == "chrome"),
    ("p", "spps -Name notepad", "quit_app", None),
    ("b", "killall -9 Safari", "force_quit_app", None),
    ("b", "pkill -9 Zoom", "force_quit_app", None),
    ("b", 'killall -KILL "Microsoft Teams"', "force_quit_app", None),
    ("p", "Stop-Process -Name chrome -Force", "force_quit_app", None),
    ("p", "taskkill /F /IM chrome.exe", "force_quit_app", None),
    ("p", "Stop-Process notepad -Force", "force_quit_app", None),
    ("b", "brew install wget", "install", lambda c: c.args["pkg"] == "wget"),
    ("b", "brew install --cask firefox", "install", lambda c: c.args["cask"]),
    ("b", 'brew install --cask "visual-studio-code"', "install", None),
    ("p", "winget install Mozilla.Firefox", "install", None),
    ("p", "winget install --id Spotify.Spotify -e", "install", lambda c: c.args["pkg"] == "Spotify.Spotify"),
    ("p", "winget install -e --id 7zip.7zip", "install", None),
    ("b", "rm -rf /Applications/Zoom.app", "uninstall_app", lambda c: c.args["app"] == "Zoom"),
    ("b", "mv /Applications/Slack.app ~/.Trash", "uninstall_app", None),
    ("b", 'rm -r "/Applications/Google Chrome.app"', "uninstall_app", lambda c: c.args["app"] == "Google Chrome"),
    ("b", "brew uninstall wget", "uninstall_pkg", None),
    ("b", "brew uninstall --cask firefox", "uninstall_pkg", None),
    ("b", "brew remove htop", "uninstall_pkg", None),
    ("p", "winget uninstall Mozilla.Firefox", "uninstall_pkg", None),
    ("p", "winget uninstall --id Zoom.Zoom", "uninstall_pkg", None),
    ("p", "winget remove Spotify", "uninstall_pkg", None),
    ("b", "brew upgrade", "upgrade", None),
    ("b", "brew upgrade --cask firefox", "upgrade", None),
    ("b", "brew upgrade wget htop", "upgrade", None),
    ("p", "winget upgrade --all", "upgrade", lambda c: c.args["all"]),
    ("p", "winget upgrade Mozilla.Firefox", "upgrade", None),
    ("p", "winget upgrade --id Zoom.Zoom -e", "upgrade", None),
    ("b", "oculiz startup list", "startup_list", None),
    ("p", "oculiz startup list", "startup_list", None),
    ("p", "Get-CimInstance Win32_StartupCommand", "startup_list", None),
    ("b", "oculiz startup remove Spotify", "startup_remove", lambda c: c.args["name"] == "Spotify"),
    ("b", 'oculiz startup remove "Google Drive"', "startup_remove", None),
    ("p", "oculiz startup remove 'OneDrive'", "startup_remove", None),
    ("b", "oculiz default-app pdf Preview", "default_app", lambda c: c.args["ext"] == "pdf"),
    ("b", 'oculiz default-app .md "Visual Studio Code"', "default_app", lambda c: c.args["ext"] == "md"),
    ("p", "oculiz default-app *.txt notepad", "default_app", lambda c: c.args["ext"] == "txt"),
    ("b", "curl -L -o ~/Downloads/a.pdf https://x.com/a.pdf", "download", lambda c: c.args["name"] == "a.pdf"),
    ("b", "curl -O https://x.com/b.zip", "download", lambda c: c.args["name"] == "b.zip"),
    ("b", "wget https://x.com/c.dmg", "download", None),
    ("p", 'Invoke-WebRequest https://x.com/a.pdf -OutFile "$env:USERPROFILE\\Downloads\\a.pdf"', "download", None),
    ("p", "iwr -Uri https://x.com/b.zip -OutFile b.zip", "download", None),
    ("p", "curl.exe -L -o a.zip https://x.com/a.zip", "download", None),
    # P4 ---------------------------------------------------------------------------------------------------------
    ("b", "df -h", "disk_free", None),
    ("b", "df -h /", "disk_free", None),
    ("b", "df -H ~", "disk_free", None),
    ("p", "Get-PSDrive C", "disk_free", None),
    ("p", "Get-Volume", "disk_free", None),
    ("p", "Get-CimInstance Win32_LogicalDisk", "disk_free", None),
    ("b", "rm -rf ~/Library/Caches/*", "caches_clear", lambda c: c.args["where"] == "~/Library/Caches"),
    ("b", 'rm -rf "$HOME/Library/Caches/com.spotify.client"', "caches_clear", None),
    ("b", "find ~/Library/Caches -type f -delete", "caches_clear", None),
    ("p", 'Remove-Item "$env:LOCALAPPDATA\\Temp\\*" -Recurse -Force', "caches_clear", None),
    ("p", "Remove-Item $env:TEMP\\* -Recurse", "caches_clear", None),
    ("p", "Get-ChildItem $env:TEMP | Remove-Item", "caches_clear", None),
    ("b", "rm -rf ~/.Trash/*", "empty_system_trash", None),
    ("b", "rm -rf ~/.Trash/*.dmg", "empty_system_trash", None),
    ("b", 'rm -rf "$HOME/.Trash/old stuff"', "empty_system_trash", None),
    ("p", "Clear-RecycleBin", "empty_system_trash", None),
    ("p", "Clear-RecycleBin -Force", "empty_system_trash", None),
    ("p", "Clear-RecycleBin -DriveLetter C -Force", "empty_system_trash", None),
    ("b", "rm -rf ~/Projects/app/node_modules", "dev_junk", None),
    ("b", "rm -rf ~/Library/Developer/Xcode/DerivedData/*", "dev_junk", None),
    ("b", 'rm -rf "My App/node_modules"', "dev_junk", lambda c: c.args["where"] == "My App"),
    ("p", "Remove-Item -Recurse -Force .\\app\\node_modules", "dev_junk", None),
    ("p", "rm -r C:\\code\\x\\node_modules -Force", "dev_junk", None),
    ("p", 'Remove-Item "C:\\Users\\demo\\Projects\\web app\\node_modules" -Recurse', "dev_junk", None),
]

# oculiz pseudo-commands read the same in both dialects: these run in each.
BOTH = [
    ("oculiz image resize photo.jpg 25%", "image_resize"),
    ("oculiz image resize 'Ünï code.png' 640px", "image_resize"),
    ("oculiz image rotate scan.png 270", "image_rotate"),
    ("oculiz image rotate 'a b.jpg' c.jpg 90", "image_rotate"),
    ("oculiz pdf merge one.pdf two.pdf both.pdf", "pdf_merge"),
    ("oculiz pdf merge 'März 1.pdf' 'März 2.pdf' März.pdf", "pdf_merge"),
    ("oculiz pdf split big.pdf", "pdf_split"),
    ("oculiz pdf split 'Big Report.pdf' Pages", "pdf_split"),
    ("oculiz duplicates .", "duplicates"),
    ("oculiz duplicates 'Fotos 2024'", "duplicates"),
    ("oculiz duplicates Downloads", "duplicates"),
    ("oculiz startup list", "startup_list"),
    ("oculiz Startup List", "startup_list"),
    ("oculiz startup remove Dropbox", "startup_remove"),
    ("oculiz startup remove 'Microsoft Teams'", "startup_remove"),
    ("oculiz default-app jpg Preview", "default_app"),
    ("oculiz default_app txt 'Sublime Text'", "default_app"),
]
CASES += [(d, line, v, None) for line, v in BOTH for d in ("b", "p")]
# Phase 9, P6: the same oculiz forms in both dialects.
P6 = {
    "device_setting": ("oculiz setting brightness 70", "oculiz setting bluetooth off", "oculiz setting night_light on"),
    "wifi_off": ("oculiz setting wifi off", "oculiz setting wi-fi off", "oculiz setting wireless disable"),
    "keep_awake": ("oculiz keep-awake 120", "oculiz keep_awake 5", "oculiz setting keep_awake 30"),
    "lock_screen": ("oculiz power lock", "oculiz setting lock_screen now", "oculiz POWER Lock"),
    "sleep": ("oculiz power sleep", "oculiz POWER sleep", "oculiz power SLEEP"),
    "restart": ("oculiz power restart", "oculiz power reboot", "oculiz power Restart"),
    "shut_down": ("oculiz power shutdown", "oculiz power shut-down", "oculiz power Shutdown"),
    "sign_out": ("oculiz power signout", "oculiz power sign-out", "oculiz power logout"),
    "default_browser": ('oculiz default-browser "Google Chrome"', "oculiz default_browser Safari",
                        "oculiz default-browser Firefox"),
}
CASES += [(d, line, v, None) for v, lines in P6.items() for line in lines for d in ("b", "p")]
# Phase 9, P10
P10 = {
    "automation_create": ("oculiz automation create", "oculiz AUTOMATION create", "oculiz automation CREATE"),
    "automation_change": ("oculiz automation pause friday", "oculiz automation resume", "oculiz automation change x"),
    "automation_delete": ("oculiz automation delete", "oculiz automation delete friday", 'oculiz automation delete "a b"'),
    "automation_list": ("oculiz automation list", "oculiz AUTOMATION list", "oculiz automation LIST"),
    "automation_review": ("oculiz automation review", "oculiz automation review friday", 'oculiz automation review "a"'),
}
CASES += [(d, line, v, None) for v, lines in P10.items() for line in lines for d in ("b", "p")]
# Phase 9, P9
P9 = {
    "backup_now": ("oculiz backup now", "oculiz BACKUP now", "oculiz backup NOW"),
    "virus_scan": ("oculiz scan", "oculiz SCAN", "oculiz Scan"),
    "suspicious": ("oculiz suspicious", "oculiz suspicious ~/Downloads", 'oculiz suspicious "My Files"'),
}
CASES += [(d, line, v, None) for v, lines in P9.items() for line in lines for d in ("b", "p")]
# Phase 9, P8
P8 = {
    "media_play_pause": ("oculiz media pause", "oculiz media play", "oculiz media resume"),
    "media_next": ("oculiz media next", "oculiz media skip", "oculiz MEDIA Next"),
    "media_previous": ("oculiz media previous", "oculiz media prev", "oculiz MEDIA Back"),  # Part F
    "screenshot": ("oculiz screenshot", "oculiz screenshot screen", "oculiz screenshot window"),
    "copy_path": ("oculiz copy path a.pdf", "oculiz copy path ~/b.txt", 'oculiz copy PATH "c d.txt"'),
    "copy_text": ("oculiz copy text a.txt", "oculiz copy text ~/b.md", 'oculiz copy TEXT "c d.txt"'),
    "eject": ("oculiz eject Backup", 'oculiz eject "Backup Disk"', "oculiz eject USB STICK"),
    "print_file": ("oculiz print a.pdf", "oculiz print ~/b.jpg", 'oculiz print "c d.docx"'),
}
CASES += [(d, line, v, None) for v, lines in P8.items() for line in lines for d in ("b", "p")]
# PR G: the front browser's tabs and windows
PG = {
    "tab_close": ("oculiz tab close", "oculiz TAB close", "oculiz tab CLOSE"),
    "tab_new": ("oculiz tab new", "oculiz TAB new", "oculiz tab NEW"),
    "tab_reload": ("oculiz tab reload", "oculiz TAB reload", "oculiz tab RELOAD"),
    "tab_back": ("oculiz tab back", "oculiz TAB back", "oculiz tab BACK"),
    "tab_forward": ("oculiz tab forward", "oculiz TAB forward", "oculiz tab FORWARD"),
    "tab_next": ("oculiz tab next", "oculiz TAB next", "oculiz tab NEXT"),
    "tab_prev": ("oculiz tab prev", "oculiz tab previous", "oculiz TAB Prev"),
    "tab_goto": ("oculiz tab goto 3", "oculiz tab goto youtube.com", "oculiz TAB goto 9"),
    "window_close": ("oculiz window close", "oculiz WINDOW close", "oculiz window CLOSE"),
}
CASES += [(d, line, v, None) for v, lines in PG.items() for line in lines for d in ("b", "p")]
# Phase 9, P5
for _what, _verb in {"battery": "battery_health", "os": "os_status", "updates": "updates",
                     "update-page": "update_page", "backup": "backup_status", "encryption": "encryption",
                     "firewall": "firewall", "devices": "devices", "network": "network", "internet": "internet_check",
                     "speed": "speed_test", "speed-site": "speed_site", "disk": "disk_report"}.items():
    CASES += [(d, line, _verb, None) for line in (f"oculiz health {_what}", f"oculiz HEALTH {_what}",
                                                  f"oculiz health {_what.upper()}") for d in ("b", "p")]


# Documents and charts
CASES += [(d, line, v, None) for d in ("b", "p") for v, lines in {
    "make": ('oculiz make essay.pdf "# Tea" "A paragraph."', 'oculiz create "Budget.xlsx" "| Item | Cost |"',
             "oculiz write deck.pptx '# Deck' '## One'"),
    "doc_create": ('oculiz doc create letter.docx "Dear Sam"', 'oculiz docx new "My Letter.docx" "One" "Two"',
                   "oculiz word create note.docx 'Hello'"),
    "doc_append": ('oculiz doc append letter.docx "PS"', 'oculiz docx add letter.docx "One" "Two"',
                   "oculiz word append note.docx 'Hello'"),
    "sheet_chart": ('oculiz sheet chart trades.csv "Stop" vs "Qty"', 'oculiz sheet chart a.xlsx Total vs Month line',
                    "oculiz sheet chart 'my trades.csv' 'P&L' vs 'Date' column"),
    "sheet_edit": ('oculiz sheet set a.xlsx B2 42', 'oculiz sheet bold a.xlsx A1:D1 on Sheet1',
                   "oculiz sheet sort 'my trades.csv' Qty desc"),
}.items() for line in lines]


@pytest.mark.parametrize("dialect,line,want,check", CASES, ids=[f"{d}:{l[:50]}" for d, l, _, _ in CASES])
def test_parses(dialect, line, want, check):
    c = one(dialect, line)
    assert c.status == "ok", (c.reason, c.detail)
    assert c.verb == want
    assert c.tier == verb(want).tier or (want == "find" and c.tier == CHANGE)
    assert c.pack == verb(want).pack
    if check is not None:
        assert check(c), c.args


def test_every_verb_has_three_forms_per_dialect():
    """At least 3 forms a verb, in each dialect the verb exists in (cd is the 7.2 translator's own)."""
    mac_only = {"uninstall_app"}
    win_only: set[str] = set()
    for name in [v.name for p_ in packs().values() for v in p_.verbs]:
        if name in ("cd", "script"):  # a script is a ```python block (tests/test_files_do_everything.py)
            continue
        for d in ("b", "p"):
            if (d == "p" and name in mac_only) or (d == "b" and name in win_only):
                continue
            n = sum(1 for dd, _, v, _ in CASES if dd == d and v == name)
            assert n >= 3, f"{name} has {n} forms in {'bash' if d == 'b' else 'PowerShell'}"


def test_tiers_of_examples():
    assert one("b", "ls").tier == READ
    assert one("b", "mv a b").tier == CHANGE
    assert one("b", "brew install x").tier == ASK_FIRST
    assert one("b", "sudo ls").tier == NEVER


def test_ask_note_done():
    rnd = parse('```bash\nls\n```\nask("Which one?", ["Report.pdf", "Notes.txt", 3])\nnote("Done looking.")\ndone',
                home=H, win=False, log=False)
    assert rnd.ask.question == "Which one?" and rnd.ask.choices == ["Report.pdf", "Notes.txt", "3"]
    assert rnd.notes == ["Done looking."] and rnd.done
    assert [c.verb for c in rnd.commands] == ["list"]


def test_ask_only_first_and_at_most_five_choices():
    rnd = parse('ask("A?", ["1","2","3","4","5","6","7"])\nask("B?", ["x"])', home=H, log=False)
    assert rnd.ask.question == "A?" and len(rnd.ask.choices) == 5


def test_ask_args_are_never_evaluated():
    rnd = parse('ask(__import__("os").system("x"), [])\nnote(open("/etc/passwd").read())', home=H, log=False)
    assert rnd.ask is None and rnd.notes == []


def test_prose_is_kept_apart():
    rnd = parse("Sure, here it is.\n```bash\nopen https://youtube.com\n```\nEnjoy!", home=H, log=False)
    assert rnd.prose == "Sure, here it is.\nEnjoy!"
    assert [c.verb for c in rnd.commands] == ["open_url"]


def test_bare_lines():
    rnd = parse("open https://youtube.com", home=H, log=False)
    assert [c.verb for c in rnd.commands] == ["open_url"]
    rnd = parse("`ls ~/Downloads`", home=H, log=False)
    assert [c.verb for c in rnd.commands] == ["list"]
    rnd = parse("Open the file in Preview.", home=H, log=False)
    assert rnd.commands == [] and rnd.prose
    rnd = parse("Get-ChildItem C:\\x", home=W, dialect="powershell", win=True, log=False)
    assert [c.verb for c in rnd.commands] == ["list"]


def test_dialect_from_fence_and_default():
    assert parse("```powershell\nGet-Process\n```", home=W, win=True, log=False).dialect == "powershell"
    assert parse("```sh\nls\n```", home=H, dialect="powershell", log=False).dialect == "bash"
    assert parse("```\nls\n```", home=H, dialect="bash", log=False).dialect == "bash"


def test_chains_split_into_commands():
    rnd = parse("```bash\nmkdir ~/A && mv ~/x.txt ~/A; ls ~/A\n```", home=H, win=False, log=False)
    assert [c.verb for c in rnd.commands] == ["make_folder", "move", "list"]


def test_show_details_keeps_the_lines():
    rnd = parse("```bash\n# a comment\n$ ls ~/Downloads\nopen ~/a.pdf\n```", home=H, win=False, log=False)
    assert rnd.raw == "ls ~/Downloads\nopen ~/a.pdf"
    assert [c.text for c in rnd.commands] == ["ls ~/Downloads", "open ~/a.pdf"]


def test_echo_alone_is_a_note():
    rnd = parse("```bash\necho Cleaning up now\n```", home=H, log=False)
    assert rnd.commands == [] and rnd.notes == ["Cleaning up now"]


def test_opens_more_than_one_refused():
    c = one("b", "open a.pdf b.pdf")
    assert c.status == "unsupported" and c.reason == "I open one thing at a time."
