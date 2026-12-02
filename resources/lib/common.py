# -*- coding: utf-8 -*-
"""Helpers shared by the plugin and the service: settings, logging,
JSON-RPC and the history file (lastPlayed.json).

The history format is kept backwards compatible with older versions of the
addon (and with other devices still running them on a shared custom path):
the original keys are always written, new keys are only added.
"""
import hashlib
import json
import time
from urllib.parse import unquote

import xbmc
import xbmcaddon
import xbmcvfs

ADDON_ID = 'plugin.video.last_played'
HISTORY_FILE = 'lastPlayed.json'
LIBRARY_TYPES = ('movie', 'episode', 'musicvideo')
FINISHED_RATIO = 0.9


# --------------------------------------------------------------------------
# Addon / settings
# --------------------------------------------------------------------------
def get_addon():
    return xbmcaddon.Addon(ADDON_ID)


def lang(string_id):
    return get_addon().getLocalizedString(string_id)


def setting_bool(addon, key, default=False):
    try:
        return addon.getSettingBool(key)
    except Exception:  # value missing or stored by an old settings format
        value = addon.getSetting(key).strip().lower()
        return default if value == '' else value == 'true'


def setting_int(addon, key, default=0):
    try:
        return addon.getSettingInt(key)
    except Exception:
        return to_int(addon.getSetting(key), default)


def setting_list(addon, key):
    """Multi-value settings are stored with '|' (new format) or ',' (old)."""
    raw = addon.getSetting(key).replace('|', ',')
    return [part.strip().lower() for part in raw.split(',') if part.strip()]


def log(msg, level=xbmc.LOGDEBUG):
    if level == xbmc.LOGDEBUG and setting_bool(get_addon(), 'enable_debug'):
        level = xbmc.LOGINFO
    xbmc.log('[%s] %s' % (ADDON_ID, msg), level)


def to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------
# JSON-RPC
# --------------------------------------------------------------------------
def jsonrpc(method, params=None):
    request = {'jsonrpc': '2.0', 'id': 1, 'method': method}
    if params is not None:
        request['params'] = params
    try:
        response = json.loads(xbmc.executeJSONRPC(json.dumps(request)))
    except ValueError:
        return None
    if 'error' in response:
        log('JSON-RPC %s failed: %s' % (method, response['error']), xbmc.LOGWARNING)
        return None
    return response.get('result')


# --------------------------------------------------------------------------
# History storage
# --------------------------------------------------------------------------
def history_file():
    addon = get_addon()
    folder = ''
    if setting_bool(addon, 'custom_path_enable'):
        folder = addon.getSetting('custom_path').strip()
    if not folder:
        folder = xbmcvfs.translatePath(addon.getAddonInfo('profile'))
    if not folder.endswith(('/', '\\')):
        folder += '\\' if ('\\' in folder and '://' not in folder) else '/'
    if not xbmcvfs.exists(folder):
        xbmcvfs.mkdirs(folder)
    return folder + HISTORY_FILE


def load_history(path=None):
    path = path or history_file()
    if not xbmcvfs.exists(path):
        return []
    handle = xbmcvfs.File(path)
    try:
        raw = bytes(handle.readBytes())
    finally:
        handle.close()
    if not raw.strip():
        return []
    try:
        # A BOM (added by Windows tools) and bytes after the end of the list (NULs left by a copy that
        # overwrote a longer file) must not make a good history look damaged and empty.
        data, _ = json.JSONDecoder().raw_decode(raw.decode('utf-8-sig', 'replace').lstrip())
    except ValueError as exc:
        # Keep a copy so a damaged file is never silently lost
        log('History file is damaged (%s), a copy was saved as .bak' % exc, xbmc.LOGWARNING)
        xbmcvfs.copy(path, path + '.bak')
        return []
    if not isinstance(data, list):
        return []
    entries = [e for e in data if isinstance(e, dict) and (e.get('title') or e.get('file'))]
    for entry in entries:  # old versions stored some fields as lists / numbers
        if isinstance(entry.get('artist'), list):
            entry['artist'] = ', '.join(str(a) for a in entry['artist'])
        for key in ('title', 'file', 'video', 'show', 'source', 'thumbnail', 'fanart', 'artist'):
            if entry.get(key) is not None and not isinstance(entry[key], str):
                entry[key] = str(entry[key])
    return entries


def save_history(entries, path=None):
    path = path or history_file()
    handle = xbmcvfs.File(path, 'w')
    try:
        ok = handle.write(json.dumps(entries, ensure_ascii=False))
    finally:
        handle.close()
    if not ok:
        log('Could not write %s' % path, xbmc.LOGERROR)
    return ok


# --------------------------------------------------------------------------
# Entry helpers
# --------------------------------------------------------------------------
def entry_key(entry):
    """Stable id of an entry, used by the context menu actions."""
    raw = '%s|%s|%s|%s' % (entry.get('file', ''), entry.get('title', ''),
                           entry.get('date', ''), entry.get('time', ''))
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:16]


def is_library(entry):
    return entry.get('type') in LIBRARY_TYPES and to_int(entry.get('id'), -1) > 0


def entry_time(entry):
    """struct_time of when the entry was last played, or None."""
    try:
        return time.strptime('%s %s' % (entry.get('date', '').strip(),
                                        entry.get('time', '').strip() or '00:00:00'),
                             '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None


def days_ago(entry):
    played = entry_time(entry)
    if played is None:
        return None
    today = time.mktime(time.strptime(time.strftime('%Y-%m-%d'), '%Y-%m-%d'))
    day = time.mktime(time.strptime(time.strftime('%Y-%m-%d', played), '%Y-%m-%d'))
    return int(round((today - day) / 86400.0))


def progress(entry):
    """(position, duration, finished) in seconds."""
    position = float(entry.get('position') or 0)
    duration = float(entry.get('duration') or 0)
    finished = bool(entry.get('finished')) or (duration > 0 and position >= duration * FINISHED_RATIO)
    return position, duration, finished


def unwrap_image(url):
    """image://<urlencoded>/ -> the original url (format used by old versions)."""
    if url and url.startswith('image://'):
        return unquote(url[8:]).rstrip('/')
    return url or ''


def _norm(text):
    return (text or '').strip().lower()


def same_item(a, b):
    """True when two history entries refer to the same media."""
    for path in (a.get('file'), a.get('video')):
        if path and path in (b.get('file'), b.get('video')):
            return True
    if is_library(a) and is_library(b):
        return a.get('type') == b.get('type') and to_int(a.get('id')) == to_int(b.get('id'))
    if is_library(a) or is_library(b) or not _norm(a.get('title')):
        return False
    # Streams whose url changes on every play (tokens): compare the metadata
    keys = ('type', 'title', 'show', 'season', 'episode', 'year')
    return all(_norm(str(a.get(k, ''))) == _norm(str(b.get(k, ''))) for k in keys) \
        and _norm(a.get('source')) == _norm(b.get('source'))
