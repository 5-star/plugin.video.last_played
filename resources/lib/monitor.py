# -*- coding: utf-8 -*-
"""Background service: follows playback and records it in the history, and also what is
marked as watched by hand in the library (context menu) without being played."""
import json
import threading
import time
from urllib.parse import urlparse

import xbmc

from .common import (ADDON_ID, FINISHED_RATIO, entry_time, get_addon, is_library, jsonrpc,
                     load_history, log, same_item, save_history, setting_bool, setting_int,
                     setting_list, to_int, unwrap_image)

VIDEO_PROPERTIES = ['title', 'year', 'art', 'thumbnail', 'fanart', 'showtitle', 'season',
                    'episode', 'tvshowid', 'file', 'plot', 'runtime', 'artist']
AUDIO_PROPERTIES = ['title', 'album', 'artist', 'art', 'thumbnail', 'fanart', 'file', 'duration']
MARKED = {'movie': ('VideoLibrary.GetMovieDetails', 'movieid', 'moviedetails'),
          'episode': ('VideoLibrary.GetEpisodeDetails', 'episodeid', 'episodedetails')}
MARKED_PROPERTIES = {'movie': ['title', 'year', 'art', 'file', 'plot', 'runtime'],
                     'episode': ['title', 'art', 'showtitle', 'season', 'episode', 'tvshowid', 'file', 'plot', 'runtime']}
LIVE_SOURCE = 'plugin.video.myiptv'  # IPTV is only recorded for this addon: everything played from it counts as IPTV
MARKED_DEDUPE_SECONDS = 120  # playing to the end also changes the playcount: recorded once
MARKED_BULK = 3  # more marked at once (a whole season or show) is not "a title you watched": ignored


def _bare(url):
    """The url without Kodi's "|header=value" suffix."""
    return (url or '').split('|', 1)[0].strip()


def from_myiptv(*playing):
    """True when myIPTV says it started what is playing: it leaves the stream url in a window property."""
    marked = _bare(xbmc.getInfoLabel('Window(10000).Property(myiptv.playing)'))
    return bool(marked) and marked in {_bare(p) for p in playing if p}


def _plugin_id(path):
    if path and path.startswith('plugin://'):
        return urlparse(path).netloc
    return ''


def _detect_source(*paths):
    """Addon id of the first plugin:// path found, plus that path."""
    for path in paths:
        addon_id = _plugin_id(path)
        if addon_id:
            return addon_id, path
    return '', next((p for p in paths if p), '')


class PlaybackTracker(xbmc.Player):

    def __init__(self):
        super(PlaybackTracker, self).__init__()
        self._lock = threading.Lock()
        self._current = None

    # -- player callbacks -------------------------------------------------
    def onAVStarted(self):
        try:
            info = self._collect()
        except Exception as exc:  # never let the service die
            log('Could not read the playing item: %s' % exc, xbmc.LOGWARNING)
            info = None
        with self._lock:
            previous, self._current = self._current, info
        if previous:  # playlist moved on without a stop/end event
            self._store(previous, ended=False)

    def onPlayBackStopped(self):
        self._end(ended=False)

    def onPlayBackEnded(self):
        self._end(ended=True)

    def onPlayBackError(self):
        with self._lock:
            self._current = None

    # -- called every second by the service loop --------------------------
    def update_position(self):
        with self._lock:
            current = self._current
        if not current or not self.isPlaying():
            return
        try:
            position, total = self.getTime(), self.getTotalTime()
        except RuntimeError:
            return
        current['position'] = position
        if total > 0:
            current['duration'] = total

    def flush(self):
        self._end(ended=False)

    # -- marked as watched without playing ----------------------------------
    def record_marked(self, media_type, dbid):
        """A library movie / episode marked as watched by hand: it goes to the history as watched."""
        method, key, result = MARKED[media_type]
        item = (jsonrpc(method, {key: dbid, 'properties': MARKED_PROPERTIES[media_type]}) or {}).get(result) or {}
        if not item:
            return
        season, episode = to_int(item.get('season'), -1), to_int(item.get('episode'), -1)
        art = {k: v for k, v in (item.get('art') or {}).items() if v}
        if item.get('thumbnail') and 'thumb' not in art:
            art['thumb'] = item['thumbnail']
        if item.get('fanart') and 'fanart' not in art:
            art['fanart'] = item['fanart']
        runtime = float(item.get('runtime') or 0)
        info = {
            'type': media_type, 'id': dbid, 'title': item.get('title') or item.get('label') or '',
            'year': to_int(item.get('year')) or '', 'artist': '', 'album': '',
            'show': item.get('showtitle') or '',
            'season': season if season >= 0 and episode > 0 else '', 'episode': episode if episode > 0 else '',
            'tvshowid': to_int(item.get('tvshowid'), -1), 'plot': item.get('plot') or '', 'art': art,
            'file': (item.get('file') or '').strip(), 'video': '', 'source': 'library', 'folder': '',
            'position': runtime, 'duration': runtime,
        }
        # already recorded a moment ago by the playback itself: nothing to add
        entries = load_history()
        if entries and same_item(info, entries[0]):
            played = entry_time(entries[0])
            if played is not None and abs(time.time() - time.mktime(played)) < MARKED_DEDUPE_SECONDS:
                return
        self._store(info, ended=True)

    # -- internals ----------------------------------------------------------
    def _end(self, ended):
        with self._lock:
            current, self._current = self._current, None
        if current:
            self._store(current, ended)

    def _collect(self):
        players = jsonrpc('Player.GetActivePlayers') or []
        player = next((p for p in players if p.get('type') in ('video', 'audio')), None)
        if not player:
            return None
        audio = player['type'] == 'audio'
        result = jsonrpc('Player.GetItem', {'playerid': player['playerid'],
                                            'properties': AUDIO_PROPERTIES if audio else VIDEO_PROPERTIES})
        item = (result or {}).get('item') or {}
        log('Playback started: %s' % item)

        media_type = item.get('type') or 'unknown'
        if media_type == 'unknown':
            media_type = 'song' if audio else 'video'
        if media_type == 'channel':
            media_type = 'live'

        try:
            playing = self.getPlayingFile()
        except RuntimeError:
            playing = ''
        item_file = item.get('file') or playing

        source, folder = _detect_source(item_file,
                                        xbmc.getInfoLabel('Container.FolderPath'),
                                        xbmc.getInfoLabel('ListItem.FolderPath'),
                                        xbmc.getInfoLabel('ListItem.Path'))

        if not audio and (from_myiptv(playing, item_file) or source.lower() == LIVE_SOURCE):
            source, media_type = 'plugin.video.myIPTV', 'live'  # whatever is played from myIPTV is IPTV

        art = {k: v for k, v in (item.get('art') or {}).items() if v}
        if item.get('thumbnail') and 'thumb' not in art:
            art['thumb'] = item['thumbnail']
        if item.get('fanart') and 'fanart' not in art:
            art['fanart'] = item['fanart']

        season, episode = to_int(item.get('season'), -1), to_int(item.get('episode'), -1)
        artist = item.get('artist') or ''
        if isinstance(artist, list):
            artist = ', '.join(artist)

        return {
            'type': media_type,
            'id': to_int(item.get('id'), -1),
            'title': item.get('title') or item.get('label') or xbmc.getInfoLabel('Player.Title'),
            'year': to_int(item.get('year')) or '',
            'artist': artist,
            'album': item.get('album') or '',
            'show': item.get('showtitle') or '',
            'season': season if season >= 0 and episode > 0 else '',
            'episode': episode if episode > 0 else '',
            'tvshowid': to_int(item.get('tvshowid'), -1),
            'plot': item.get('plot') or '',
            'art': art,
            'file': item_file.strip(),
            'video': playing.strip(),
            'source': source,
            'folder': folder,
            'position': 0.0,
            'duration': float(item.get('runtime') or item.get('duration') or 0),
        }

    @staticmethod
    def _allowed(addon, info):
        media_type = info['type']
        if media_type == 'live':  # only what is watched in myIPTV, and only when the user turned it on
            if not setting_bool(addon, 'live_tv', False) or (info['source'] or '').lower() != LIVE_SOURCE:
                return False
        else:
            setting = {'movie': 'movies', 'episode': 'tv', 'song': 'music'}.get(media_type, 'videos')
            if not setting_bool(addon, setting, media_type in ('movie', 'episode')):
                return False
        if info['source'] and info['source'].lower() in setting_list(addon, 'blackadddon'):
            return False
        paths = ('%s %s %s' % (info['folder'], info['file'], info['source'])).lower()
        if any(word in paths for word in setting_list(addon, 'blackfolder')):
            return False
        title = (info['title'] or '').lower()
        return not any(word in title for word in setting_list(addon, 'blackvideo'))

    def _store(self, info, ended):
        try:
            self._save(info, ended)
        except Exception as exc:
            log('Could not save the history: %s' % exc, xbmc.LOGERROR)

    def _save(self, info, ended):
        addon = get_addon()
        position, duration = info['position'], info['duration']
        if ended and duration:
            position = duration
        live = info['type'] == 'live'
        if live:  # a channel has no end: no resume point, no progress
            ended = False
            duration = 0
        finished = ended or (duration > 0 and position >= duration * FINISHED_RATIO)
        if not finished and position < setting_int(addon, 'min_seconds', 0):
            log('Not recorded, played only %ds: %s' % (position, info['title']))
            return

        if not info['source']:  # second chance, as the old versions did
            info['source'], _ = _detect_source(xbmc.getInfoLabel('ListItem.Path'),
                                               xbmc.getInfoLabel('Container.FolderPath'))
        replay = info['source'] == ADDON_ID
        entries = load_history()
        index = next((i for i, e in enumerate(entries) if same_item(info, e)), None)
        if index is None and replay:  # a stream url replayed from our own list
            index = next((i for i, e in enumerate(entries)
                          if info['video'] and info['video'] in (e.get('file'), e.get('video'))), None)

        if is_library(info):
            source = 'library'
        elif replay:
            source = entries[index].get('source', 'player') if index is not None else 'player'
        else:
            source = info['source'] or 'player'
        info['source'] = source

        if not self._allowed(addon, info):
            log('Not recorded (excluded by the settings): %s' % info['title'])
            return

        if live:
            position = 0
        art = info['art']
        new = {
            'source': source,
            'title': info['title'],
            'year': info['year'],
            'artist': info['artist'],
            'file': info['file'],
            'video': info['video'],
            'id': info['id'],
            'type': info['type'],
            'thumbnail': unwrap_image(art.get('thumb') or art.get('poster') or art.get('fanart')),
            'fanart': unwrap_image(art.get('fanart') or art.get('tvshow.fanart')),
            'show': info['show'],
            'season': info['season'],
            'episode': info['episode'],
            'date': time.strftime('%Y-%m-%d'),
            'time': time.strftime('%H:%M:%S'),
            'tvshowid': info['tvshowid'],
            'album': info['album'],
            'plot': info['plot'],
            'art': art,
            'position': round(position, 1),
            'duration': round(duration, 1),
            'finished': finished,
        }

        if index is None:
            entry = new
        else:
            entry = entries.pop(index)
            keep = ('source', 'file') if replay else ()
            for key, value in new.items():
                if key in keep and entry.get(key):
                    continue
                if value in ('', None, {}, []) and entry.get(key) not in ('', None):
                    continue  # do not lose metadata we already had
                entry[key] = value
        entries.insert(0, entry)
        del entries[max(10, setting_int(addon, 'history_size', 100)):]
        save_history(entries)
        log('Recorded: %s' % entry)


class LibraryMonitor(xbmc.Monitor):
    """Hears the library: a movie or episode marked as watched by hand is added to the history."""

    def __init__(self, tracker):
        super(LibraryMonitor, self).__init__()
        self._tracker = tracker
        self._lock = threading.Lock()
        self._pending = []
        self._timer = None

    def onNotification(self, sender, method, data):
        if method != 'VideoLibrary.OnUpdate':
            return
        try:
            payload = json.loads(data)
            item = payload.get('item') or {}
            media_type, dbid = item.get('type'), to_int(item.get('id'), -1)
            if media_type not in MARKED or dbid < 0 or to_int(payload.get('playcount')) <= 0:
                return  # not "marked as watched" (resume points, unwatched...)
        except (ValueError, TypeError, AttributeError):
            return
        with self._lock:
            if (media_type, dbid) not in self._pending:
                self._pending.append((media_type, dbid))
            if self._timer is None:  # wait a moment: a whole season arrives as many notifications
                self._timer = threading.Timer(1.5, self._flush)
                self._timer.daemon = True
                self._timer.start()

    def _flush(self):
        with self._lock:
            batch, self._pending, self._timer = self._pending, [], None
        if len(batch) > MARKED_BULK:
            log('%d titles marked at once, not added to the history' % len(batch))
            return
        for media_type, dbid in batch:
            try:
                self._tracker.record_marked(media_type, dbid)
            except Exception as exc:  # never let the service die
                log('Could not record a title marked as watched: %s' % exc, xbmc.LOGWARNING)


def run():
    tracker = PlaybackTracker()
    monitor = LibraryMonitor(tracker)
    log('Service started', xbmc.LOGINFO)
    while not monitor.abortRequested():
        tracker.update_position()
        if monitor.waitForAbort(1):
            break
    tracker.flush()
    del tracker
    log('Service stopped', xbmc.LOGINFO)
