"""Reproducible visual audit of a saved scan, without refetching prices."""
from collections import defaultdict
from html import escape
import json
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from .formation_chart import render_formation
from .vision import render_candle_window


def report_frame(report):
    data = pd.DataFrame(report['input_candles']).rename(columns={
        'time': 'Date', 'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close'})
    data['Date'] = pd.to_datetime(data['Date'], unit='s', utc=True).dt.tz_localize(None)
    volume = {row['time']: row['value'] for row in report.get('input_volume', [])}
    data['Volume'] = [volume.get(row['time'], 0) for row in report['input_candles']]
    if data.empty or not data.Date.is_monotonic_increasing or data.Date.duplicated().any():
        raise ValueError('Saved candles must be nonempty, ordered and unique')
    return data


def candle_chart(data, index, events):
    """Context and close-up both end at detection; no future candles shown."""
    width = 1100
    font = ImageFont.load_default(size=15)
    small = ImageFont.load_default(size=13)
    height = 680 + len(events) * 23
    image = Image.new('RGB', (width, height), 'white')
    draw = ImageDraw.Draw(image)
    draw.text((16, 10), f"Candle matches ending {data.iloc[index].Date} UTC | index {index}", fill='black', font=font)
    draw.text((16, 36), 'LEFT: up to 30 bars context | RIGHT: last 5 bars, enlarged | both end at detection', fill='#405070', font=small)
    for left, bars in [(0, 30), (550, 5)]:
        image.paste(render_candle_window(data, index, bars, 540, 360), (left, 65))
        count = min(index + 1, bars)
        px = left + int(count * 540 / (count + 1))
        draw.line((px, 427, px, 442), fill='#2065cf', width=3)
    draw.text((16, 450), 'Matched labels (overlap is allowed; scores are heuristics, not probabilities):', fill='black', font=font)
    for offset, event in enumerate(events):
        label = event.get('canonical_pattern', event['pattern'])
        draw.text((16, 476 + offset * 23), f"{label} | shape {event['shape_score']:.3f} | context {event['context_score']:.3f}", fill='#152237', font=small)
    top = 488 + len(events) * 23
    draw.text((16, top), 'Last 5 candles: UTC time              Open         High          Low         Close       Volume', fill='black', font=small)
    for offset, row in enumerate(data.iloc[max(0, index-4):index+1].itertuples()):
        draw.text((16, top+25+offset*23), f'{row.Date}     {row.Open:.2f}       {row.High:.2f}       {row.Low:.2f}       {row.Close:.2f}       {row.Volume:.0f}', fill='#405070', font=small)
    return image


def export_scan_images(report_path, output_dir=None):
    report_path = Path(report_path)
    report = json.loads(report_path.read_text(encoding='utf-8'))
    data = report_frame(report)
    directory = Path(output_dir) if output_dir else report_path.with_suffix('') / 'charts'
    # Never overwrite an existing review or its images.
    directory.mkdir(parents=True, exist_ok=False)
    entries = []
    groups = defaultdict(list)
    for event in report['detected_signals']:
        if event['source'] != 'price_structure':
            index = int(event['bar_index'])
            if index < 0 or index >= len(data):
                raise ValueError('Event index outside saved candle history')
            groups[index].append(event)
    for index, events in sorted(groups.items()):
        name = f'candle_{index:05d}.png'
        candle_chart(data, index, events).save(directory / name)
        entries.append({'image': name, 'kind': 'candle', 'bar_index': index,
                        'labels': [e.get('canonical_pattern', e['pattern']) for e in events]})
    for formation in report.get('formations', []):
        # Generated filename does not use untrusted labels as path components.
        name = f'structure_{len(entries):05d}.png'
        render_formation(data, formation).save(directory / name)
        entries.append({'image': name, 'kind': 'structure', 'labels': [formation['canonical_pattern']],
                        'formation_id': formation['formation_id'], 'state': formation['signal_state']})
    manifest = {'source_report': str(report_path.resolve()), 'symbol': report['symbol'],
                'interval': report['interval'], 'candle_images': len(groups),
                'structure_images': len(report.get('formations', [])), 'entries': entries,
                'note': 'Detector outputs, not ground truth. Candle panels use no future bars; structure panels may show later lifecycle context.'}
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    cards = ''.join(f'<details><summary>{escape(e["image"])} — {escape(", ".join(e["labels"]))} {escape(e.get("state", ""))}</summary><img loading="lazy" src="{e["image"]}" alt="Annotated detection"></details>' for e in entries)
    (directory / 'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Pattern audit</title><style>body{font:16px system-ui;margin:24px}img{max-width:100%}summary{padding:10px;cursor:pointer}details{border-bottom:1px solid #ddd}</style>' + f'<h1>{escape(report["symbol"])} {escape(report["interval"])} — saved chart audit</h1><p>{escape(manifest["note"])}</p>' + cards, encoding='utf-8')
    return {'directory': str(directory), 'candle_images': len(groups), 'structure_images': manifest['structure_images']}
