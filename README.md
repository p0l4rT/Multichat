# Multichat

Twitch, YouTube, Kick and TikTok chat in a single window, with a support panel (bits, subs, Super Chats, Kicks and TikTok gifts).

![Multichat: every platform's chat in one window, with the support panel on the right](docs/chat.png)

## Download

| [⬇ Windows](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-Windows.zip) | [⬇ macOS](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-macOS.zip) | [⬇ Linux](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-Linux.tar.gz) |
|:---:|:---:|:---:|

These links always get the latest version. Older ones are in [Releases](https://github.com/p0l4rT/Multichat/releases).

## How to use it

1. Download the version for your system (above).
2. Unzip it and double-click to open it.
   - **Windows:** if "Windows protected your PC" shows up, choose *More info → Run anyway*.
   - **macOS:** the first time it will say it can't be opened. Go to *System Settings → Privacy & Security*,
     scroll down to the Multichat notice and click *Open Anyway*. You only do this once.
   - **Linux:** unpack it and open `Multichat`.
3. In the settings, type your usernames. You can use just one platform.

In OBS, add a **Browser Source** with `http://127.0.0.1:21213` while Multichat is open.

## Support panel

Bits, subs, Super Chats, Kicks and TikTok gifts show up with their image and who sent them.
The **Top fans** tab ranks your supporters across all platforms.

![Top fans tab ranking supporters from every platform](docs/top-fans.png)

## Cross-platform giveaway

The ticket button opens a giveaway: your viewers type the keyword (for example `!giveaway`) on Twitch, YouTube, Kick or TikTok.
Spinning the wheel picks a winner at random, with optional extra tickets for your supporters. The wheel also shows in OBS,
and afterwards you see what the winner types in the chat.

| Viewers join from any platform | The wheel picks a winner |
|:---:|:---:|
| ![Giveaway open: viewers type !giveaway to enter](docs/giveaway-open.png) | ![Giveaway winner card with confetti](docs/giveaway-winner.png) |

## Building the releases

GitHub builds them on its own: push this project to a repository and create a tag, for example `v1.0.0`
(on GitHub: *Releases → Draft a new release → Choose a tag → v1.0.0 → Publish*).
In a few minutes `Multichat-Windows.zip`, `Multichat-macOS.zip` and `Multichat-Linux.tar.gz` appear in that release.
