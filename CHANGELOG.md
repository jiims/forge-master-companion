# Changelog

## 1.8 (29 December 2026)

- **A new name: Forge Master Companion.** It was Forge Master Helper until now. The window, the messages on Discord and the download have the new name. `ForgeMaster.exe`, your settings, your scans and a pin on your taskbar stay as they are, and the app updates itself as before.

## 1.7 (29 December 2026)

- **A new, brighter icon**: a white anvil with sparks on orange, instead of the blue shield. It is on ForgeMaster.exe, the window and the taskbar. If a pin on your taskbar keeps the old one, unpin the app and pin it again.

## 1.6 (28 December 2026)

- **ForgeMaster.exe**, next to `ForgeMaster.bat`: a small program with the app's icon that opens it, without the black window that flashes by. The two do the same, so use whichever you like. Both need the folder they are in. If your antivirus program doesn't like the .exe, use the .bat.
- **Pinning to the taskbar works.** Right-click the open app there and choose *Pin to taskbar*. The pin then opens ForgeMaster.exe.

## 1.5 (28 December 2026)

- **An update log in Settings**, under *What's new*: what changed in this version, and in all the older ones with *Show older versions*. After an update, *What's new* at the top of the window goes straight to it.
- **Nothing jumps any more when you switch between light and dark.** The two looks used different fonts, so words had other widths and lines broke in other places. Both now use the same one, and the substats on the Equip helper are the same tiles in both.
- **Dismiss is light red**, in both looks.

## 1.4 (28 December 2026)

- **A progress bar for updates.** While a new version downloads, a bar fills up on every page, with the percentage and how many MB are in.
- **Text size**, under *Accessibility* in Settings: normal, large, larger or largest. *Ctrl* and *+* or *-* does the same on every page, and *Ctrl* and *0* sets it back. The window grows with the text as far as the screen allows, and pages scroll sideways past that.
- **Stronger contrast**, for both looks: darker or brighter words, edges around cards and fields, and a clear frame around what the keyboard is on.
- **Blue and orange instead of green and red**, for anyone who can't tell those two apart.
- **Screen readers** such as Narrator now have a name for every button and field.

## 1.3 (28 December 2026)

- **Report or idea**, a new button at the top of every page. Say what went wrong or what you would like, and it opens GitHub with your text filled in, ready to send. For a bug it can also make a report file to add.
- **Switching between light and dark is quick now.** It used to go through all 14 pages at once. Now it only changes the page you are on, and the others when you open them.
- **No GitHub key needed for updates**, since the app is public. Settings only asks for one if GitHub does.
- KarahanKARA's forge-master-auto-equip, which this app started from, is credited in the README.

## 1.2 (27 December 2026)

- **Updates from inside the app.** It looks for a new version when it opens and every 6 hours. *Update now* downloads it, checks it, puts it in place and opens it again. Your settings and reports stay, and if anything can't be replaced, the old version comes back. It doesn't break off forging or a scan: then it waits for you to press *Restart now*. While the repository is private it needs a GitHub key, which you enter once in Settings.
- **Screenshots while waiting for missions:** every 5 seconds, as in 1.1, or every second.
- **Choose when to be warned about memory:** when the PC has less left than you say (15% as before), when the emulator uses more GB than you say, both or neither. Settings shows what both are now.
- **More on the Forge odds page:** the odds at the next level beside yours, the level each age starts to drop at, how an upgrade is paid and what skipping its wait costs in gems, everything it takes to reach a level you pick, and a table of all 50 levels. Prices and times have the discounts of your tech tree taken off, once the app knows it.

## 1.1 (27 December 2026)

- **Easier on the emulator's memory.** BlueStacks keeps about a quarter of a megabyte for good for each screenshot that is taken of it. While the app only waits, for a mission to appear or to end or for a list to lock, it now takes one about every 5 seconds instead of about every second. What it does in the game itself is as quick as before; a new mission may be noticed a few seconds later.
- **A warning before memory runs out**, in Windows and on Discord, with the programs that use the most. It comes with less than 15% left, and goes with the existing setting for when the helper stops or gets stuck.
- The log notes every 10 minutes what the biggest programs use.

## 1.0 (27 December 2026)

First numbered release. It is the build that was called version 29 while the app was being made.

- **Equip helper:** opens forged items, equips the better ones and sells the rest, or only gives advice. Smart mode with targets per substat, minimum perfection, or best for your build.
- **Best build:** simulates main quest battles to find which rolls to replace first, and whether to go ranged or melee.
- **My profile, Pets & mounts:** a score for everything you own, by how high it rolled or by how well it fits your build.
- **Missions:** joined while the app is open, shorter ones first.
- **Do everything:** offline reward, eggs, research, forge upgrade, dungeons and league challenges with one button. Challenges are picked by simulating the fight against each opponent's profile.
- **Timers, session report and progress:** drop rates next to the official odds, and power over time.
- **Notifications** in Windows and Discord.
- Light and dark look.

Known limits: it has mostly been used on an emulator at 1080x1920. Choosing opponents by their profiles, and leaving a longer mission for a shorter one, have been tested in simulation but not in the real game.
