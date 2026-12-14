# Jukebox card for the offline library portal

Adds the jukebox to the library portal on the media server (Admin -> Plugins), as a Kit update:
`portal/plugins/jukebox.json` (the card: running/stopped, Start/Stop/Restart of the "Jukebox Brain"
task, Open) and `setup/setup-jukebox.ps1` (Set up = install or update from GitHub, plus a nightly
update task at 4:45). Zip these two folders and upload the zip in Admin -> Kit updates.
