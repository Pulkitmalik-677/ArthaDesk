"""Static diagnostic overlay, using the geometry exported for a future UI."""
from PIL import Image, ImageDraw, ImageFont

from .formations import level
from .vision import render_candle_window


def render_formation(data, formation):
    geometry=formation["geometry"]
    first=max(0,geometry["start_index"]-5)
    last=min(len(data)-1,max(formation["first_seen_index"]+10,formation["transitions"][-1]["bar_index"]+5))
    window=data.iloc[first:last+1]
    width,height=1100,540
    candles=render_candle_window(data,last,last-first+1,width,height)
    canvas=Image.new("RGB",(width,height+110),"white")
    canvas.paste(candles,(0,70))
    draw=ImageDraw.Draw(canvas)
    font=ImageFont.load_default(size=16)
    small=ImageFont.load_default(size=13)
    low,high=float(window.Low.min()),float(window.High.max())
    padding=max(high-low,1e-9)*.06
    high+=padding
    low-=padding
    def x(index):
        return int((index-first+1)*width/(len(window)+1))
    def y(price):
        return 70+int((high-price)/(high-low)*(height-1))
    draw.text((15,8),f"{formation['canonical_pattern']} | {formation['signal_state']} | {formation['formation_id']}",font=font,fill="#152237")
    draw.text((15,32),"First seen: "+formation["first_seen"]+" UTC | Geometry frozen at discovery; heuristic validation",font=small,fill="#405070")
    for line in geometry["lines"]:
        color="#b04d00" if line["role"]=="invalidation" else "#2065cf"
        # Clip the diagnostic line to the plot, so extreme extrapolations do
        # not overwrite the header or imply a new chart scale.
        points=[(x(i),y(level(line,i))) for i in range(max(first,geometry["start_index"]),last+1) if 70<=y(level(line,i))<70+height]
        if len(points)>1:
            draw.line(points,fill=color,width=2)
            draw.text((min(points[-1][0],width-115),points[-1][1]),line["role"],font=small,fill=color)
    for anchor in geometry["anchors"]:
        px,py=x(anchor["bar_index"]),y(anchor["price"])
        draw.ellipse((px-4,py-4,px+4,py+4),fill="#8234a8")
        draw.text((max(0,px-24), max(70,py-22)),f"{anchor['price']:.2f}",font=small,fill="#8234a8")
    seen=x(formation["first_seen_index"])
    for top in range(70,70+height,12):
        draw.line((seen,top,seen,top+6),fill="#777777")
    for transition in formation['transitions'][1:]:
        index=transition['bar_index']
        if first<=index<=last:
            px=x(index)
            draw.line((px,70,px,90),fill="#152237",width=3)
            draw.text((max(0,min(px-100,width-250)),92),transition['state']+f" @ {transition['close']:.2f}",font=small,fill="#152237")
    draw.text((15,height+82),f"{window.iloc[0]['Date']} to {window.iloc[-1]['Date']} UTC | purple: pivots; dashed: first seen; blue: boundaries; orange: invalidation",font=small,fill="#152237")
    return canvas
