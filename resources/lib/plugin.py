# -*- coding: utf-8 -*-
"""Plugin entry point: lists the history and handles the context menu.

Paths that can be used by skins / widgets:
    plugin://plugin.video.last_played/                         main list
    plugin://plugin.video.last_played/?action=list&type=movie  only movies
    plugin://plugin.video.last_played/?action=list&type=episode&limit=20
    plugin://plugin.video.last_played/?action=list&source=plugin.video.youtube
"""
import json
import os
import sys
import time
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from .common import (ADDON_ID, days_ago, entry_key, entry_time, get_addon, is_library, jsonrpc,
                     load_history, progress, save_history, setting_bool, setting_int, to_int)

UMBRELLA = 'plugin.video.umbrella'
LAYOUTS = {1: 'type', 2: 'source', 3: 'date'}
TYPE_GROUPS = {  # key: (label id, icon)
    'movie': (30023, 'movie.png'),
    'episode': (30064, 'episode.png'),
    'musicvideo': (30065, 'musicvideo.png'),
    'song': (30019, 'songs.png'),
    'video': (30025, 'videos.png'),
    'live': (30081, 'videos.png'),
}
# A small coloured symbol in front of each title tells the kinds apart (characters every Kodi font has)
TYPE_MARKS = {
    'movie': ('♦', 'FFFFB300'),     # diamond, amber
    'episode': ('■', 'FF4FC3F7'),   # square, light blue
    'song': ('♪', 'FF81C784'),      # note, green
    'video': ('►', 'FFBA68C8'),     # play, purple
    'live': ('●', 'FFEF5350'),      # dot, red
}
LIBRARY_GROUPS = {
    'movie': (30002, 'movie.png'),
    'episode': (30003, 'episode.png'),
    'musicvideo': (30004, 'musicvideo.png'),
}
DATE_GROUPS = [('today', 30059), ('yesterday', 30060), ('week', 30061),
               ('month', 30062), ('older', 30063)]
# Movies, episodes and music videos are all listed as generic 'videos': Kodi keeps the "unwatched only" filter
# per content type, so declaring 'episodes' or 'movies' would share it with the library views.
CONTENT = {'song': 'songs'}


def build_url(**query):
    return 'plugin://%s/?%s' % (ADDON_ID, urlencode(query))


# --------------------------------------------------------------------------
# Grouping keys
# --------------------------------------------------------------------------
def type_key(entry):
    media_type = entry.get('type')
    return media_type if media_type in TYPE_GROUPS else 'video'


def source_key(entry):
    if is_library(entry):
        return 'library.' + entry['type']
    return entry.get('source') or 'player'


def date_key(entry):
    days = days_ago(entry)
    if days is None:
        return 'older'
    if days <= 0:
        return 'today'
    if days == 1:
        return 'yesterday'
    if days < 7:
        return 'week'
    return 'month' if days < 30 else 'older'


GROUP_KEYS = {'type': type_key, 'source': source_key, 'date': date_key}


class Plugin(object):

    def __init__(self, argv):
        self.handle = to_int(argv[1], -1)
        self.params = dict(parse_qsl(argv[2].lstrip('?'))) if len(argv) > 2 else {}
        self.addon = get_addon()
        self.lang = self.addon.getLocalizedString
        self.media = os.path.join(xbmcvfs.translatePath(self.addon.getAddonInfo('path')),
                                  'resources', 'media')
        self.layout = LAYOUTS.get(setting_int(self.addon, 'layout', 0))
        self.list_size = max(1, setting_int(self.addon, 'list_size', 10))
        self.top_size = setting_int(self.addon, 'top_size', 0)
        self.show_date = setting_bool(self.addon, 'show_date')
        self.show_time = setting_bool(self.addon, 'show_time')
        self.play_mode = setting_int(self.addon, 'play_mode', 0)
        self.date_format = xbmc.getRegion('dateshort')
        self.time_format = xbmc.getRegion('time').replace(':%S', '')
        self._sources = {}

    # -- routing ------------------------------------------------------------
    def run(self):
        action = self.params.get('action')
        if not action:  # old style urls (?menu=top) kept for favourites / skins
            action = 'root'
        handler = getattr(self, 'do_' + action, None)
        if handler is None:
            handler = self.do_root
        handler()

    # -- directory listings ---------------------------------------------------
    def do_root(self):
        entries = load_history()
        if not self.layout:
            self.list_entries(entries[:self.list_size])
            return
        xbmcplugin.setPluginCategory(self.handle, self.addon.getAddonInfo('name'))
        items = [self.entry_item(e) for e in entries[:self.top_size]]
        items += self.group_items(entries)
        if not items:
            items = [self.empty_item()]
        xbmcplugin.setContent(self.handle, 'videos' if self.top_size else 'files')
        xbmcplugin.addDirectoryItems(self.handle, items, len(items))
        xbmcplugin.endOfDirectory(self.handle, cacheToDisc=False)

    def do_list(self):
        entries = load_history()
        group, value = self.params.get('group'), self.params.get('value')
        if group in GROUP_KEYS and value:
            entries = [e for e in entries if GROUP_KEYS[group](e) == value]
            xbmcplugin.setPluginCategory(self.handle, self.group_label(group, value)[0])
        if 'type' in self.params:
            wanted = set(self.params['type'].split(','))
            entries = [e for e in entries if type_key(e) in wanted or e.get('type') in wanted]
        if 'source' in self.params:
            wanted = set(self.params['source'].split(','))
            entries = [e for e in entries if source_key(e) in wanted or e.get('source') in wanted]
        limit = to_int(self.params.get('limit'), self.list_size)
        self.list_entries(entries[:limit])

    def list_entries(self, entries):
        types = set(type_key(e) for e in entries)
        content = CONTENT.get(types.pop(), 'videos') if len(types) == 1 else 'videos'
        xbmcplugin.setContent(self.handle, content)
        items = [self.entry_item(e) for e in entries] or [self.empty_item()]
        xbmcplugin.addDirectoryItems(self.handle, items, len(items))
        for method in (xbmcplugin.SORT_METHOD_UNSORTED, xbmcplugin.SORT_METHOD_LASTPLAYED,
                       xbmcplugin.SORT_METHOD_LABEL_IGNORE_THE, xbmcplugin.SORT_METHOD_VIDEO_YEAR):
            xbmcplugin.addSortMethod(self.handle, method)
        xbmcplugin.endOfDirectory(self.handle, cacheToDisc=False)

    def group_items(self, entries):
        keyfn = GROUP_KEYS[self.layout]
        counts, order = {}, []
        for entry in entries:
            key = keyfn(entry)
            if key not in counts:
                counts[key] = 0
                order.append(key)
            counts[key] += 1
        if self.layout == 'date':
            order = [key for key, _ in DATE_GROUPS if key in counts]
        items = []
        for key in order:
            label, icon = self.group_label(self.layout, key)
            item = xbmcgui.ListItem('%s  [COLOR FF8F8F8F](%d)[/COLOR]' % (label, counts[key]),
                                    offscreen=True)
            item.setArt({'icon': icon, 'thumb': icon, 'fanart': self.addon.getAddonInfo('fanart')})
            item.getVideoInfoTag().setPlot('%s: %d' % (label, counts[key]))
            items.append((build_url(action='list', group=self.layout, value=key), item, True))
        return items

    def group_label(self, group, key):
        if group == 'type':
            label_id, icon = TYPE_GROUPS.get(key, TYPE_GROUPS['video'])
            return self.lang(label_id), self.icon(icon)
        if group == 'date':
            return self.lang(dict(DATE_GROUPS).get(key, 30063)), 'DefaultYear.png'
        return self.source_info(key)

    def source_info(self, key):
        """(display name, icon) for a source key."""
        if key in self._sources:
            return self._sources[key]
        if key.startswith('library.') and key[8:] in LIBRARY_GROUPS:
            label_id, icon = LIBRARY_GROUPS[key[8:]]
            info = (self.lang(label_id), self.icon(icon))
        elif key in ('player', 'library', ''):
            info = (self.lang(30066), self.icon('video.png'))
        else:
            try:
                other = xbmcaddon.Addon(key)
                info = (other.getAddonInfo('name'), other.getAddonInfo('icon'))
            except RuntimeError:  # addon uninstalled (or an old localized name)
                info = (key, self.icon('addons.png'))
        self._sources[key] = info
        return info

    def icon(self, name):
        return os.path.join(self.media, name)

    def empty_item(self):
        item = xbmcgui.ListItem(self.lang(30030), offscreen=True)
        item.setArt({'icon': self.addon.getAddonInfo('icon')})
        item.setProperty('IsPlayable', 'false')
        return build_url(action='noop'), item, False

    # -- one history entry ---------------------------------------------------
    def format_time(self, played, fmt):
        try:
            return time.strftime(fmt, played)
        except ValueError:
            return time.strftime('%Y-%m-%d %H:%M', played)

    def when_text(self, entry):
        played = entry_time(entry)
        if played is None:
            return ''
        days = days_ago(entry)
        if days == 0:
            day = self.lang(30059)
        elif days == 1:
            day = self.lang(30060)
        else:
            day = self.format_time(played, self.date_format)
        return '%s, %s' % (day, self.format_time(played, self.time_format))

    def entry_label(self, entry):
        title = entry.get('title') or os.path.basename(entry.get('file', '').rstrip('/'))
        show = entry.get('show') or ''
        season, episode = to_int(entry.get('season'), -1), to_int(entry.get('episode'), -1)
        if show and season >= 0 and episode > 0:
            label = '%s %dx%02d - %s' % (show, season, episode, title)
        elif show and show != title:
            label = '%s - %s' % (show, title)
        else:
            label = title
        if entry.get('artist'):
            label = '%s - %s' % (label, entry['artist'])
        played = entry_time(entry)
        prefix = []
        if played and self.show_date:
            prefix.append(self.format_time(played, self.date_format))
        if played and self.show_time:
            prefix.append(self.format_time(played, self.time_format))
        if prefix:
            label = '[COLOR FF8F8F8F]%s[/COLOR]  %s' % (' '.join(prefix), label)
        symbol, colour = TYPE_MARKS.get(type_key(entry), TYPE_MARKS['video'])
        return title, '[COLOR %s]%s[/COLOR] %s' % (colour, symbol, label)

    def target(self, entry):
        path, video = entry.get('file', '').strip(), entry.get('video', '').strip()
        if is_library(entry):
            return path or video
        if self.play_mode == 1 and path.startswith('plugin://'):
            return path
        return video or path

    def entry_item(self, entry):
        title, label = self.entry_label(entry)
        when = self.when_text(entry)
        item = xbmcgui.ListItem(label, label2=when, offscreen=True)
        position, duration, finished = progress(entry)
        source_name = self.source_info(source_key(entry))[0]

        plot = ['[B]%s[/B] %s' % (self.lang(30067), when), '[B]%s[/B] %s' % (self.lang(30068), source_name)]
        if finished:
            plot.append('[B]%s[/B] %s' % (self.lang(30069), self.lang(30070)))
        elif position > 0:
            text = clock(position)
            if duration > 0:
                text = '%s / %s  (%d%%)' % (text, clock(duration), position * 100 / duration)
            plot.append('[B]%s[/B] %s' % (self.lang(30069), text))
        if entry.get('plot'):
            plot += ['', entry['plot']]
        last_played = time.strftime('%Y-%m-%d %H:%M:%S', entry_time(entry)) if entry_time(entry) else ''

        media_type = entry.get('type')
        if media_type == 'song':
            tag = item.getMusicInfoTag()
            tag.setMediaType('song')
            tag.setTitle(title)
            tag.setArtist(entry.get('artist') or '')
            tag.setAlbum(entry.get('album') or '')
            tag.setComment('\n'.join(plot))
            if duration:
                tag.setDuration(int(duration))
            if last_played:
                tag.setLastPlayed(last_played)
        else:
            tag = item.getVideoInfoTag()
            tag.setMediaType(media_type if media_type in ('movie', 'episode', 'musicvideo') else 'video')
            tag.setTitle(title)
            tag.setPlot('\n'.join(plot))
            if to_int(entry.get('year')):
                tag.setYear(to_int(entry['year']))
            if entry.get('show'):
                tag.setTvShowTitle(entry['show'])
            if to_int(entry.get('season'), -1) >= 0 and to_int(entry.get('episode')) > 0:
                tag.setSeason(to_int(entry['season']))
                tag.setEpisode(to_int(entry['episode']))
            if entry.get('artist'):
                tag.setArtists([a.strip() for a in entry['artist'].split(',')])
            if is_library(entry):
                tag.setDbId(to_int(entry['id']))
            if duration:
                tag.setDuration(int(duration))
            if last_played:
                tag.setLastPlayed(last_played)
            if finished:
                tag.setPlaycount(1)
            elif position > 0 and duration > 0:
                tag.setResumePoint(position, duration)
        item.setArt(self.entry_art(entry))
        item.setProperty('IsPlayable', 'true')
        item.addContextMenuItems(self.context_menu(entry))
        return self.target(entry), item, False

    @staticmethod
    def entry_art(entry):
        art = dict(entry.get('art') or {})
        thumb, fanart = (entry.get('thumbnail') or '').strip(), (entry.get('fanart') or '').strip()
        if thumb:
            art.setdefault('thumb', thumb)
            if entry.get('type') != 'episode':
                art.setdefault('poster', thumb)
        if fanart:
            art.setdefault('fanart', fanart)
        if 'tvshow.poster' in art:
            art.setdefault('poster', art['tvshow.poster'])
        if 'tvshow.fanart' in art:
            art.setdefault('fanart', art['tvshow.fanart'])
        return art

    @staticmethod
    def umbrella_url(entry):
        """The url Umbrella plays a movie with (the one TMDb Helper uses): by title and year, there is no id here."""
        title, year = entry['title'], str(entry.get('year') or '')
        meta = {'mediatype': 'movie', 'title': title}
        query = {'action': 'play_Item', 'title': title}
        if year:
            query['year'] = meta['year'] = year
        query['meta'] = json.dumps(meta)
        return 'plugin://%s/?%s' % (UMBRELLA, urlencode(query))

    def context_menu(self, entry):
        key = entry_key(entry)
        menu = [(self.lang(30008), 'RunPlugin(%s)' % build_url(action='remove', key=key))]
        if not is_library(entry):
            target = self.target(entry)
            path, video = entry.get('file', '').strip(), entry.get('video', '').strip()
            if path.startswith('plugin://') and target != path:
                name = self.source_info(source_key(entry))[0]
                menu.append((self.lang(30031) + name, 'PlayMedia("%s")' % path))
            elif video and target != video:
                menu.append((self.lang(30056), 'PlayMedia("%s")' % video))
            live = entry.get('type') == 'live' or (entry.get('source') or '').lower() == 'plugin.video.myiptv'
            if entry.get('type') in ('movie', 'video') and not live and entry.get('title') and                     xbmc.getCondVisibility('System.AddonIsEnabled(%s)' % UMBRELLA):
                menu.insert(1, (self.lang(30085), 'PlayMedia("%s")' % self.umbrella_url(entry)))
        elif entry.get('type') == 'episode':
            menu.append((self.lang(30057), 'RunPlugin(%s)' % build_url(action='show', episodeid=entry['id'])))
        menu.append((self.lang(30050), 'RunPlugin(%s)' % build_url(action='clear')))
        menu.append((self.lang(30058), 'Addon.OpenSettings(%s)' % ADDON_ID))
        return [('LastPlayed: %s' % label, action) for label, action in menu]

    # -- actions ------------------------------------------------------------
    def do_remove(self):
        key = self.params.get('key')
        entries = load_history()
        remaining = [e for e in entries if entry_key(e) != key]
        if len(remaining) < len(entries):
            save_history(remaining)
        xbmc.executebuiltin('Container.Refresh')

    def do_clear(self):
        name = self.addon.getAddonInfo('name')
        if not xbmcgui.Dialog().yesno(name, self.lang(30051)):
            return
        save_history([])
        xbmcgui.Dialog().notification(name, self.lang(30052), self.addon.getAddonInfo('icon'), 3000, False)
        xbmc.executebuiltin('Container.Refresh')

    def do_show(self):
        data = jsonrpc('VideoLibrary.GetEpisodeDetails',
                       {'episodeid': to_int(self.params.get('episodeid')), 'properties': ['tvshowid']})
        show_id = ((data or {}).get('episodedetails') or {}).get('tvshowid')
        if show_id:
            xbmc.executebuiltin('ActivateWindow(Videos,videodb://tvshows/titles/%d/,return)' % show_id)

    def do_noop(self):
        pass


def clock(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return '%d:%02d:%02d' % (hours, minutes, secs) if hours else '%d:%02d' % (minutes, secs)


def run(argv=None):
    Plugin(argv or sys.argv).run()
