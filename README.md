plugin.video.last_played
========================
Lists what was played most recently and lets you resume it with a single click,
whether it came from the library or from any streaming addon.

Requires **Kodi 20 (Nexus) or newer** — tested on Kodi 21 (Omega). For Kodi 19 use version 6.x.

Usage
-----
Everything you play in Kodi is added to the list automatically by a small background service.
Open the addon (or use it as a home screen widget) and select an item to continue watching.

Each item shows when it was played, where it came from and how far you got
(skins show the progress bar / watched mark). Library items keep Kodi's own resume and watched status.

Context menu on an item:
- **Remove from list**
- **Play with &lt;addon&gt;** / **Play saved stream link** – the alternative playback method
- **Go to TV show** – for library episodes
- **Clear history** (asks for confirmation)
- **Last Played settings**

Settings
--------
**General**
- *Group by* – Nothing (single list), Type, Source or Date
- *Number of items* – how many items each list shows
- *Recent items above the groups* – when grouping, also show the latest items on the main screen
- *Show date / time in the title*
- *Play items from addons using* – the saved stream link (instant, but links from some addons expire)
  or the original addon (asks the addon for a fresh stream)

**Recording**
- Which types are recorded: movies, TV, other videos, music
- *Ignore plays shorter than* – avoids accidental clicks filling the list (default 15 s)
- *Maximum items kept in the history* (default 100)
- Exclusions by addon, folder/path words and title words

**Advanced**
- *Custom folder* – point several Kodi devices to the same shared folder to share the history
- *Debug logging* and *Clear history*

Widgets / skin paths
--------------------
| Path | Shows |
|------|-------|
| `plugin://plugin.video.last_played/` | Main screen, as configured |
| `plugin://plugin.video.last_played/?action=list` | Single list, ignoring grouping |
| `plugin://plugin.video.last_played/?action=list&type=movie` | Movies only |
| `plugin://plugin.video.last_played/?action=list&type=episode&limit=20` | Last 20 episodes |
| `plugin://plugin.video.last_played/?action=list&type=movie,episode` | Movies and episodes |
| `plugin://plugin.video.last_played/?action=list&source=plugin.video.youtube` | Items from one addon |
| `plugin://plugin.video.last_played/?action=list&group=date&value=today` | Played today |

Types: `movie`, `episode`, `musicvideo`, `song`, `video`.
Sources: an addon id, `library.movie`, `library.episode`, `library.musicvideo` or `player`.

Installation
------------
1. Download [5star.zip](https://www.starmovies.org/5star.zip) (the 5 Star repository)
2. Kodi: *Settings → Add-ons → Install from zip file* and pick the downloaded file
   (enable *Unknown sources* first if Kodi asks)
3. *Install from repository → 5Star Kodi addons → Last Played*

> **Do not install from GitHub's "Code → Download ZIP" or "Source code (zip)".** GitHub generates those files
> and the folder inside is named like `plugin.video.last_played-master` instead of `plugin.video.last_played`, so Kodi cannot install it. Use `5star.zip`
> above, or the zip in the [Releases](https://github.com/5-star/plugin.video.last_played/releases/latest).

> **Não instale a partir de "Code → Download ZIP" nem de "Source code (zip)" do GitHub.** Esses ficheiros são gerados
> pelo GitHub e a pasta lá dentro chama-se, por exemplo, `plugin.video.last_played-master` em vez de `plugin.video.last_played`, por isso o Kodi não
> consegue instalar. Use o `5star.zip` acima, ou o zip em [Releases](https://github.com/5-star/plugin.video.last_played/releases/latest).

> **Kodi 20, 21 or 22 and no new version appears?** Repository 6.4.0 and older is no longer accepted by
> these Kodi versions, so nothing updates. Install `5star.zip` again once, over the old one (settings are kept).
> [Step by step (EN/PT)](https://github.com/5-star/repository.5star#no-new-versions-appear--não-aparecem-versões-novas)
>
> **Kodi 20, 21 ou 22 e não aparece a versão nova?** O repositório 6.4.0 ou anterior já não é aceite por
> estas versões do Kodi, por isso nada atualiza. Instale o `5star.zip` outra vez, por cima do antigo (as definições mantêm-se).
> [Passo a passo (EN/PT)](https://github.com/5-star/repository.5star#no-new-versions-appear--não-aparecem-versões-novas)

The history is stored in `lastPlayed.json` (addon profile folder or your custom folder).
The format is backwards compatible: upgrading keeps your existing history.

Release history
---------------
7.0.1 - The list is declared as generic videos (not movies/episodes): Kodi's "unwatched only" filter is kept
        per content type, so it is no longer shared with the TV shows and movies views<br />
7.0.0 - Full rewrite for Kodi 20/21/22: new InfoTag API and settings format, progress and resume,
        group by date, widget paths, better context menu, short-play filter, history size,
        fixes grouping by type, StarMovies integration moved to the Star Movies addon, movies and episodes
        marked as watched by hand in the library are added to the history<br />
6.4.0 - Chinese translation<br />
6.2.0 - Set user agent<br />
6.0.3 - Fix error clearing history<br />
6.0.0 - Kodi 19<br />
1.3.0 - Setting to allow music<br />
1.2.2 - Update for Kodi 18<br />
1.1.8 - Blacklist and new site<br />
1.0.8 - New replay method and some minor improvements<br />
1.0.4 - New options: Split by addon and display date and time<br />
1.0.1 - Initial Release<br />
