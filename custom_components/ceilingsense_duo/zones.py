"""Persistent HA-side zones and occupancy evaluation for live LD2450 tracks."""
import copy
import json
import os
import secrets
from pathlib import Path
from threading import Event, Lock
from time import monotonic

def valid_rect(r):
    return (isinstance(r,list) and len(r)==4 and all(type(x) is int for x in r)
            and -6000 <= r[0] < r[2] <= 6000 and -6000 <= r[1] < r[3] <= 6000)

def contains(rect, point):
    x, y = point
    return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]

class ZoneMap:
    def __init__(self, path):
        self.path = Path(path)
        self.config = json.loads(self.path.read_text()) if self.path.exists() else None
        self.lock = Lock()
        self.changed = Event()
        self.last_inside = {}
        self.previous_hits = set()
        self.active = set()
        self.hold_seconds = 0
        self.last_sample = 0
        self.serial = 0
        self.sample = {}

    def store(self, config):
        config['revision'] = secrets.token_hex(8)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as f:
            json.dump(config,f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)
        self.config = config

    def observe(self, frame, now):
        with self.lock:
            self.changed.set()
            if now - self.last_sample >= 4:
                self.previous_hits.clear()
                self.active.clear()
                self.last_inside.clear()
            if self.config is None and frame and valid_rect(frame.get('zone')):
                self.store({'zones':[{'id':'entrance','name':'Coverage','rect':frame['zone'],'lights':True}], 'removed':[]})
            self.serial += 1
            if not frame or not frame.get('fresh') or self.config is None:
                self.previous_hits.clear()
                if now-self.last_sample>4:
                    self.active.clear()
                    self.last_inside.clear()
                    self.sample = {}
                return
            self.last_sample = now
            self.sample = frame
            # Keep all observed tracks for the map and for evidence of an exit.
            raw_points = frame['targets']
            masks = self.config.get('exclusions', [])
            points = [p for p in raw_points if not any(contains(z['rect'], p) for z in masks)]
            hits = set()
            interior = set()
            for z in self.config['zones']:
                x1,y1,x2,y2 = z['rect']
                if any(x1<=x<=x2 and y1<=y<=y2 for x,y in points):
                    hits.add(z['id'])
                # At a boundary, require a second fix to reject jitter. A clear
                # interior fix should turn on a passage light immediately.
                margin = min(120, (x2-x1)/4, (y2-y1)/4)
                if any(x1+margin <= x <= x2-margin and y1+margin <= y <= y2-margin for x,y in points):
                    interior.add(z['id'])
            confirmed = interior | (hits & (self.previous_hits | self.active))
            for ident in confirmed:
                self.last_inside[ident] = now
            active = set(confirmed)
            for ident in self.active-confirmed:
                age = now-self.last_inside.get(ident,float('-inf'))
                if not raw_points and frame['hold'] and len(self.active)==1 and age < self.hold_seconds:
                    active.add(ident)
            self.previous_hits = hits
            self.active = active

    def snapshot(self):
        with self.lock:
            c=self.config or {'zones':[], 'revision':None}
            online=bool(self.sample) and monotonic()-self.last_sample<4
            return dict(zones=copy.deepcopy(c['zones']),exclusions=copy.deepcopy(c.get('exclusions', [])),revision=c['revision'],online=online,
                        active=sorted(self.active) if online else [],targets=self.sample.get('targets',[]) if online else [],
                        hold_seconds=self.hold_seconds,hold=self.sample.get('hold',False) if online else False,seq=self.serial)

    def change(self, data):
        with self.lock:
            if not self.config or data.get('revision')!=self.config['revision']:
                raise RuntimeError('Zones changed. Reopen the editor and try again.')
            c=copy.deepcopy(self.config)
            ident=data.get('id')
            kind = data.get('kind', 'detection')
            if kind not in ('detection', 'exclusion'):
                raise ValueError('Unknown zone type.')
            entries = c.setdefault('exclusions', []) if kind == 'exclusion' else c['zones']
            zone = next((z for z in entries if z['id'] == ident), None)
            if ident is not None and zone is None:
                raise ValueError('Zone no longer exists.')
            if data.get('action') == 'delete' and zone:
                entries.remove(zone)
                if kind == 'detection':
                    c['removed'].append(ident)
            elif data.get('action') == 'save':
                name = data.get('name')
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not valid_rect(data.get('rect')):
                    raise ValueError('Check the name and four edges.')
                if kind == 'detection' and type(data.get('lights')) is not bool:
                    raise ValueError('Choose whether to use this zone for lights.')
                if any(z['id'] != ident and z['name'].casefold() == name.strip().casefold() for z in entries):
                    raise ValueError('Choose a different zone name.')
                if zone is None:
                    if len(entries) >= 16:
                        raise ValueError('The map holds up to 16 zones of each type.')
                    ident = secrets.token_hex(6)
                    zone = {'id': ident}
                    entries.append(zone)
                zone.update(name=name.strip(), rect=data['rect'])
                if kind == 'detection':
                    zone['lights'] = data['lights']
            else:
                raise ValueError('Unknown zone operation.')
            self.store(c)
            self.active.discard(ident)
            self.previous_hits.discard(ident)
            self.last_inside.pop(ident,None)
            self.changed.set()
