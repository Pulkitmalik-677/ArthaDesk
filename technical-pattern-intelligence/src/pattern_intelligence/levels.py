"""Point-in-time swing zones. These are price references, not fitted forecasts."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import median

import numpy as np
import pandas as pd

from .momentum import wilder_atr


@dataclass(frozen=True)
class LevelPolicy:
    pivot_width: int = 3
    lookback: int = 200
    contact_spacing: int = 5
    cluster_atr: float = .5
    padding_atr: float = .15
    max_per_side: int = 3


class LevelAnalyzer:
    """A pivot at t is available only at t+width; no right-edge guesses.

    Equal-price plateaus contribute their first qualifying contact, not one
    contact per candle. Complete-link clusters prevent chain-merged zones.
    """
    def __init__(self, history, policy=LevelPolicy()):
        if policy.pivot_width < 1 or policy.lookback < 2*policy.pivot_width+1:
            raise ValueError('Invalid pivot width/lookback')
        if policy.contact_spacing < 1 or policy.cluster_atr <= 0 or policy.padding_atr < 0 or policy.max_per_side < 1:
            raise ValueError('Invalid level policy')
        self.policy = policy
        self.history = history.reset_index(drop=True)
        self.atr = wilder_atr(self.history, 20).to_numpy()
        self.times = [int(pd.Timestamp(value).timestamp()) for value in self.history.Date]
        high, low = self.history.High.to_numpy(), self.history.Low.to_numpy()
        width = policy.pivot_width
        self.pivots = []
        for i in range(width, len(history)-width):
            if high[i] > high[i-width:i].max() and high[i] >= high[i+1:i+width+1].max():
                self.pivots.append({'index': i, 'known_at': i+width, 'price': float(high[i]), 'origin': 'high'})
            if low[i] < low[i-width:i].min() and low[i] <= low[i+1:i+width+1].min():
                self.pivots.append({'index': i, 'known_at': i+width, 'price': float(low[i]), 'origin': 'low'})
        self.cache = {}

    def snapshot(self, as_of_index):
        i = int(as_of_index)
        if i in self.cache:
            return self.cache[i]
        if i < 0 or i >= len(self.history):
            return {'as_of_index': i, 'time': None, 'atr': None, 'zones': [], 'status': 'insufficient_history'}
        atr = float(self.atr[i])
        if not np.isfinite(atr) or atr <= 0:
            return {'as_of_index': i, 'time': self.times[i], 'atr': None, 'zones': [], 'status': 'insufficient_history'}
        close = float(self.history.Close.iloc[i])
        start = max(0, i-self.policy.lookback+1)
        available = sorted((p for p in self.pivots if p['known_at'] <= i and p['index'] >= start),
                           key=lambda p: (p['price'], p['index'], p['origin']))
        clusters = []
        for pivot in available:
            if not clusters or pivot['price']-clusters[-1][0]['price'] > self.policy.cluster_atr*atr:
                clusters.append([pivot])
            else:
                clusters[-1].append(pivot)
        sides = defaultdict(list)
        for cluster in clusters:
            contacts = []
            for pivot in sorted(cluster, key=lambda p: (p['index'], p['origin'])):
                if not contacts or pivot['index']-contacts[-1]['index'] >= self.policy.contact_spacing:
                    contacts.append(pivot)
            prices = [p['price'] for p in contacts]
            lower, upper = min(prices)-self.policy.padding_atr*atr, max(prices)+self.policy.padding_atr*atr
            role = 'support' if upper < close else 'resistance' if lower > close else 'in_zone'
            origins = {p['origin'] for p in contacts}
            crossed_origin = (role == 'support' and 'high' in origins) or (role == 'resistance' and 'low' in origins)
            zone = {'lower': round(lower, 6), 'upper': round(upper, 6), 'price': round(median(prices), 6),
                    'role': role, 'contacts': len(contacts),
                    'evidence': 'repeated_swing_contacts' if len(contacts) >= 2 else 'single_swing_watch',
                    'known_at_index': max(p['known_at'] for p in contacts),
                    'known_at_time': self.times[max(p['known_at'] for p in contacts)],
                    'first_contact_index': contacts[0]['index'], 'last_contact_index': contacts[-1]['index'],
                    'distance_atr': round(abs(median(prices)-close)/atr, 4),
                    'role_change_unconfirmed': crossed_origin}
            sides[role].append(zone)
        zones = []
        for role, prefix in [('support', 'S'), ('resistance', 'R'), ('in_zone', 'Z')]:
            nearest = sorted(sides[role], key=lambda z: (z['distance_atr'], -z['contacts']))
            for rank, zone in enumerate(nearest[:1 if role == 'in_zone' else self.policy.max_per_side], 1):
                zones.append(dict(zone, label=f'{prefix}{rank}'))
        result = {'as_of_index': i, 'time': self.times[i], 'atr': round(atr, 6), 'reference_close': close,
                  'zones': zones, 'status': 'available' if zones else 'no_confirmed_swings'}
        self.cache[i] = result
        return result

    def timeline(self):
        # Historical bars are completed; the final supplied bar is unverified.
        return [self.snapshot(min(i, len(self.history)-2)) for i in range(len(self.history))]

    def describe(self):
        return {'pivot_width': self.policy.pivot_width, 'lookback_bars': self.policy.lookback,
                'contact_spacing': self.policy.contact_spacing, 'cluster_atr': self.policy.cluster_atr,
                'padding_atr': self.policy.padding_atr,
                'definition': 'Nearest swing zones from confirmed 3-left/3-right pivots over 200 bars; clustered within 0.5 ATR20, padded 0.15 ATR20. Contacts at least five bars apart. Single contacts are watch levels, not established strength.',
                'warning': 'Heuristic zones, not guaranteed turning points. Role is relative to that snapshot close; a changed role has not been retest-confirmed. Historical snapshots never use later contacts. Final supplied bar excluded.'}
