# -*- coding: utf-8 -*-
"""Background service: follows playback and records it in the history."""
import threading
import time
from urllib.parse import urlparse

import xbmc

from .common import (ADDON_ID, FINISHED_RATIO, get_addon, is_library, jsonrpc,
                     load_history, log, same_item, save_history, setting_bool, setting_int,
                     setting_list, to_int, unwrap_image)

VIDEO_PROPERTIES = ['title', 'year', 'art', 'thumbnail', 'fanart', 'showtitle', 'season',
                    'episode', 'tvshowid', 'file', 'plot', 'runtime', 'artist']
AUDIO_PROPERTIES = ['title', 'album', 'artist', 'art', 'thumbnail', 'fanart', 'file', 'duration']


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

        try:
            playing = self.getPlayingFile()
        except RuntimeError:
            playing = ''
        item_file = item.get('file') or playing

        source, folder = _detect_source(item_file,
                                        xbmc.getInfoLabel('Container.FolderPath'),
                                        xbmc.getInfoLabel('ListItem.FolderPath'),
                                        xbmc.getInfoLabel('ListItem.Path'))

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


def run():
    monitor = xbmc.Monitor()
    tracker = PlaybackTracker()
    log('Service started', xbmc.LOGINFO)
    while not monitor.abortRequested():
        tracker.update_position()
        if monitor.waitForAbort(1):
            break
    tracker.flush()
    del tracker
    log('Service stopped', xbmc.LOGINFO)
